"""Program initial setup: creating a program from a previous one, its resources,
deadlines and volunteer shifts, the settings pages, and deleting a program.

Most scenarios build on each other: the first creates a program from the seeded
Splash Dev program and the ones that need it set it up.
"""

import time
from datetime import timedelta

from scenarios import cleanup, scenario
from scenarios.program_management import flush_cache
from scenarios.support import tags_set

TEMPLATE_URL = 'SplashDev/2026'
STAMP = time.strftime('%H%M%S')
# Shared between this module's scenarios: the program the first one creates
STATE = {}
DATE = '%m/%d/%Y'
DATETIME = '%m/%d/%Y %H:%M'


def program(url):
    from esp.program.models import Program
    return Program.objects.get(url=url)


@cleanup
def remove_template_additions():
    """Take the resource type, floating resource and distinctive settings added to the template program back off it."""
    from esp.program.modules.base import ProgramModuleObj
    from esp.program.modules.program_settings import ClassRegModuleInfo, StudentClassRegModuleInfo
    from esp.resources.models import Resource, ResourceType
    from esp.tagdict.models import Tag
    old = program(TEMPLATE_URL)
    Resource.objects.filter(name='Release check cart', event__program=old).delete()
    ResourceType.objects.filter(name='Release check projector', program=old).delete()
    saved = STATE.pop('template_settings', None)
    if saved:
        ClassRegModuleInfo.objects.filter(program=old).update(class_max_size=saved['class_max_size'])
        StudentClassRegModuleInfo.objects.filter(program=old).update(priority_limit=saved['priority_limit'])
        ProgramModuleObj.objects.filter(id=saved['module']).update(seq=saved['seq'], required_label=saved['label'])
    Tag.objects.filter(key='release_check_marker').delete()
    flush_cache()


def new_program(run):
    run.require('The program created in "Program creation" exists', STATE.get('url'),
                'that scenario failed')
    return program(STATE['url'])


def submit(run, locator):
    with run.page.expect_navigation():
        locator.click()
    run.page.wait_for_load_state('load')


def open_step(run, title):
    """Expand a collapsible section on the resources page (an expand display, or an accordion since #6063)."""
    head = run.page.locator('button.dsphead, button.accordion-button', has_text=title).first
    if 'active' not in (head.get_attribute('class') or '') and head.get_attribute('aria-expanded') != 'true':
        head.click()
        run.page.wait_for_timeout(400)


def select_all(locator):
    values = locator.locator('option').evaluate_all('os => os.map(o => o.value)')
    locator.select_option(values)


def run_import(run, action, source_name, what, fill=None):
    """Start an import on the resources or volunteer page, screenshot the review step, complete it."""
    if action:
        form = run.page.locator(f'form[action$="{action}"]')
    else:
        form = run.page.locator('form:has(input[name=import])')
    form.locator('select[name=program]').select_option(label=source_name)
    for name, value in (fill or {}).items():
        field = form.locator(f'[name={name}]')
        if value is True:
            field.check()
        else:
            field.fill(value)
    submit(run, form.locator('[type=submit]'))
    run.shot(f'Importing {what} from {source_name}: the review list before completing the import')
    complete = run.page.locator('input[value="Complete Import"]')
    run.require(f'The {what} import shows a "Complete Import" step', complete.count(),
                run.page.inner_text('body')[:300])
    submit(run, complete)


def section(field):
    """The collapsible section (.dspcont, or .accordion-collapse since #6063) holding an element."""
    return field.locator('xpath=ancestor::*[contains(concat(" ", @class, " "), " dspcont ")'
                         ' or contains(concat(" ", @class, " "), " accordion-collapse ")][1]')


def section_submit(field):
    """The save button of the section holding a field (tag pages have one per section)."""
    return section(field).locator('[type=submit]').first


def shot_section(run, caption, field):
    """Expand the section holding a field and screenshot just that section."""
    run.reveal(field)
    run.shot(caption, locator=section(field).first)


def first_day(prog):
    slots = prog.getTimeSlots()
    return slots[0].start if slots else None


def deadline_row(run, perm_type):
    return run.page.locator('#manage_form tr', has=run.page.locator('span.bituri', has_text=perm_type)).first


def role_deadline_open(prog, perm_type):
    from esp.users.models import Permission
    return Permission.valid_objects().filter(program=prog, permission_type=perm_type, user__isnull=True).exists()


@scenario('Program initial setup > Program creation', 'Based on a previous program',
          'Importing from a previous program imports CRMI, SCRMI, and most tags',
          'Importing from a previous program imports all custom modules')
