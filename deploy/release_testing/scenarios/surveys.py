"""Surveys on the seeded Splash Dev program, and Spark Dev for importing one."""

import datetime
import html
import io
from collections import Counter

from scenarios import cleanup, scenario
from scenarios.program_management import PROG, class_by_code, program, submit
from scenarios.support import new_rows_removed

SPARK = 'SparkDev/2026'
TEACHER_SURVEY = 'Release check teacher survey'
STUDENT_SURVEY = 'Release check student survey'
RATING_SURVEY = 'Release check rating survey'
ANSWER = 'Release check answer'
STARTED = datetime.datetime.now()

# (question, type, parameter values, per class)
TEACHER_QUESTIONS = [
    ('How did your class go?', 'Numeric Rating', ['5', 'Badly', 'Okay', 'Very well'], True),
    ('What would you change about your class?', 'Long Answer', ['3'], True),
    ('How did you hear about teaching at Splash?', 'Multiple Choice', ['Email', 'A friend', 'A poster'], False),
    ('Which of these did you use?', 'Checkboxes', ['Projector', 'Whiteboard', 'Handouts'], False),
    ('How was your room?', 'Labeled Numeric Rating', ['3', 'Too small', 'Just right', 'Too big'], False),
    ('Would you teach again?', 'Yes-No Response', [], False),
    ('Anything else?', 'Short Answer', ['40'], False),
]
STUDENT_QUESTIONS = [
    ('How much did you enjoy this class?', 'Numeric Rating', ['5', 'Not at all', 'Some', 'A lot'], True),
    ('What did you learn?', 'Long Answer', ['3'], True),
    ('Which class was your favorite?', 'Favorite Class', [], False),
    ('Would you come back next year?', 'Yes-No Response', [], False),
]
RATING_QUESTIONS = [('Overall rating of this class', 'Numeric Rating', ['5', 'Bad', 'Okay', 'Great'], True)]


def other_program():
    from esp.program.models import Program
    return Program.objects.get(url=SPARK)


def release_survey(name, prog=None):
    from esp.survey.models import Survey
    return Survey.objects.filter(name=name, program=prog or program()).first()


def ensure_survey(run, name, category, questions):
    """The release check survey, made directly in the database if its create scenario didn't run."""
    from esp.survey.models import Question, QuestionType, Survey
    survey = release_survey(name)
    if survey is None:
        survey = Survey.objects.create(name=name, category=category, program=program())
        for seq, (text, qtype, params, per_class) in enumerate(questions, 1):
            Question.objects.create(survey=survey, name=text, question_type=QuestionType.objects.get(name=qtype),
                                    _param_values='|'.join(params), per_class=per_class, seq=seq)
        run.note(f'"{name}" was made directly in the database because its create scenario did not run.')
    return survey


def reset_progress(username, prog, event):
    """Forget that a user filled in a program's survey this run, so each theme's run starts fresh."""
    from esp.program.models import StudentRegistration
    from esp.users.models import Record
    Record.objects.filter(user__username=username, program=prog, event__name=event, time__gte=STARTED).delete()
    StudentRegistration.objects.filter(user__username=username, section__parent_class__parent_program=prog,
                                       relationship__name='SurveyCompleted', start_date__gte=STARTED).delete()


@cleanup
def remove_release_surveys():
    from esp.program.models import Program, StudentRegistration
    from esp.survey.models import Survey
    from esp.users.models import Record
    Survey.objects.filter(name__in=[TEACHER_SURVEY, STUDENT_SURVEY, RATING_SURVEY]).delete()
    progs = Program.objects.filter(url__in=[PROG, SPARK])
    Record.objects.filter(program__in=progs, event__name__in=['student_survey', 'teacher_survey'],
                          time__gte=STARTED).delete()
    StudentRegistration.objects.filter(section__parent_class__parent_program__in=progs,
                                       relationship__name='SurveyCompleted', start_date__gte=STARTED).delete()


def open_step(run, n):
    """Expand a step of the survey management page if it is closed."""
    button = run.page.locator('button.dsphead, button.accordion-button', has_text=f'Step {n}').first
    if 'active' not in (button.get_attribute('class') or '') and button.get_attribute('aria-expanded') != 'true':
        button.click()
        run.page.wait_for_timeout(400)


def question_form(run):
    return run.page.locator('form[action$="obj=question"]')


