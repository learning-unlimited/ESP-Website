"""Printables, nametags, line items and extra costs on the seeded Splash Dev program."""

import time

from scenarios import scenario
from scenarios.program_management import PROG, class_by_code, flush_cache, pick_users, program, submit
from scenarios.support import tags_set

LIST_DONE = '#recipient_list_done'


def enrolled_students(prog):
    from esp.users.models import ESPUser
    return ESPUser.objects.filter(studentregistration__section__parent_class__parent_program=prog,
                                  studentregistration__relationship__name='Enrolled',
                                  studentregistration__end_date__gt=time.strftime('%Y-%m-%d')).distinct()


def taught_titles(prog):
    return [c.title for c in prog.classes() if c.status > 0]


@scenario('Printables - check the printables that you normally use, including a PDF catalog',
          'Student schedules')
def student_schedules(run):
    from esp.program.models.printable_job import PrintableJob
    prog = program()
    run.login_as('admin')
    run.goto(f'/manage/{PROG}/printoptions')
    run.shot('The printables page')
    run.goto(f'/manage/{PROG}/studentschedules/pdf/')
    pick_users(run, 'Student', 'enrolled')
    run.shot('Student schedules: choosing enrolled students', full_page=False)
    submit(run, run.page.locator(LIST_DONE))
    run.require('A background job is made for the schedules', '/printable_job_status/' in run.page.url,
                run.page.url.replace(run.base_url, ''))
    job_id = run.page.url.rstrip('/').rsplit('/', 1)[-1]
    for _ in range(90):
        job = PrintableJob.objects.get(id=job_id)
        if job.status in ('COMPLETED', 'FAILED'):
            break
        time.sleep(2)
    run.goto(run.page.url)
    run.shot(f'The job status page once the job is {job.status.lower()}')
    run.require('The schedules job completes', job.status == 'COMPLETED', (job.error_message or job.status)[-500:])
    text = run.show_pdf(f'/manage/{PROG}/printable_job_status/{job_id}/?download=1',
                        'First page of the student schedules PDF')
    students = enrolled_students(prog)
    run.check('The PDF has a schedule for each enrolled student',
              text and all(s.last_name in text for s in students), f'{students.count()} students')


@scenario('Printables - check... > Student schedules > Student schedule formatter form')
def schedule_formatter(run):
    from esp.users.models import ESPUser
    prog = program()
    student = ESPUser.objects.get(username='student1')
    with tags_set(dict.fromkeys(('student_schedule_format', 'student_schedule_pretext', 'student_schedule_posttext')),
                  target=prog):
        format_schedule(run, prog, student)


def format_schedule(run, prog, student):
    from esp.tagdict.models import Tag
    run.login_as('admin')
    run.goto(f'/manage/{PROG}/studentscheduleform')
    run.shot('The student schedule formatter')
    page = run.page
    page.uncheck('[name=schedule_fields][value=barcode]')
    page.uncheck('[name=schedule_fields][value=amount_owed]')
    page.fill('[name=pretext]', 'Release check pretext')
    submit(run, page.locator('[type=submit][name=save]'))
    saved = Tag.getTag('student_schedule_format', target=prog) or ''
    run.check('Saving stores the chosen fields without the barcode or amount owed',
              saved and 'barcode' not in saved and 'amount_owed' not in saved, saved)
    text = run.show_pdf(f'/onsite/{PROG}/studentschedule?user={student.id}',
                        f"{student.username}'s schedule with the barcode and amount owed turned off")
    run.check('The schedule shows the new text and no amount owed',
              text and 'Release check pretext' in text and 'Amount Owed' not in text, (text or '')[:300])
    run.goto(f'/manage/{PROG}/studentscheduleform')
    submit(run, page.locator('[type=submit][name=reset]'))
    run.check('"Reset" goes back to the default format', not Tag.getTag('student_schedule_format', target=prog))


@scenario('Printables - check... > Teacher schedules', 'Printables - check... > Class rosters',
          'Printables - check... > Checklists')