def program_creation(run):
    from esp.program.models import Program
    from esp.program.modules.program_settings import ClassRegModuleInfo, StudentClassRegModuleInfo
    from esp.program.modules.base import ProgramModuleObj
    from esp.tagdict.models import Tag
    old = program(TEMPLATE_URL)
    marked = ProgramModuleObj.objects.filter(program=old).order_by('id').first()
    STATE['template_settings'] = {
        'class_max_size': ClassRegModuleInfo.objects.get(program=old).class_max_size,
        'priority_limit': StudentClassRegModuleInfo.objects.get(program=old).priority_limit,
        'module': marked.id, 'seq': marked.seq, 'label': marked.required_label}
    # Distinctive settings on the template program, so the copies can be recognised
    ClassRegModuleInfo.objects.filter(program=old).update(class_max_size=37)
    StudentClassRegModuleInfo.objects.filter(program=old).update(priority_limit=5)
    Tag.setTag('release_check_marker', target=old, value='copied-' + STAMP)
    ProgramModuleObj.objects.filter(id=marked.id).update(seq=987, required_label='Release check label')

    run.login_as('admin')
    run.goto('/manage/newprogram/')
    run.shot('The program creation form, before choosing a template program')
    with run.page.expect_navigation():
        run.page.select_option('#id_program_choose', str(old.id))
    run.shot(f'With {old.niceName()} chosen as the template: the form is filled in from it')
    term = 'R' + STAMP
    run.page.fill('input[name=term]', term)
    run.page.fill('input[name=term_friendly]', 'Release Check ' + STAMP)
    submit(run, run.page.locator('input[value="Make Program Happen!"]'))
    run.shot('After "Make Program Happen!": the new program\'s resources page')

    new = Program.objects.filter(url__endswith='/' + term).first()
    run.require('The new program exists', new is not None, f'term {term}')
    STATE['url'] = new.url
    run.note(f'Created {new.url} from {old.url}')
    crmi = ClassRegModuleInfo.objects.get(program=new)
    scrmi = StudentClassRegModuleInfo.objects.get(program=new)
    run.check('Class registration settings (CRMI) were copied: class_max_size 37', crmi.class_max_size == 37,
              crmi.class_max_size)
    run.check('Student class registration settings (SCRMI) were copied: priority_limit 5',
              scrmi.priority_limit == 5, scrmi.priority_limit)
    run.check('Program tags were copied', Tag.getProgramTag('release_check_marker', new) == 'copied-' + STAMP,
              Tag.getProgramTag('release_check_marker', new))
    old_mods = set(old.program_modules.values_list('id', flat=True))
    new_mods = set(new.program_modules.values_list('id', flat=True))
    run.check('The new program has the same modules as the template', old_mods == new_mods,
              f'{len(new_mods)} of {len(old_mods)}; missing {sorted(old_mods - new_mods)[:10]}')
    copy = ProgramModuleObj.objects.filter(program=new, module=marked.module).first()
    run.check('Module order and labels were copied (one module set to seq 987)',
              copy is not None and copy.seq == 987 and copy.required_label == 'Release check label',
              copy and (copy.seq, copy.required_label))


@scenario('Program initial setup > Timeslots', 'Timeslots > Import', needs=['program_creation'])
def timeslots(run):
    old, new = program(TEMPLATE_URL), new_program(run)
    start = first_day(old) + timedelta(days=364)
    run.login_as('admin')
    run.goto(f'/manage/{new.url}/resources')
    open_step(run, 'Step 1: Create Timeslots')
    form = run.page.locator('form[action$="/resources/timeslot"]')
    form.locator('[name=name]').fill('Release check slot')
    form.locator('[name=description]').fill('Added by hand')
    form.locator('[name=start]').fill((start - timedelta(days=1)).strftime('%m/%d/%Y 09:00'))
    form.locator('[name=hours]').fill('0')
    form.locator('[name=minutes]').fill('50')
    run.shot('Adding a timeslot by hand', full_page=False)
    submit(run, form.locator('[type=submit]'))
    run.check('The hand-made timeslot was saved', any(t.short_description == 'Release check slot'
                                                      for t in new.getTimeSlots()))
    open_step(run, 'Step 1: Create Timeslots')
    run_import(run, '/resources/timeslot_import', old.niceName(), 'timeslots',
               {'start_date': start.strftime(DATE)})
    open_step(run, 'Step 1: Create Timeslots')
    run.shot('After the import: the timeslot list')
    run.check('Every template timeslot was imported', len(new.getTimeSlots()) == len(old.getTimeSlots()) + 1,
              f'{len(new.getTimeSlots())} timeslots; template has {len(old.getTimeSlots())}')


