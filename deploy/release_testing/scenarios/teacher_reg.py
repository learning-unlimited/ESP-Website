"""Teacher registration for the seeded Splash Dev program. Most scenarios use a new teacher made for the
run; the users, classes and other rows they add are deleted again when each scenario ends."""

import re

from scenarios import scenario
from scenarios.program_management import PROG, program
from scenarios.onsite import onsite_rows
from scenarios.support import modules_enabled, new_rows_removed, tags_set, temp_user

TEACH = f'/teach/{PROG}'
GRADE_WARNING = 'Are you sure you want your class to have grade range'


def dialogs(run):
    """Collect the text of the alerts and confirms the page shows (the runner accepts them)."""
    seen = []
    run.page.on('dialog', lambda d: seen.append(d.message))
    return seen


def submit(run, locator):
    with run.page.expect_navigation():
        locator.click()
    run.page.wait_for_load_state('load')


def make_available(user, events=None):
    from django.contrib.auth.models import Group
    from esp.users.models import UserAvailability
    for event in events or program().getTimeSlots():
        UserAvailability.objects.create(user=user, event=event, role=Group.objects.get(name='Teacher'))


def acknowledge(user):
    from esp.users.models import Record, RecordType
    Record.objects.create(user=user, program=program(), event=RecordType.objects.get(name='teacheracknowledgement'))


def class_rows():
    """The tables class creation and import add to."""
    from esp.program.models import ClassSection, ClassSubject
    from esp.resources.models import ResourceRequest, ResourceType
    return new_rows_removed(ResourceType, ClassSubject, ClassSection, ResourceRequest)


@scenario('Teacher registration > Profile update')
def profile(run):
    from esp.program.models import RegistrationProfile
    with temp_user('relteach', 'Teacher') as teacher:
        run.login_as(teacher.username)
        page = run.page
        run.goto(f'{TEACH}/teacherreg')
        form = page.locator('form:has([name=profile_page])')
        run.check('A new teacher is shown the profile form first', form.count() == 1)
        form.locator('[name=e_mail]').fill(teacher.email)
        form.locator('[name=phone_cell]').fill('(201) 555-0123')
        form.locator('[name=affiliation_0]').select_option(index=1)
        form.locator('[name=graduation_year]').fill('2027')
        form.locator('[name=major]').fill('Release check studies')
        run.shot('The teacher profile, filled in')
        submit(run, form.locator('[type=submit]').last)
        saved = RegistrationProfile.objects.filter(user=teacher, program=program()).first()
        run.check('A registration profile with teacher info is saved for Splash Dev',
                  saved is not None and saved.teacher_info is not None)
        run.check('with the major typed in', saved and saved.teacher_info and saved.teacher_info.major ==
                  'Release check studies', saved and saved.teacher_info and saved.teacher_info.major)
        run.shot('Where saving the profile leads', full_page=False)


@scenario('Teacher registration > Availability')
def availability(run):
    from esp.users.models import UserAvailability
    slots = program().getTimeSlots()
    with temp_user('relteach', 'Teacher') as teacher:
        run.login_as(teacher.username)
        page = run.page
        run.goto(f'{TEACH}/availability')
        grid = page.locator('#grid')
        submit(run, page.locator('input[type=submit][value=Submit]'))
        run.check('Submitting no times is refused', 'no available times' in page.inner_text('body'))
        run.shot('Submitting with no times chosen', full_page=False)
        for slot in slots[:3]:
            grid.locator(f'td[name="{slot.id}"]').click()
        run.shot('Three times chosen', locator=grid)
        submit(run, page.locator('input[type=submit][value=Submit]'))
        saved = set(UserAvailability.objects.filter(user=teacher).values_list('event_id', flat=True))
        run.check('The three times are saved', saved == {s.id for s in slots[:3]}, sorted(saved))
        run.goto(f'{TEACH}/availability')
        run.shot('Coming back to the page shows them', locator=page.locator('#grid'))


@scenario('Teacher registration > Teacher acknowledgement')
def acknowledgement(run):
    from esp.users.models import Record
    with temp_user('relteach', 'Teacher') as teacher:
        run.login_as(teacher.username)
        page = run.page
        run.goto(f'{TEACH}/acknowledgement')
        run.shot('The teacher acknowledgement', full_page=False)
        page.locator('#id_acknowledgement').check()
        submit(run, page.locator('form:has(#id_acknowledgement) [type=submit]'))
        run.check('Submitting records the acknowledgement', Record.objects.filter(
            user=teacher, program=program(), event__name='teacheracknowledgement').exists())