def fill_question(run, survey, text, qtype, params, per_class, seq):
    """Fill in the add-a-question form the way a person would, using the fields the page makes per type."""
    from esp.survey.models import QuestionType
    open_step(run, 2)
    form = question_form(run)
    form.locator('[name=survey]').select_option(str(survey.id))
    form.locator('[name=name]').fill(text)
    form.locator('[name=question_type]').select_option(str(QuestionType.objects.get(name=qtype).id))
    counter = {'Multiple Choice': '#num_choices', 'Checkboxes': '#num_choices',
               'Labeled Numeric Rating': '#num_ratings'}.get(qtype)
    if counter:
        n = len(params) if counter == '#num_choices' else int(params[0])
        run.page.fill(counter, str(n))
        run.page.dispatch_event(counter, 'change')
    fields = form.locator('[name=param_val]')
    for i, value in enumerate(params):
        fields.nth(i).fill(value)
    form.locator('[name=per_class]').set_checked(per_class)
    form.locator('[name=seq]').fill(str(seq))
    return form


def add_question(run, survey, seq, question):
    form = fill_question(run, survey, *question, seq)
    submit(run, form.locator('input[type=submit]'))


def create_survey(run, name, category):
    open_step(run, 1)
    form = run.page.locator('form[action$="obj=survey"]')
    form.locator('[name=name]').fill(name)
    form.locator('[name=category]').select_option(category)
    submit(run, form.locator('[type=submit]'))
    return release_survey(name)


def check_questions(run, survey, questions):
    saved = [(q.name, q.question_type.name, list(q.param_values), q.per_class) for q in survey.questions.order_by('seq')]
    wanted = [(t, qt, p, pc) for t, qt, p, pc in questions]
    run.check(f'All {len(questions)} questions were saved with their types, parameters and per-class setting',
              saved == wanted, '\n'.join(map(str, saved)))


def answer_all(page):
    """Answer every question on a survey form: a middle-ish rating, the first choice, text everywhere."""
    form = page.locator('#program_form form')
    names = form.evaluate("""f => [...new Set([...f.querySelectorAll('[name^=question_]')].map(e => e.name))]""")
    for name in names:
        inputs = form.locator(f'[name="{name}"]')
        kind = inputs.first.evaluate('e => e.tagName == "TEXTAREA" ? "textarea" : e.type')
        if kind == 'radio':
            inputs.nth(min(3, inputs.count() - 1)).check()
        elif kind == 'checkbox':
            inputs.first.check()
        elif kind in ('textarea', 'text'):
            inputs.first.fill(ANSWER)
        elif kind.startswith('select'):
            inputs.first.select_option(index=1)
    return names


def take(run, row_text, caption):
    """From a survey's list of parts, open one part, answer it and submit. Returns the new response."""
    from esp.survey.models import SurveyResponse
    row = run.page.locator('#program_form tr', has_text=row_text)
    submit(run, row.get_by_role('link', name='Take Survey'))
    names = answer_all(run.page)
    run.shot(caption)
    before = SurveyResponse.objects.order_by('-id').values_list('id', flat=True).first() or 0
    submit(run, run.page.get_by_role('button', name='Submit Survey'))
    response = SurveyResponse.objects.filter(id__gt=before).first()
    return response, names


def choose(run, survey_name):
    """Pick a survey on the page shown when a program has more than one for this kind of user."""
    if run.page.get_by_text('Several surveys were found').count():
        run.shot('There is more than one survey, so the user picks one')
        submit(run, run.page.get_by_role('link', name=survey_name))


@scenario('Surveys > Create new teacher survey', 'Create new teacher survey > Questions of multiple types',
          'Create new teacher survey > Try some invalid parameters')