@scenario('Program initial setup > Resource Types', 'Resource Types > Import', needs=['program_creation'])
def resource_types(run):
    from esp.resources.models import ResourceType
    old, new = program(TEMPLATE_URL), new_program(run)
    name = 'Release check projector'
    run.login_as('admin')
    # Seeded programs have no program-specific resource types to import, so add one to the template
    run.goto(f'/manage/{old.url}/resources')
    open_step(run, 'Step 2')
    form = run.page.locator('form[action$="/resources/restype"]')
    form.locator('[name=name]').fill(name)
    form.locator('[name=description]').fill('A projector and screen')
    form.locator('[name="resourcechoices-0-choice"]').fill('Projector with HDMI')
    run.shot(f'Adding a resource type to {old.niceName()}', full_page=False)
    submit(run, form.locator('[type=submit]'))
    run.check(f'The resource type was added to {old.niceName()}',
              ResourceType.objects.filter(program=old, name=name).exists())

    run.goto(f'/manage/{new.url}/resources')
    open_step(run, 'Step 2')
    run_import(run, '/resources/restype_import', old.niceName(), 'resource types')
    open_step(run, 'Step 2')
    run.shot('After the import: the new program\'s resource types')
    copied = ResourceType.objects.filter(program=new, name=name).first()
    run.check('The resource type was imported', copied is not None)
    run.check('Its choices came with it', copied is not None and 'Projector with HDMI' in (copied.choices or []),
              copied and copied.choices)


@scenario('Program initial setup > Classrooms', 'Classrooms > Import', needs=['timeslots'])
def classrooms(run):
    old, new = program(TEMPLATE_URL), new_program(run)
    run.login_as('admin')
    run.goto(f'/manage/{new.url}/resources')
    open_step(run, 'Step 3')
    form = run.page.locator('form[action$="/resources/classroom"]')
    form.locator('[name=room_number]').fill('RC-101')
    select_all(form.locator('[name=times_available]'))
    form.locator('[name=num_students]').fill('25')
    run.shot('Adding a classroom by hand', full_page=False)
    submit(run, form.locator('[type=submit]'))
    run.check('The hand-made classroom was saved', any(r.name == 'RC-101' for r in new.getClassrooms()))

    open_step(run, 'Step 3')
    run_import(run, '/resources/classroom_import', old.niceName(), 'classrooms',
               {'complete_availability': True, 'import_furnishings': True})
    open_step(run, 'Step 3')
    run.shot('After the import: the classroom list')
    old_rooms = {r.name for r in old.getClassrooms()}
    new_rooms = {r.name for r in new.getClassrooms()}
    run.check('Every template classroom was imported', old_rooms <= new_rooms,
              f'missing {sorted(old_rooms - new_rooms)}')


@scenario('Program initial setup > Floating resources', 'Floating resources > Import',
          needs=['timeslots', 'resource_types'])
def floating_resources(run):
    old, new = program(TEMPLATE_URL), new_program(run)
    name = 'Release check cart'
    run.login_as('admin')
    run.goto(f'/manage/{old.url}/resources')
    open_step(run, 'Step 4')
    form = run.page.locator('form[action$="/resources/equipment"]')
    form.locator('[name=name]').fill(name)
    select_all(form.locator('[name=times_available]'))
    form.locator('[name=num_items]').fill('2')
    form.locator('[name=resource_type]').select_option(label='Release check projector')
    run.shot(f'Adding a floating resource to {old.niceName()}', full_page=False)
    submit(run, form.locator('[type=submit]'))
    run.check(f'The floating resource was added to {old.niceName()}',
              any(r.name == name for r in old.getFloatingResources()))

    run.goto(f'/manage/{new.url}/resources')
    open_step(run, 'Step 4')
    run_import(run, '/resources/equipment_import', old.niceName(), 'floating resources',
               {'complete_availability': True})
    open_step(run, 'Step 4')
    run.shot('After the import: the new program\'s floating resources')
    run.check('The floating resource was imported', any(r.name == name for r in new.getFloatingResources()))