@scenario('Teacher registration > Class creation incl. resource selection',
          'Teacher registration > Class creation incl. resource selection > Warning if selecting full grade range',
          'Teacher registration > Class creation e-mails: You should be able to approve a class by clicking a link '
          'provided in the e-mail.')
def class_creation(run):
    from esp.program.models import ClassSubject
    from esp.resources.models import ResourceRequest, ResourceType
    prog = program()
    title = 'Release check class'
    with temp_user('relteach', 'Teacher') as teacher, class_rows():
        make_available(teacher)
        acknowledge(teacher)
        # The seed has no program resource types, which the request form lists
        projector = ResourceType.objects.create(name='Release check projector', program=prog,
                                                attributes_dumped='HDMI|VGA')
        run.login_as(teacher.username)
        page = run.page
        seen = dialogs(run)
        run.goto(f'{TEACH}/makeaclass')
        form = page.locator('#clsform')
        form.locator('[name=title]').fill(title)
        form.locator('[name=category]').select_option(index=1)
        form.locator('[name=class_info]').fill('Made by the release check.')
        form.locator('[name=duration]').select_option(index=1)
        form.locator('[name=num_sections]').select_option('1')
        form.locator('[name=grade_min]').select_option(str(prog.grade_min))
        form.locator('[name=grade_max]').select_option(str(prog.grade_max))
        form.locator('[name=class_size_max]').select_option(index=2)
        choice = form.locator('label', has_text='HDMI')
        run.check('The request form lists the program\'s resource type and its choices', choice.count() > 0)
        if choice.count():
            choice.first.click()
        run.shot('The class form filled in, with a resource chosen')
        submit(run, form.locator('button[name=save_action][value=submit]'))
        run.check('Asking for the full grade range shows the warning', any(GRADE_WARNING in m for m in seen), seen)
        if seen:
            run.note('The warning reads: ' + seen[0])
        cls = ClassSubject.objects.filter(title=title, parent_program=prog).first()
        run.require('The class was created', cls is not None)
        run.check(f'{teacher.username} teaches it', teacher in cls.get_teachers())
        requests = ResourceRequest.objects.filter(target__parent_class=cls, res_type=projector)
        run.check('The resource request was saved', requests.filter(desired_value='HDMI').exists(),
                  list(requests.values_list('desired_value', flat=True)))
        run.shot('Where submitting leads', full_page=False)

        from screens import email_text
        mail = [m for m in run.emails() if cls.emailcode() in str(m.get('Subject', ''))]
        run.check('Creating the class sends email about it', mail, [m.get('Subject') for m in run.emails()])
        director = next((m for m in mail if re.search(r'/approveclass/\d+', email_text(m))), None)
        run.check('The directors\' copy has an approve link', director, [m.get('To') for m in mail])
        run.require('There is a link to follow', director)
        run.show_email(director, 'The email the directors get')
        approve = re.search(r'https?://\S*/approveclass/\d+', email_text(director)).group(0)
        run.login_as('admin')
        run.goto(re.sub(r'^https?://[^/]+', '', approve))
        cls.refresh_from_db()
        run.check('Following the link as an admin approves the class', cls.isAccepted(), cls.status)
        run.check('and its section', all(s.isAccepted() for s in cls.sections.all()))
        run.shot('Where the approve link leads', full_page=False)


@scenario('Teacher registration > Class import from previous program')
def class_import(run):
    from esp.program.models import ClassSubject
    prog = program()
    teacher_name = 'teacher1'
    with class_rows():
        from esp.users.models import ESPUser
        teacher = ESPUser.objects.get(username=teacher_name)
        source = ClassSubject.objects.filter(teachers=teacher).exclude(parent_program=prog).order_by('id').first()
        run.require(f'{teacher_name} teaches a class in another program', source)
        before = set(ClassSubject.objects.filter(parent_program=prog).values_list('id', flat=True))
        run.login_as(teacher_name)
        page = run.page
        seen = dialogs(run)
        run.goto(f'{TEACH}/copyclasses')
        run.shot('Classes the teacher can import')
        submit(run, page.locator(f'form:has(input[name=cls][value="{source.id}"]) button'))
        form = page.locator('#clsform')
        run.check('The class form opens filled in from the old class',
                  form.locator('[name=title]').input_value() == source.title, form.locator('[name=title]').input_value())
        run.shot(f'Importing "{source.title}" from {source.parent_program.niceName()}')
        submit(run, form.locator('button[name=save_action][value=submit]'))
        new = ClassSubject.objects.filter(parent_program=prog).exclude(id__in=before)
        run.check('Submitting adds a copy to Splash Dev', new.filter(title=source.title).exists(),
                  list(new.values_list('title', flat=True)))
        run.check('taught by the same teacher', new.filter(teachers=teacher).exists())
        if seen:
            run.note('The page asked: ' + ' / '.join(seen))
        run.shot('Where submitting leads', full_page=False)