def create_teacher_survey(run):
    from esp.survey.models import Question
    remove_release_surveys()
    run.login_as('admin')
    run.goto(f'/manage/{PROG}/surveys')
    run.shot('Survey administration page')
    run.goto(f'/manage/{PROG}/surveys/manage')
    open_step(run, 1)
    form = run.page.locator('form[action$="obj=survey"]')
    form.locator('[name=category]').select_option('teach')
    form.locator('[type=submit]').click()
    run.shot('Saving a survey with no name', locator=form)
    run.check('The browser won\'t save a survey with no name',
              form.locator('[name=name]').evaluate('e => e.validity.valueMissing') and '/manage' in run.page.url)
    survey = create_survey(run, TEACHER_SURVEY, 'teach')
    run.require(f'"{TEACHER_SURVEY}" was made as a teacher survey', survey and survey.category == 'teach')
    run.shot('The new survey in the list of surveys', locator=run.page.locator('.dspcont, .accordion-collapse').first)

    for seq, question in enumerate(TEACHER_QUESTIONS, 1):
        if question[1] == 'Labeled Numeric Rating':
            fill_question(run, survey, *question, seq)
            run.shot('Adding a labeled rating question: the page makes a box for each label',
                     locator=question_form(run))
            submit(run, question_form(run).locator('input[type=submit]'))
        else:
            add_question(run, survey, seq, question)
    check_questions(run, survey, TEACHER_QUESTIONS)

    bad = [('Multiple choice with a blank choice', ('Bad choices', 'Multiple Choice', ['Yes', '', 'No'], False),
            'Choices cannot be blank'),
           ('Long answer with rows that are not a number', ('Bad rows', 'Long Answer', ['many'], False),
            'Rows must be a whole number'),
           ('Labeled rating with a label left out', ('Bad labels', 'Labeled Numeric Rating', ['3', 'Low', '', 'High'],
                                                     False), 'Provide a label for each of the 3 ratings')]
    for caption, question, message in bad:
        count = Question.objects.filter(survey=survey).count()
        add_question(run, survey, 99, question)
        run.shot(f'{caption}: refused', locator=question_form(run))
        run.check(f'{caption} is refused with "{message}"',
                  message in question_form(run).inner_text() and Question.objects.filter(survey=survey).count() == count,
                  question_form(run).locator('.errorlist').all_inner_texts())
    fill_question(run, survey, 'Bad ratings', 'Numeric Rating', ['1', 'Low', 'Mid', 'High'], False, 99)
    question_form(run).locator('[name=name]').click()
    rating = question_form(run).locator('[name=param_val]').first.input_value()
    run.check('The page raises a Number of ratings of 1 to 2 when the box is left', rating == '2', rating)

    run.goto(f'/manage/{PROG}/surveys/manage?obj=question')
    run.shot('Questions for the program, with their details')
    run.page.click('th.selector[data-panel=rendered]')
    run.shot('The same questions as users will see them', locator=run.page.locator('tr#rendered-panel'))


@scenario('Surveys > Teacher can fill out the survey', themed=True)
def teacher_fill(run):
    from esp.survey.models import Question, QuestionType, Survey
    prog = program()
    survey = ensure_survey(run, TEACHER_SURVEY, 'teach', TEACHER_QUESTIONS)
    with new_rows_removed(Survey):
        other = Survey.objects.create(name='Release check second teacher survey', category='teach', program=prog)
        Question.objects.create(survey=other, name='Anything to add?', seq=1,
                                question_type=QuestionType.objects.get(name='Yes-No Response'))
        fill_teacher_survey(run, prog, survey, other)


def fill_teacher_survey(run, prog, survey, other):
    """teacher1 fills in both parts of `survey`, then looks at the program's `other` teacher survey."""
    from esp.survey.models import Answer
    reset_progress('teacher1', prog, 'teacher_survey')
    run.login_as('teacher1')
    run.goto(f'/teach/{PROG}/survey')
    choose(run, TEACHER_SURVEY)
    run.shot('The survey for teacher1: a part for each class they teach and a general part')
    x1 = class_by_code(prog, 'X1').get_sections()[0]
    response, names = take(run, str(x1), f'The {x1.emailcode()} part, answered')
    run.require(f'A response to the {x1.emailcode()} part was saved', response and response.survey_id == survey.id)
    answers = Answer.objects.filter(survey_response=response)
    run.check(f'Its answers are for {x1.emailcode()}, one per class question',
              answers.count() == len([q for q in TEACHER_QUESTIONS if q[3]])
              and all(a.object_id == x1.id for a in answers), [(a.question.name, a.answer, a.object_id) for a in answers])
    run.shot('Back on the list: the class part says Completed')
    run.check(f'The {x1.emailcode()} part now says Completed',
              'Completed' in run.page.locator('#program_form tr', has_text=str(x1)).inner_text())
    response, names = take(run, 'General Program Survey', 'The general part, answered')
    answers = Answer.objects.filter(survey_response=response)
    run.check('The general part saved an answer for each general question',
              answers.count() == len([q for q in TEACHER_QUESTIONS if not q[3]]),
              [(a.question.name, a.answer) for a in answers])
    run.shot('The list after both parts')
    run.goto(f'/teach/{PROG}/survey?survey_id={other.id}')
    if 'Completed' in run.page.locator('#program_form').inner_text():
        run.shot("The program's other teacher survey, which teacher1 has not filled in")
        run.note('The other teacher survey for this program also shows its general part as Completed: '
                 'finishing is recorded per program, not per survey, so a teacher can fill in only one '
                 "survey's general part.")