def schedules_rosters_checklists(run):
    from esp.users.models import ESPUser
    prog = program()
    page = run.page
    run.login_as('admin')
    page = run.page
    teachers = ESPUser.objects.filter(classsubject__parent_program=prog, classsubject__status__gt=0).distinct()
    run.goto(f'/manage/{PROG}/teacherschedules')
    pick_users(run, 'Teacher', 'class_approved')
    submit(run, page.locator(LIST_DONE))
    run.shot('Teacher schedules for teachers with an approved class')
    text = page.inner_text('body')
    run.check('Every teacher with an approved class has a schedule', all(t.last_name in text for t in teachers),
              [t.username for t in teachers])
    run.check('The schedules list the approved classes', all(t[:20] in text for t in taught_titles(prog)))

    for path, what in (('classrosters', 'Class rosters'), ('classrosters/attendance', 'Attendance sheets')):
        run.goto(f'/manage/{PROG}/{path}')
        pick_users(run, 'Teacher', 'class_approved')
        submit(run, page.locator(LIST_DONE))
        run.shot(f'{what} by teacher')
        cls = class_by_code(prog, 'X1')
        names = [s.last_name for s in cls.get_sections()[0].students()]
        run.check(f'{what} list the students enrolled in X1', names and all(n in page.inner_text('body') for n in names),
                  names)

    run.goto(f'/manage/{PROG}/classchecklists')
    run.shot('Class checklists (all confirmed students)')
    run.goto(f'/manage/{PROG}/studentchecklist')
    pick_users(run, 'Student', 'enrolled')
    submit(run, page.locator(LIST_DONE))
    run.shot('Student checklist for enrolled students')
    students = enrolled_students(prog)
    run.check('The student checklist lists the enrolled students',
              all(s.last_name in page.inner_text('body') for s in students), students.count())


@scenario('Printables - check... > Class catalog', 'Printables - check... > Room schedules')
def catalog_rooms(run):
    prog = program()
    run.login_as('admin')
    page = run.page
    run.goto(f'/manage/{PROG}/catalog')
    run.shot('Catalog order page')
    href = page.locator('a', has_text='pdf').first.get_attribute('href')
    text = run.show_pdf(href, 'First page of the PDF catalog')
    run.check('The PDF catalog is made', text is not None, href)
    titles = taught_titles(prog)
    run.check('It includes the approved classes', text and sum(t.split(' - ')[0][:15] in ' '.join(text.split())
                                                              for t in titles) >= len(titles) - 1, titles)
    run.goto(f'/manage/{PROG}/roomschedules')
    run.shot('Room schedules')
    rooms = {r for c in prog.classes() if c.status > 0 for s in c.get_sections() for r in s.prettyrooms()}
    run.check('Each room in use has a schedule', all(r in page.inner_text('body') for r in rooms), sorted(rooms))


@scenario('Printables - check... > Completion certificate')
def certificate(run):
    from esp.users.models import ESPUser
    student = ESPUser.objects.get(username='student1')
    run.login_as('admin')
    run.goto(f'/manage/{PROG}/certificate')
    run.page.fill('form.form-inline [name=username]', student.username)
    run.shot(f'The certificate page, searching for {student.username}', full_page=False)
    # The search answers with the PDF as a download, so fetch the same URL directly
    text = run.show_pdf(f'/manage/{PROG}/certificate?username={student.username}',
                        f"{student.username}'s completion certificate")
    run.check('The certificate names the student', text and student.last_name in text, (text or '')[:200])


@scenario('Nametags', 'Nametags > Pronouns')
def nametags(run):
    from esp.tagdict.models import Tag
    from esp.users.models import ESPUser
    student = ESPUser.objects.get(username='student1')
    info = student.getLastProfile().student_info
    old_pronoun, old_tag = info.pronoun, Tag.getTag('student_profile_pronoun_field')
    info.pronoun = 'they/them'
    info.save()

    def generate():
        run.goto(f'/manage/{PROG}/selectidoptions')
        run.page.check('[name=type][value=students]')
        submit(run, run.page.locator('form[action="./generatetags"] [type=submit]').first)
        return run.page.locator('.singleid', has_text=f'{student.first_name} {student.last_name}').first

    try:
        Tag.unSetTag('student_profile_pronoun_field')
        run.login_as('admin')
        run.goto(f'/manage/{PROG}/selectidoptions')
        run.shot('Nametag options')
        tag = generate()
        run.shot('Student nametags')
        run.require(f'There is a nametag for {student.first_name} {student.last_name}', tag.count() > 0)
        run.check('Pronouns are left off while the "student_profile_pronoun_field" setting is off',
                  'they/them' not in tag.inner_text(), tag.inner_text())
        Tag.setTag('student_profile_pronoun_field', value='True')
        tag = generate()
        run.shot(f"{student.first_name}'s nametag with the pronoun setting on (pronouns set to they/them for this check)",
                 locator=tag)
        run.check('With the setting on, the nametag shows their pronouns', '(they/them)' in tag.inner_text(),
                  tag.inner_text())
    finally:
        info.pronoun = old_pronoun
        info.save()
        if old_tag is None:
            Tag.unSetTag('student_profile_pronoun_field')
        else:
            Tag.setTag('student_profile_pronoun_field', value=old_tag)


