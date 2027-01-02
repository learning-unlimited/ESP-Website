"""Custom forms: building them, and teachers and students filling them in during registration."""

from scenarios import cleanup, scenario
from scenarios.program_management import PROG, program, submit

TEACHER_FORM = 'Release check teacher form'
STUDENT_FORM = 'Release check student form'
LABEL_HTML = 'Favorite <b>color</b>'
HELP_HTML = 'Use <i>one</i> word'
INSTRUCTIONS_HTML = 'Please answer <a href="https://example.org/">honestly</a>.'
MAJOR = 'Release check major'
BAD_PHONE = '555-555-0199'
PHONE = '(544) 555-0199'


def release_form(title):
    from esp.customforms.models import Form
    return Form.objects.filter(title=title).first()


def custom_form_modules():
    from esp.program.models import ProgramModule
    return {h: ProgramModule.objects.get(handler=h) for h in ('TeacherCustomFormModule', 'StudentCustomFormModule')}


def enable(prog, handler):
    """Turn a custom form module on for the program; returns whether it was off."""
    module = custom_form_modules()[handler]
    if prog.program_modules.filter(id=module.id).exists():
        return False
    prog.program_modules.add(module)
    return True


def disable(prog, handler):
    prog.program_modules.remove(custom_form_modules()[handler])


def completion_records(prog, username, event):
    """The user's records of having done a custom form step."""
    from esp.users.models import Record
    return list(Record.objects.filter(user__username=username, program=prog, event__name=event))


def restore_completion(prog, username, event, before):
    """Put these records back, since submitting a form replaces them with a new one."""
    from esp.users.models import Record
    Record.objects.filter(user__username=username, program=prog, event__name=event).delete()
    for record in before:
        record.save(force_insert=True)


@cleanup
def remove_release_forms():
    from esp.customforms.DynamicModel import DynamicModelHandler
    from esp.customforms.models import Form
    from esp.tagdict.models import Tag
    prog = program()
    for form in Form.objects.filter(title__in=[TEACHER_FORM, STUDENT_FORM]):
        for key in ('teach_extraform_id', 'learn_extraform_id'):
            if Tag.getProgramTag(key, prog) == str(form.id):
                Tag.unSetTag(key, target=prog)
        DynamicModelHandler(form).deleteTable()
        form.delete()


def open_panel(run, name):
    header = run.page.locator('#form_toolbox h3', has_text=name)
    if 'ui-state-active' not in (header.get_attribute('class') or ''):
        header.click()
        run.page.wait_for_timeout(400)


def add(run, category, elem, label='', help_text='', required=False, options=(), correct=None):
    """Add a field (or instructions, a section or a page) from the Fields panel; `correct` marks the
    option with that index as the right answer."""
    page = run.page
    open_panel(run, 'Fields')
    page.select_option('#cat_selector', category)
    page.select_option('#elem_selector', elem)
    page.fill('#id_question', label)
    if page.locator('#id_instructions').is_visible():
        page.fill('#id_instructions', help_text)
    if page.locator('#id_required').is_enabled():
        page.locator('#id_required').set_checked(required)
    for i, text in enumerate(options):
        boxes = page.locator('#multi_options .option_element input[type=text]')
        if i >= boxes.count():
            page.locator('#multi_options .option_element input[value="+"]').last.click()
        boxes.nth(i).fill(text)
    if correct is not None:
        page.locator('#multi_options .option_element input[type=checkbox]').nth(correct).check()
    page.click('#button_add')


def remove(wrapper, button):
    """Click a piece's X button, which shows while the mouse is over the piece's own edge."""
    wrapper.hover(position={'x': 3, 'y': 3})
    wrapper.locator(button).click()


def field_wrapper(run, text):
    return run.page.locator('.preview_area .field_wrapper', has_text=text)


def link_to_module(run, tl, module_title):
    page = run.page
    open_panel(run, 'Link to a Program or Course')
    page.select_option('#links_id_main', 'Program')
    page.select_option('#links_id_specify', 'particular')
    page.select_option('#links_id_pick', str(program().id))
    page.select_option('#links_id_tl', tl)
    page.select_option('#links_id_module', label=module_title)


def start_form(run, title, description):
    run.goto('/customforms/create')
    open_panel(run, 'Form information')
    run.page.fill('#input_form_title', title)
    run.page.dispatch_event('#input_form_title', 'change')
    run.page.fill('#input_form_description', description)
    run.page.dispatch_event('#input_form_description', 'change')