@scenario('Surveys > Create new student survey')
def create_student_survey(run):
    from esp.survey.models import Survey
    Survey.objects.filter(name=STUDENT_SURVEY).delete()
    run.login_as('admin')
    run.goto(f'/manage/{PROG}/surveys/manage')
    survey = create_survey(run, STUDENT_SURVEY, 'learn')
    run.require(f'"{STUDENT_SURVEY}" was made as a student survey', survey and survey.category == 'learn')
    for seq, question in enumerate(STUDENT_QUESTIONS, 1):
        add_question(run, survey, seq, question)
    check_questions(run, survey, STUDENT_QUESTIONS)
    run.goto(f'/manage/{PROG}/surveys/manage?obj=question')
    run.page.click('th.selector[data-panel=rendered]')
    run.shot('The student questions as students will see them', locator=run.page.locator('tr#rendered-panel'))


@scenario('Surveys > Student can fill out the survey', themed=True)
def student_fill(run):
    from esp.survey.models import Answer
    from esp.users.models import ESPUser
    prog = program()
    survey = ensure_survey(run, STUDENT_SURVEY, 'learn', STUDENT_QUESTIONS)
    reset_progress('student1', prog, 'student_survey')
    run.login_as('student1')
    run.goto(f'/learn/{PROG}/survey')
    choose(run, STUDENT_SURVEY)
    run.shot('The survey for student1: a part for each class they took and a general part')
    x1 = class_by_code(prog, 'X1').get_sections()[0]
    response, _ = take(run, str(x1), f'The {x1.emailcode()} part, answered')
    run.require(f'A response to the {x1.emailcode()} part was saved', response and response.survey_id == survey.id)
    answers = Answer.objects.filter(survey_response=response)
    run.check(f'Its answers are for {x1.emailcode()}', answers.count() == 2 and all(a.object_id == x1.id for a in answers),
              [(a.question.name, a.answer, a.object_id) for a in answers])
    response, _ = take(run, 'General Program Survey', 'The general part, answered (favorite class ticked)')
    answers = {a.question.name: a.answer for a in Answer.objects.filter(survey_response=response)}
    enrolled = {str(c.id) for c in ESPUser.objects.get(username='student1').getEnrolledClasses(prog)}
    favorite = answers.get('Which class was your favorite?')
    run.check('The favorite class answer is one of their classes',
              favorite and set(favorite if isinstance(favorite, list) else [favorite]) <= enrolled, answers)
    run.shot('The list after both parts')


def sheet_html(workbook):
    """The first rows of each sheet as an HTML table, to screenshot."""
    parts = []
    for ws in workbook.worksheets:
        rows = list(ws.iter_rows(max_row=8, values_only=True))
        cells = ''.join('<tr>' + ''.join(f'<td>{html.escape(str(v if v is not None else ""))[:40]}</td>'
                                         for v in r[:10]) + '</tr>' for r in rows)
        parts.append(f'<h3>{html.escape(ws.title)} ({ws.max_row} rows)</h3><table border=1 cellpadding=3>{cells}</table>')
    return '<body style="font: 12px sans-serif">' + ''.join(parts) + '</body>'


@scenario('Surveys > Review all survey results', 'Surveys > Review all survey results (PDF format)',
          'Surveys > Export all survey results (XLS format)', 'Surveys > List the favorite classes',
          needs=['student_fill'])