def enable_modules(prog, *handlers):
    from esp.program.models import ProgramModule
    added = list(ProgramModule.objects.filter(handler__in=handlers).exclude(id__in=prog.program_modules.all()))
    prog.program_modules.add(*added)
    flush_cache()
    return added


def disable_modules(prog, modules):
    prog.program_modules.remove(*modules)
    flush_cache()


@scenario('Line item type frontend')
def line_items(run):
    from esp.accounting.models import LineItemType
    prog = program()
    added = enable_modules(prog, 'LineItemsModule')
    name = f'Release check lunch {time.strftime("%H%M%S")}'
    try:
        run.login_as('admin')
        page = run.page
        run.goto(f'/manage/{PROG}/lineitems')
        run.shot('Line items page (module turned on for this check)')
        page.fill('[name=text]', name)
        page.fill('[name=amount_dec]', '7.50')
        page.fill('[name=max_quantity]', '2')
        add = page.get_by_text('add another', exact=False)
        if add.count():
            add.first.click()
            page.locator('.option-formset [name$=description]').last.fill('Vegetarian')
        else:
            run.note('The "add another" option link did not appear (it loads jquery.formset.js from cdn.jsdelivr.net).')
        submit(run, page.locator('input[value="Update Line Item"]'))
        item = LineItemType.objects.filter(program=prog, text=name).first()
        run.check('Adding a line item saves it with its cost and quantity',
                  item and float(item.amount_dec) == 7.5 and item.max_quantity == 2,
                  item and (item.amount_dec, item.max_quantity))
        run.shot('After adding it')
        run.require('The new line item exists', item is not None)
        run.goto(f'/manage/{PROG}/lineitems?op=edit&id={item.id}')
        page.fill('[name=amount_dec]', '8')
        submit(run, page.locator('input[value="Update Line Item"]'))
        run.check('Editing changes the cost', float(LineItemType.objects.get(id=item.id).amount_dec) == 8)
        run.goto(f'/manage/{PROG}/lineitems?op=delete&id={item.id}')
        run.shot('Delete confirmation')
        submit(run, page.locator('form:has([name=command][value=reallyremove]) [type=submit]'))
        run.check('Deleting removes it', not LineItemType.objects.filter(id=item.id).exists())
    finally:
        LineItemType.objects.filter(program=prog, text=name).delete()
        disable_modules(prog, added)


@scenario('Extra costs module', themed=True)
def extra_costs(run):
    from esp.accounting.models import LineItemType, Transfer
    from esp.users.models import ESPUser
    prog = program()
    student = ESPUser.objects.get(username='student1')
    added = enable_modules(prog, 'StudentExtraCosts')
    item = LineItemType.objects.create(program=prog, text='Release check T-shirt', amount_dec=10, max_quantity=2)
    try:
        run.login_as(student.username)
        run.goto(f'/learn/{PROG}/extracosts')
        run.shot('The extra costs page (module turned on, with a $10 T-shirt, for this check)')
        run.page.fill(f'[name="{item.id}-count"]', '2')
        run.page.locator('[name$="-count"]').first.dispatch_event('change')
        run.shot('Two T-shirts chosen', full_page=False)
        submit(run, run.page.locator('input[value=Save]'))
        run.shot('After "Save"')
        bought = Transfer.objects.filter(user=student, line_item=item)
        run.check('The purchase is recorded: 2 T-shirts, $20', bought.count() == 2 and
                  sum(float(t.amount_dec) for t in bought) == 20, [(t.amount_dec,) for t in bought])
        run.goto(f'/learn/{PROG}/extracosts')
        run.check('The page remembers the choice', run.page.locator(f'[name="{item.id}-count"]').input_value() == '2')
    finally:
        Transfer.objects.filter(line_item=item).delete()
        item.delete()
        disable_modules(prog, added)