@scenario('Teacher registration > Co-teachers (autocomplete)')
def coteachers(run):
    from esp.program.models import ClassSubject
    cls = ClassSubject.objects.get(id=1)
    owner = cls.get_teachers()[0]
    with temp_user('relcoteach', 'Teacher', first='Coteach', last='Release') as coteacher:
        make_available(coteacher)
        run.login_as(owner.username)
        page = run.page
        run.goto(f'{TEACH}/coteachers?clsid={cls.id}')
        run.shot(f'Co-teachers for "{cls.title}"', full_page=False)
        page.locator('#teacher_name').press_sequentially('Release', delay=50)
        option = page.locator('.ui-autocomplete li', has_text=coteacher.username).first
        option.wait_for()
        run.shot('Typing a last name offers matching teachers', full_page=False)
        option.click()
        run.check('Choosing one fills in the hidden teacher id', page.locator('#teacher_id').input_value() ==
                  str(coteacher.id), page.locator('#teacher_id').input_value())
        submit(run, page.locator('form[name=addteacher] [type=submit]'))
        run.check(f'{coteacher.username} is now a co-teacher', coteacher in cls.get_teachers())
        run.shot('After adding the co-teacher', full_page=False)
        current = page.locator('#current_coteachers')
        if current.count():
            current.select_option(str(coteacher.id))
            submit(run, page.locator('form[name=manage_coteachers] [type=submit]'))
        run.check('Deleting them takes them off the class again', coteacher not in cls.get_teachers())


QUIZ_FORM = 'Release check teacher quiz'


@scenario('Teacher registration > Teacher quiz', 'Teacher registration > Teacher quiz > Create a new custom form and '
          'link it to the module')
def teacher_quiz(run):
    from esp.customforms.DynamicModel import DynamicModelHandler
    from esp.customforms.models import Form
    from esp.users.models import Record
    from scenarios.custom_forms import CUSTOM_FORM, add, create, link_to_module, start_form
    prog = program()
    with temp_user('relteach', 'Teacher') as teacher, modules_enabled(prog, 'TeacherQuizModule'), \
            tags_set({'quiz_form_id': None}, target=prog):
        try:
            run.login_as('admin')
            start_form(run, QUIZ_FORM, 'Made by the release check.')
            add(run, 'Generic', 'radio', 'Where do teachers check in?',
                options=['Room 101', 'The front desk', 'Outside'], correct=1)
            link_to_module(run, 'teach', 'Teacher Logistics Quiz')
            run.shot('A quiz question with "The front desk" marked as the right answer, linked to the quiz module',
                     locator=run.page.locator('#form_toolbox'))
            create(run)
            form = Form.objects.filter(title=QUIZ_FORM).first()
            run.require('The quiz form was saved', form is not None)
            from esp.tagdict.models import Tag
            run.check('Linking it sets Splash Dev\'s quiz form', Tag.getProgramTag('quiz_form_id', prog) == str(form.id))

            run.login_as(teacher.username)
            page = run.page
            run.goto(f'{TEACH}/quiz')
            quiz = page.locator(CUSTOM_FORM)
            run.shot('The quiz as a teacher sees it', full_page=False)
            quiz.locator('label', has_text='Room 101').click()
            submit(run, quiz.locator('[type=submit]').last)
            run.check('A wrong answer is refused', 'Incorrect answer' in page.inner_text('body'))
            run.shot('After a wrong answer', full_page=False)
            page.locator(CUSTOM_FORM).locator('label', has_text='The front desk').click()
            submit(run, page.locator(CUSTOM_FORM).locator('[type=submit]').last)
            run.check('The right answer completes the quiz', Record.objects.filter(
                user=teacher, program=prog, event__name='teacher_quiz_done').exists())
            run.shot('After the right answer', full_page=False)
        finally:
            for form in Form.objects.filter(title=QUIZ_FORM):
                DynamicModelHandler(form).deleteTable()
                form.delete()