@scenario('Program initial setup > Deadlines', 'Change deadlines', needs=['program_creation'])
def deadlines(run):
    from esp.users.models import Permission
    new = new_program(run)
    run.login_as('admin')
    run.goto(f'/manage/{new.url}/deadlines')
    run.shot('The deadlines page of the new program')

    row = deadline_row(run, 'Student/All')
    run.reveal(row).locator('input[name$=end_date]').fill('12/31/2030 18:00')
    submit(run, row.locator('input[value=Save]'))
    shot_section(run, 'After changing the end of Student/All to 12/31/2030 18:00 and saving',
                 deadline_row(run, 'Student/All'))
    perm = Permission.objects.filter(program=new, permission_type='Student/All', user__isnull=True).first()
    ends = perm.end_date.strftime(DATETIME) if perm and perm.end_date else None
    run.check('Student/All now ends 12/31/2030 18:00', ends == '12/31/2030 18:00', ends)

    submit(run, run.reveal(deadline_row(run, 'Teacher/All')).locator('a:has-text("Close")'))
    shot_section(run, 'After closing Teacher/All', deadline_row(run, 'Teacher/All'))
    run.check('Teacher/All is closed', not role_deadline_open(new, 'Teacher/All'))
    submit(run, run.reveal(deadline_row(run, 'Teacher/All')).locator('a:has-text("Open")'))
    shot_section(run, 'After reopening Teacher/All', deadline_row(run, 'Teacher/All'))
    run.check('Teacher/All is open again', role_deadline_open(new, 'Teacher/All'))


@scenario('Program initial setup > Volunteer timeslot setup', 'Volunteer timeslot setup > Import',
          needs=['program_creation'])
def volunteer_timeslots(run):
    from esp.program.models import VolunteerRequest
    old, new = program(TEMPLATE_URL), new_program(run)
    day = first_day(old) + timedelta(days=364)
    run.login_as('admin')
    run.goto(f'/manage/{new.url}/volunteering')
    form = run.page.locator('form:has([name=num_volunteers])')
    form.locator('[name=start_time]').fill(day.strftime('%m/%d/%Y 07:30'))
    form.locator('[name=end_time]').fill(day.strftime('%m/%d/%Y 09:00'))
    form.locator('[name=num_volunteers]').fill('4')
    form.locator('[name=description]').fill('Release check: morning check-in')
    run.shot('Adding a volunteer shift by hand')
    submit(run, form.locator('[type=submit]'))
    run.check('The hand-made shift was saved', VolunteerRequest.objects.filter(
        program=new, timeslot__description='Release check: morning check-in').exists())

    run_import(run, None, old.niceName(), 'volunteer shifts', {'start_date': day.strftime(DATE)})
    run.shot('After the import: the new program\'s volunteer shifts')
    old_n = VolunteerRequest.objects.filter(program=old).count()
    new_n = VolunteerRequest.objects.filter(program=new).count()
    run.check('Every template shift was imported', new_n == old_n + 1, f'{new_n} shifts; template has {old_n}')


@scenario('Program settings page (/manage/[one]/[two]/settings)', needs=['program_creation'])
def program_settings(run):
    new = new_program(run)
    run.login_as('admin')
    run.goto(f'/manage/{new.url}/settings')
    run.shot('The program settings page')
    form = run.reveal(run.page.locator('form[action$="/settings/program"]'))
    form.locator('[name=program_size_max]').fill('123')
    submit(run, form.locator('[type=submit]'))
    shot_section(run, 'After changing the program size limit to 123 and saving',
                 run.page.locator('form[action$="/settings/program"] [name=program_size_max]'))
    new.refresh_from_db()
    run.check('The size limit was saved', new.program_size_max == 123, new.program_size_max)
    run.goto(f'/manage/{new.url}/settings')
    shot_section(run, 'The registration receipts section',
                 run.page.locator('form[action$="/settings/receipts"] textarea').first)
    texts = run.page.locator('form[action$="/settings/receipts"] textarea').evaluate_all('ts => ts.map(t => t.value)')
    raw = [t[:40] for t in texts if t.startswith(("b'", 'b"'))]
    run.check('Registration receipt boxes show the text, not a Python bytes value like b\'...\'', not raw,
              '; '.join(raw))


@scenario('Program tag settings (/manage/[one]/[two]/tags)', needs=['program_creation'])
def program_tags(run):
    from esp.tagdict.models import Tag
    new = new_program(run)
    run.login_as('admin')
    run.goto(f'/manage/{new.url}/tags')
    run.shot('The program tag settings page')
    run.reveal(run.page.locator('[name=bigboard_graph_drop_beg]')).fill('6')
    submit(run, section_submit(run.page.locator('[name=bigboard_graph_drop_beg]')))
    run.shot('After setting bigboard_graph_drop_beg to 6 and saving')
    run.check('The program tag was saved', Tag.getProgramTag('bigboard_graph_drop_beg', new) == '6',
              Tag.getProgramTag('bigboard_graph_drop_beg', new))