def create(run):
    with run.page.expect_navigation(url='**/customforms/'):
        run.page.click('#submit')


@scenario('Custom forms > Adding, editing, removing fields/instructions/pages/sections',
          'Custom forms > HTML in field labels/help texts', 'Custom forms > Teacherinfo and contactinfo fields')
def build_forms(run):
    from esp.customforms.models import Field, Section
    from esp.tagdict.models import Tag
    prog = program()
    remove_release_forms()
    turned_on = [h for h in custom_form_modules() if enable(prog, h)]
    try:
        run.login_as('admin')
        run.goto('/customforms/')
        run.shot('Custom forms home page')
        start_form(run, TEACHER_FORM, 'Made by the release check.')
        add(run, 'Generic', 'textField', LABEL_HTML, HELP_HTML, required=True)
        add(run, 'NotReallyFields', 'instructions', INSTRUCTIONS_HTML)
        add(run, 'Generic', 'radio', 'Pick a snack', options=['Apples', 'Pretzels', 'Grapes'])
        add(run, 'Generic', 'longAns', 'Remove this field')
        add(run, 'Generic', 'numeric', 'How old are you?')
        run.shot('The first section with five fields', locator=run.page.locator('.preview_area'))

        remove(field_wrapper(run, 'Remove this field'), '> .wrapper_button')
        run.check('Clicking X removes a field', field_wrapper(run, 'Remove this field').count() == 0)
        field_wrapper(run, 'How old are you?').click()
        run.page.fill('#id_question', 'Age in years')
        run.page.click('#button_add')
        run.check('Editing a field changes its label in place',
                  field_wrapper(run, 'Age in years').count() == 1 and field_wrapper(run, 'How old are you?').count() == 0)
        field_wrapper(run, 'Age in years').click()

        add(run, 'NotReallyFields', 'section', 'About your teaching', 'Linked to your teacher profile')
        add(run, 'TeacherInfo', 'TeacherInfo_major', 'Major/department')
        add(run, 'ContactInfo', 'ContactInfo_phone_day', 'Daytime phone')
        add(run, 'NotReallyFields', 'section', 'Remove this section')
        remove(run.page.locator('.outline', has_text='Remove this section'), '> .section_button')
        run.check('Clicking X on a section removes it',
                  run.page.locator('.outline', has_text='Remove this section').count() == 0)
        add(run, 'NotReallyFields', 'page', 'Second page')
        add(run, 'Generic', 'dropdown', 'T-shirt size', options=['Small', 'Medium', 'Large'])
        add(run, 'NotReallyFields', 'page', 'Page to remove')
        pages = run.page.locator('.pages > .form_preview')
        before = pages.count()
        remove(pages.last, '> .preview_button')
        run.check('Clicking X on a page removes it', pages.count() == before - 1, f'{before} -> {pages.count()}')
        run.shot('The finished teacher form: two sections on page one, a dropdown on page two',
                 locator=run.page.locator('.preview_area'))
        link_to_module(run, 'teach', 'Teacher Custom Form')
        run.shot('Linking it to the Teacher Custom Form module of Splash Dev', locator=run.page.locator('#form_toolbox'))
        create(run)
        form = release_form(TEACHER_FORM)
        run.require('The teacher form was saved', form is not None)
        fields = {f.label: f for f in Field.objects.filter(form=form)}
        run.check('Its fields were saved, without the removed one',
                  set(fields) == {LABEL_HTML, INSTRUCTIONS_HTML, 'Pick a snack', 'Age in years', 'Major/department',
                                  'Daytime phone', 'T-shirt size'}, sorted(fields))
        run.check('HTML in the label and help text was kept as written',
                  LABEL_HTML in fields and fields[LABEL_HTML].help_text == HELP_HTML)
        run.check('The linked fields are saved as teacher profile and contact fields',
                  fields.get('Major/department') and fields['Major/department'].field_type == 'TeacherInfo_major'
                  and fields.get('Daytime phone') and fields['Daytime phone'].field_type == 'ContactInfo_phone_day')
        sections = list(Section.objects.filter(page__form=form).order_by('page__seq', 'seq')
                        .values_list('page__seq', 'title'))
        run.check('There are two pages: two sections on the first, one on the second',
                  [s[0] for s in sections] == [0, 0, 1] and 'Remove this section' not in [s[1] for s in sections],
                  sections)
        run.check('Splash Dev uses it as the teacher custom form',
                  Tag.getProgramTag('teach_extraform_id', prog) == str(form.id))

        start_form(run, STUDENT_FORM, 'Made by the release check.')
        add(run, 'Generic', 'textField', 'What is your favorite subject?', required=True)
        add(run, 'Generic', 'radio_yesno', 'Is this your first Splash?')
        link_to_module(run, 'learn', 'Student Custom Form')
        create(run)
        form = release_form(STUDENT_FORM)
        run.require('The student form was saved', form is not None)
        run.check('Splash Dev uses it as the student custom form',
                  Tag.getProgramTag('learn_extraform_id', prog) == str(form.id))
        run.goto('/customforms/')
        run.shot('Both forms on the custom forms home page')
    finally:
        for h in turned_on:
            disable(prog, h)