def review_results(run):
    import openpyxl
    from esp.program.models import ClassSubject
    from esp.survey.models import Answer
    student = ensure_survey(run, STUDENT_SURVEY, 'learn', STUDENT_QUESTIONS)
    ensure_survey(run, TEACHER_SURVEY, 'teach', TEACHER_QUESTIONS)
    run.login_as('admin')
    run.goto(f'/manage/{PROG}/surveys')
    run.shot('Survey administration page')
    run.goto(f'/manage/{PROG}/surveys/review')
    run.shot('All survey results')
    text = run.page.inner_text('body')
    run.check('The results include the release check answers', ANSWER in text and STUDENT_SURVEY in text)
    pdf = run.show_pdf(f'/manage/{PROG}/surveys/review_pdf', 'All survey results as a PDF (first page)')
    run.check('The PDF version is made', pdf is not None and 'Survey' in pdf, (pdf or '')[:300])
    response = run.context.request.get(run.url(f'/manage/{PROG}/surveys/dump'))
    run.require('The export downloads as a spreadsheet', 'spreadsheetml' in response.headers.get('content-type', ''),
                response.headers.get('content-type'))
    workbook = openpyxl.load_workbook(io.BytesIO(response.body()))
    run.page.set_content(sheet_html(workbook))
    run.shot('The first rows of each sheet in the exported spreadsheet')
    cells = ' '.join(str(v) for ws in workbook.worksheets for r in ws.iter_rows(values_only=True) for v in r if v)
    run.check('The spreadsheet includes the release check answers', ANSWER in cells)
    run.goto(f'/manage/{PROG}/surveys/top_classes?survey_id={student.id}')
    run.shot('Favorite classes from the student survey')
    votes = Counter()
    for a in Answer.objects.filter(question__survey=student, question__question_type__name='Favorite Class'):
        votes.update(a.answer if isinstance(a.answer, list) else [a.answer])
    rows = {r.split('\t')[0]: r.split('\t') for r in run.page.locator('table tr').all_inner_texts()}
    shown = {code: rows.get(code, [None] * 3)[2] for code in
             (ClassSubject.objects.get(id=int(cid)).emailcode() for cid in votes)}
    wanted = {ClassSubject.objects.get(id=int(cid)).emailcode(): str(n) for cid, n in votes.items()}
    run.check('Each class students picked is listed with its number of votes', votes and shown == wanted,
              f'saved {wanted}, shown {shown}')


@scenario('Surveys > List the favorite classes', title='Top classes by an "overall rating" question')
def top_rated_classes(run):
    from django.contrib.contenttypes.models import ContentType
    from esp.program.models import ClassSection
    from esp.survey.models import Answer, Survey, SurveyResponse
    prog = program()
    x1, h3 = (class_by_code(prog, code) for code in ('X1', 'H3'))
    with new_rows_removed(Survey, SurveyResponse):
        survey = ensure_survey(run, RATING_SURVEY, 'learn', RATING_QUESTIONS)
        question = survey.questions.get()
        reset_progress('student1', prog, 'student_survey')
        run.login_as('student1')
        run.goto(f'/learn/{PROG}/survey')
        choose(run, RATING_SURVEY)
        response, _ = take(run, str(x1.get_sections()[0]), 'student1 rates X1')
        reset_progress('student1', prog, 'student_survey')
        given = Answer.objects.get(survey_response=response)
        run.check('Their rating is saved for X1', given.question == question and float(given.answer) == 4, given.answer)
        for cls, rating in ((x1, 5), (h3, 2)):
            other = SurveyResponse.objects.create(survey=survey)
            Answer.objects.create(survey_response=other, question=question, answer=str(rating),
                                  content_type=ContentType.objects.get_for_model(ClassSection),
                                  object_id=cls.get_sections()[0].id)

        def listed():
            rows = [r.split('\t') for r in run.page.locator('.top-classes-table tbody tr').all_inner_texts()]
            return [(r[0], r[2], r[3]) for r in rows]
        run.login_as('admin')
        page = run.page
        run.goto(f'/manage/{PROG}/surveys/top_classes?survey_id={survey.id}')
        run.shot('Top-rated classes: X1 was rated 4 and 5, H3 was rated 2')
        run.check('Only X1 is at or above the starting minimum rating (4 of 5), with its average',
                  listed() == [(x1.emailcode(), '4.50', '2')], listed())
        page.fill('#rating_cut', '1')
        submit(run, page.locator('.top-classes-filters [type=submit]'))
        run.shot('After changing the minimum rating to 1 and clicking "Filter"')
        run.check('"Filter" stays on this survey when the program has several',
                  page.locator('.top-classes-table').count() == 1,
                  page.locator('#content, #divmaintext').first.inner_text()[:200])
        run.goto(f'/manage/{PROG}/surveys/top_classes?survey_id={survey.id}&rating_cut=1')
        run.shot('With a minimum rating of 1')
        run.check('A lower minimum lists H3 too, below X1',
                  listed() == [(x1.emailcode(), '4.50', '2'), (h3.emailcode(), '2.00', '1')], listed())