@scenario('Module management page (/manage/[one]/[two]/modules)', needs=['program_creation'])
def modules_page(run):
    new = new_program(run)
    run.login_as('admin')
    run.goto(f'/manage/{new.url}/modules')
    run.page.wait_for_load_state('networkidle')
    run.shot('The module management page (student modules)')
    run.page.get_by_text('Teacher Modules').first.click()
    run.shot('The teacher modules tab')
    # The timeline shows each student and teacher module by its step title, including hidden tabs
    text = run.page.text_content('body')
    titles = [m.get_link_title() for m in new.getModules() if m.module.module_type in ('learn', 'teach')]
    missing = [t for t in titles if t not in text]
    run.check('Every student and teacher module is on the timeline', not missing,
              f'{len(titles) - len(missing)} of {len(titles)}; missing {missing[:8]}')


@scenario('Global tag settings (/manage/tags)')
def global_tags(run):
    from esp.tagdict.models import Tag
    run.login_as('admin')

    def save(value):
        box = run.reveal(run.page.locator('[name=contact_form_enabled]'))
        box.set_checked(value)
        submit(run, section_submit(box))

    with tags_set({'contact_form_enabled': 'True'}):  # Puts the site's own setting back, even after an error
        run.goto('/manage/tags/')
        run.shot('The global tag settings page')
        save(False)
        run.shot('After turning contact_form_enabled off and saving')
        now = Tag.getBooleanTag('contact_form_enabled')
        run.check('contact_form_enabled is now False', now is False, now)
        run.goto('/manage/tags/')
        save(True)
        run.check('Setting it back worked', Tag.getBooleanTag('contact_form_enabled') is True)


@scenario('Categories, flags, and record types management (/manage/catsflagsrecs/)')
def catsflagsrecs(run):
    from esp.program.models import ClassCategories, ClassFlagType
    from esp.users.models import RecordType
    run.login_as('admin')
    run.goto('/manage/catsflagsrecs/')
    run.shot('The categories, flags and record types page')
    cat = run.page.locator('form:has(input[value="Add Class Category"])')
    run.reveal(cat)
    cat.locator('[name=category]').fill('Release Check Category ' + STAMP)
    cat.locator('[name=symbol]').fill('Q')
    submit(run, cat.locator('input[value="Add Class Category"]'))
    flag = run.page.locator('form:has([name=show_in_scheduler])').last
    run.reveal(flag)
    flag.locator('[name=name]').fill('Release check flag ' + STAMP)
    submit(run, flag.locator('[type=submit]').last)
    rec = run.page.locator('form:has(input[value="Add Record Type"])')
    run.reveal(rec)
    rec.locator('[name=name]').fill('release_check_' + STAMP)
    rec.locator('[name=description]').fill('Release check record type ' + STAMP)
    submit(run, rec.locator('input[value="Add Record Type"]'))
    run.shot('After adding a category, a flag type and a record type')
    run.check('The class category was added',
              ClassCategories.objects.filter(category='Release Check Category ' + STAMP).exists())
    run.check('The flag type was added', ClassFlagType.objects.filter(name='Release check flag ' + STAMP).exists())
    run.check('The record type was added', RecordType.objects.filter(name='release_check_' + STAMP).exists())


@scenario('Program deletion', 'Required deleting some "protected" resource request objects',
          needs=['program_creation'])
def program_deletion(run):
    from django.contrib.contenttypes.models import ContentType
    from esp.program.models import Program
    from esp.tagdict.models import Tag
    new = new_program(run)
    run.login_as('admin')
    run.goto(f'/admin/program/program/{new.id}/delete/')
    run.shot('The admin\'s confirmation page for deleting the new program, listing what goes with it')
    if 'protected' in run.page.inner_text('body').lower():
        run.note('The confirmation page lists protected objects that have to be deleted first')
        run.manual('Delete the protected objects listed in the screenshot, then delete the program again.')
        return
    submit(run, run.page.locator('main input[type=submit]').first)
    run.shot('After confirming the deletion')
    run.check('The program is gone', not Program.objects.filter(id=new.id).exists())
    # Tags point at programs without a foreign key, so deleting the program leaves its tags behind
    Tag.objects.filter(content_type=ContentType.objects.get_for_model(Program), object_id=new.id).delete()
    STATE.pop('url', None)