@scenario('Teacher registration > Teacher meetings/interviews')
def teacher_events(run):
    import datetime
    from esp.cal.models import Event, EventType
    from esp.users.models import UserAvailability
    prog = program()
    start = datetime.datetime.combine(datetime.date.today() + datetime.timedelta(days=2), datetime.time(10))
    with temp_user('relteach', 'Teacher') as teacher, modules_enabled(prog, 'TeacherEventsModule'), \
            new_rows_removed(Event):
        interview = Event.objects.create(program=prog, event_type=EventType.objects.get(description='Teacher Interview'),
                                         start=start, end=start + datetime.timedelta(minutes=30),
                                         short_description='Release check interview', description='Interview')
        Event.objects.create(program=prog, event_type=EventType.objects.get(description='Teacher Training'),
                             start=start + datetime.timedelta(hours=2), end=start + datetime.timedelta(hours=3),
                             short_description='Release check training', description='Training')
        run.login_as(teacher.username)
        page = run.page
        run.goto(f'{TEACH}/event_signup')
        calendar = page.locator('.fc-event', has_text='interview')
        try:
            page.locator('.fc-event').first.wait_for(timeout=8000)
            loaded = True
        except Exception:
            loaded = False
        run.check('The calendar (loaded from cdn.jsdelivr.net) shows the meetings', loaded)
        run.shot('Teacher meetings and interviews')
        if loaded and calendar.count():
            calendar.first.click()
        else:
            page.evaluate(f"() => {{ document.getElementById('id_event_type_{interview.event_type_id}').value = "
                          f"'{interview.id}'; document.getElementById('submit-btn').disabled = false; }}")
            run.note('The calendar did not show the interview, so the scenario chose it in the hidden form.')
        run.shot('The interview chosen', full_page=False)
        submit(run, page.locator('#submit-btn'))
        run.check('Confirming signs the teacher up for the interview',
                  UserAvailability.objects.filter(user=teacher, event=interview).exists())
        run.check('and emails the directors about it', any('director' in str(m.get('To', '')) for m in run.emails()),
                  [(m.get('To'), m.get('Subject')) for m in run.emails()])
        run.shot('After confirming', full_page=False)


@scenario('Teacher registration > Teacher onsite webapp (/teach/…/teacheronsite) > Schedule',
          'Teacher registration > Teacher onsite webapp (/teach/…/teacheronsite) > Map',
          'Teacher registration > Teacher onsite webapp (/teach/…/teacheronsite) > Section details/rosters',
          'Teacher registration > Teacher onsite webapp (/teach/…/teacheronsite) > Teacher survey/survey results')
def teacher_onsite(run):
    from django.contrib.auth.models import Group
    from esp.program.models import ClassSection
    from esp.users.models import Permission, Record
    prog = program()
    sec = ClassSection.objects.get(id=1)
    teacher = sec.parent_class.get_teachers()[0]
    student = sec.students().order_by('id').first()
    # The seed has no Teacher/Webapp deadline
    with new_rows_removed(Permission, Record), onsite_rows():
        Permission.objects.create(permission_type='Teacher/Webapp', role=Group.objects.get(name='Teacher'),
                                  program=prog)
        acknowledge(teacher)
        run.login_as(teacher.username)
        page = run.page
        run.goto(f'{TEACH}/teacheronsite')
        run.check(f'The schedule lists {sec.emailcode()}', sec.parent_class.title in page.inner_text('body'))
        run.shot('The teacher onsite schedule')
        run.check('There is no map tab (it needs a Google Maps key and the program_center tag)',
                  page.locator('a[href$="onsitemap"]').count() == 0)
        run.manual('With GOOGLE_MAPS_EMBED_KEY and the program_center tag set, open the map tab on a phone.')
        run.goto(f'{TEACH}/onsitedetails/{sec.id}')
        run.shot(f'Details for {sec.emailcode()}')
        run.goto(f'{TEACH}/onsiteroster/{sec.id}')
        run.shot(f'The roster for {sec.emailcode()}')
        # The checkbox is hidden behind an icon that toggles it
        icon = page.locator(f'td:has(> input[name=attending][data-username="{student.username}"]) > i')
        with page.expect_response(lambda r: 'attendance' in r.url and r.request.method == 'POST'):
            icon.click()
        run.shot('After ticking a student as attending', full_page=False)
        run.check(f'Ticking {student.username} on the roster records them as attending',
                  sec.students(verbs=['Attended']).filter(id=student.id).exists())
        run.goto(f'{TEACH}/onsitesurvey')
        run.shot('The teacher survey in the webapp')
        run.goto(f'{TEACH}/onsitesurvey/review')
        run.shot('Survey results in the webapp')