CUSTOM_FORM = 'form:has([name$="current_step"])'


def answer_page(run):
    """Fill in every empty input on the current custom form page."""
    page = run.page
    form = page.locator(CUSTOM_FORM)
    for box in form.locator('input[type=text]:visible, textarea:visible').all():
        if not box.input_value():
            box.fill('Release check answer')
    for name in set(form.locator('input[type=radio]:visible').evaluate_all('es => es.map(e => e.name)')):
        form.locator(f'input[type=radio][name="{name}"]').first.check()
    for select in form.locator('select:visible').all():
        select.select_option(index=1)


def next_or_submit(run):
    submit(run, run.page.locator(CUSTOM_FORM).locator('[type=submit]').last)


@scenario('Custom forms > Student/teacher modules', 'Teacher registration > Teacher custom form',
          'Teacher registration > Teacher custom form > Create a new custom form and link it to the module',
          'Teacher registration > Teacher custom form > You should be able to fill out the form during registration as '
          'a teacher and view the responses from /customforms as an admin',
          'Teacher registration > Teacher custom form > Verify that the form is only visible to teachers (it should ask '
          'you to log in if you aren\'t, and supply a helpful error message if you have a different account type)',
          title='Custom forms: a teacher fills in the teacher form', themed=True, needs=['build_forms'])