@scenario('Surveys > Import survey from previous program',
          'Import survey from previous program > students see correct questions...',
          'Import survey from previous program > results appear on survey review page for that program')
def import_survey(run):
    from esp.survey.models import Answer, Survey
    spark = other_program()
    source = ensure_survey(run, STUDENT_SURVEY, 'learn', STUDENT_QUESTIONS)
    Survey.objects.filter(name=STUDENT_SURVEY, program=spark).delete()
    skipped = source.questions.get(name='Would you come back next year?')
    run.login_as('admin')
    run.goto(f'/manage/{SPARK}/surveys/manage')
    open_step(run, 1)
    form = run.page.locator('form[action$="op=import"]')
    form.locator('[name=survey_id]').select_option(str(source.id))
    submit(run, form.locator('[type=submit]'))
    run.page.locator(f'[name=to_import][value="{skipped.id}"]').first.click()
    run.shot(f'Importing the Splash Dev student survey into Spark Dev, leaving out "{skipped.name}"')
    submit(run, run.page.get_by_role('button', name='Complete Import'))
    copy = release_survey(STUDENT_SURVEY, spark)
    run.require('Spark Dev now has the survey', copy is not None)
    names = list(copy.questions.order_by('seq').values_list('name', flat=True))
    run.check('It has the chosen questions and not the one left out',
              names == [q[0] for q in STUDENT_QUESTIONS if q[0] != skipped.name], names)

    # student1 is below Spark Dev's grades (9-12)
    reset_progress('student5', spark, 'student_survey')
    run.login_as('student5')
    run.goto(f'/learn/{SPARK}/survey')
    choose(run, STUDENT_SURVEY)
    run.shot('Spark Dev survey for student5: one part per class')
    sections = list(run.page.locator('#program_form tr').filter(has=run.page.get_by_role('link', name='Take Survey'))
                    .all_inner_texts())
    run.check('There is a part for each class student5 took at Spark Dev, plus the general part',
              len(sections) == len(run_user_sections('student5', spark)) + 1, sections)
    per_class = [q for q in copy.questions.all() if q.per_class]
    sec = run_user_sections('student5', spark)[0]
    row = run.page.locator('#program_form tr', has_text=str(sec))
    submit(run, row.get_by_role('link', name='Take Survey'))
    shown = run.page.locator('#program_form form').evaluate(
        """f => [...new Set([...f.querySelectorAll('[name^=question_]')].map(e => e.name))]""")
    run.check(f'The {sec.emailcode()} part shows each class question once, for that class',
              sorted(shown) == sorted(f'question_{q.id}_{sec.id}' for q in per_class), shown)
    answer_all(run.page)
    run.shot(f'The {sec.emailcode()} part, answered')
    submit(run, run.page.get_by_role('button', name='Submit Survey'))
    run.check('The answers were saved against the imported survey',
              Answer.objects.filter(survey_response__survey=copy, object_id=sec.id).count() == len(per_class))

    run.login_as('admin')
    run.goto(f'/manage/{SPARK}/surveys/review')
    run.shot('Spark Dev survey results')
    run.check('The answers appear on the Spark Dev review page', ANSWER in run.page.inner_text('body'))


def run_user_sections(username, prog):
    from esp.users.models import ESPUser
    return sorted(ESPUser.objects.get(username=username).getEnrolledSections(prog), key=lambda s: s.id)


@scenario('Surveys > Teacher survey review', themed=True, needs=['student_fill'])
def teacher_review(run):
    from esp.survey.models import Answer
    prog = program()
    student = ensure_survey(run, STUDENT_SURVEY, 'learn', STUDENT_QUESTIONS)
    x1 = class_by_code(prog, 'X1').get_sections()[0]
    run.require('There are student answers for X1 (from the student survey scenario)',
                Answer.objects.filter(survey_response__survey=student, object_id=x1.id).exists())
    run.login_as('teacher1')
    run.goto(f'/teach/{PROG}/survey/review?survey_id={student.id}')
    run.shot("teacher1's student survey results for their classes")
    text = run.page.inner_text('body')
    run.check('teacher1 sees the student answers for X1', ANSWER in text and x1.parent_class.title in text)
    others = [c.title for c in prog.classes() if 'teacher1' not in [t.username for t in c.get_teachers()]]
    run.check("teacher1 doesn't see other teachers' classes", not any(t in text for t in others),
              [t for t in others if t in text])