def teacher_form(run):
    from esp.customforms.DynamicModel import DynamicModelHandler
    from esp.customforms.models import Field
    from esp.users.models import ESPUser
    prog = program()
    form = release_form(TEACHER_FORM)
    run.require('The teacher form exists (made by the build_forms scenario)', form is not None)
    teacher = ESPUser.objects.get(username='teacher1')
    profile = teacher.getLastProfile()
    old = (profile.teacher_info.major, profile.contact_user.phone_day)
    done_before = completion_records(prog, 'teacher1', 'teacher_extra_form_done')
    turned_on = enable(prog, 'TeacherCustomFormModule')
    try:
        run.login_as('teacher1')
        run.goto(f'/teach/{PROG}/teacherreg')
        run.shot('Teacher registration lists the extra information step')
        run.check('Teacher registration links to "Additional Teacher Information"',
                  run.page.get_by_text('Additional Teacher Information').count() > 0)
        run.goto(f'/teach/{PROG}/extraform')
        label = run.page.locator('label', has_text='Favorite color')
        run.check('The label\'s HTML is shown as formatting, not as tags',
                  label.locator('b').count() == 1 and '<b>' not in label.inner_text(), label.inner_html())
        run.check('The instructions show their HTML as formatting (a link)',
                  run.page.locator('a[href="https://example.org/"]', has_text='honestly').count() == 1)
        run.page.locator('img.qmark').first.hover()
        tip = run.page.locator('.qtip:visible')
        tip.first.wait_for(timeout=5000)
        run.shot('Hovering over the ? next to "Favorite color" shows its help text', full_page=False)
        run.check('The help text tooltip shows its HTML as formatting',
                  tip.locator('i', has_text='one').count() == 1, tip.first.inner_html())
        field = {f.field_type: f'[name="question_{f.id}"]' for f in Field.objects.filter(form=form)}
        major, phone = run.page.locator(field['TeacherInfo_major']), run.page.locator(field['ContactInfo_phone_day'])
        run.check("The linked fields start with teacher1's major and daytime phone from their profile",
                  (major.input_value(), phone.input_value()) == old, (major.input_value(), phone.input_value()))
        major.fill(MAJOR)
        phone.fill(BAD_PHONE)
        answer_page(run)
        age = run.page.locator(field['numeric'])
        age.fill('16')
        run.page.locator(CUSTOM_FORM).locator('[type=submit]').last.click()
        run.page.wait_for_timeout(500)
        error = run.page.locator(CUSTOM_FORM).locator('.error:visible, label.error:visible')
        run.check('An age of 16 is refused, as the number field allows 0 to 10 unless set otherwise',
                  'extraform' in run.page.url and 'less than or equal to 10' in ' '.join(error.all_inner_texts()),
                  error.all_inner_texts())
        age.fill('9')
        next_or_submit(run)
        message = run.page.get_by_text('Enter a valid phone number').first
        run.require(f'The page refuses the phone number {BAD_PHONE} (555 is not a real area code)', message.count())
        colours = message.evaluate("""e => { const s = getComputedStyle(e); let b = e, bg;
            do { bg = getComputedStyle(b).backgroundColor; b = b.parentElement; }
            while (b && (bg == 'rgba(0, 0, 0, 0)' || bg == 'transparent'));
            return s.color + ' on ' + bg; }""")
        run.shot(f'The phone number error ({colours})', locator=run.page.locator(field['ContactInfo_phone_day'])
                 .locator('xpath=ancestor::div[contains(@class, "form_field") or contains(@class, "optional") '
                          'or contains(@class, "required")][last()]'))
        run.note(f'The phone number error is drawn {colours}; check it can be read.')
        run.page.locator(field['ContactInfo_phone_day']).fill(PHONE)
        run.shot('Page one of the teacher form, filled in')
        next_or_submit(run)
        answer_page(run)
        run.shot('Page two of the teacher form')
        next_or_submit(run)
        run.shot('After submitting')
        profile = ESPUser.objects.get(username='teacher1').getLastProfile()
        saved = (profile.teacher_info.major, str(profile.contact_user.phone_day))
        run.check("Submitting updates teacher1's major and daytime phone", saved == (MAJOR, PHONE), saved)
        responses = DynamicModelHandler(form).createDynModel().objects.filter(user=teacher)
        run.check('A response from teacher1 was saved', responses.exists())
        run.login_as('admin')
        run.goto(f'/customforms/responses/{form.id}/')
        run.page.wait_for_load_state('networkidle')
        run.shot('Responses to the teacher form')
        run.new_context()
        run.goto(f'/teach/{PROG}/extraform')
        run.check('Logged out, the teacher form asks you to log in', 'login' in run.page.url.lower()
                  or run.page.locator('input[type=password]').count() > 0, run.page.url)
        run.shot('The teacher form, logged out', full_page=False)
        run.login_as('student1')
        run.goto(f'/teach/{PROG}/extraform')
        run.check('A student is refused the teacher form', run.page.locator(CUSTOM_FORM).count() == 0)
        run.shot('The teacher form, as a student', full_page=False)
    finally:
        if turned_on:
            disable(prog, 'TeacherCustomFormModule')
        restore_completion(prog, 'teacher1', 'teacher_extra_form_done', done_before)
        profile = ESPUser.objects.get(username='teacher1').getLastProfile()
        profile.teacher_info.major, profile.contact_user.phone_day = old
        profile.teacher_info.save()
        profile.contact_user.save()


@scenario('Custom forms > Student/teacher modules', 'Student registration > Student custom form',
          title='Custom forms: a student fills in the student form',
          themed=True, needs=['build_forms'])
def student_form(run):
    from esp.customforms.DynamicModel import DynamicModelHandler
    from esp.users.models import ESPUser
    prog = program()
    form = release_form(STUDENT_FORM)
    run.require('The student form exists (made by the build_forms scenario)', form is not None)
    done_before = completion_records(prog, 'student1', 'student_extra_form_done')
    turned_on = enable(prog, 'StudentCustomFormModule')
    try:
        run.login_as('student1')
        run.goto(f'/learn/{PROG}/studentreg')
        run.shot('Student registration lists the extra information step')
        run.check('Student registration links to "Additional Student Information"',
                  run.page.get_by_text('Additional Student Information').count() > 0)
        run.goto(f'/learn/{PROG}/extraform')
        answer_page(run)
        run.shot('The student form, filled in')
        next_or_submit(run)
        run.shot('After submitting')
        student = ESPUser.objects.get(username='student1')
        run.check('A response from student1 was saved',
                  DynamicModelHandler(form).createDynModel().objects.filter(user=student).exists())
    finally:
        if turned_on:
            disable(prog, 'StudentCustomFormModule')
        restore_completion(prog, 'student1', 'student_extra_form_done', done_before)
