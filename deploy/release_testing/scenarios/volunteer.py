"""Volunteer registration for the seeded Splash Dev program: signing up, managing shifts and the CSV.
The volunteers, accounts and shifts the scenarios add are removed when each one ends."""

import csv
import io

from scenarios import scenario
from scenarios.program_management import PROG, program
from scenarios.support import new_rows_removed
from scenarios.teacher_reg import submit
from scenarios.user_lists import csv_table

NAME, EMAIL = 'Volunteer Release', 'volunteer.release@example.com'


def volunteer_rows():
    from esp.cal.models import Event
    from esp.program.models import VolunteerOffer, VolunteerRequest
    from esp.users.models import ESPUser
    return new_rows_removed(ESPUser, Event, VolunteerRequest, VolunteerOffer)


def make_shifts(prog, n):
    """n hour-long volunteer shifts on the program's first day. The seeded shifts use class timeslots, which
    the signup grid leaves out, so the scenarios use their own."""
    from datetime import timedelta
    from esp.cal.models import Event, EventType
    from esp.program.models import VolunteerRequest
    start = prog.getTimeSlots()[0].start.replace(hour=7, minute=0)
    shifts = []
    for i in range(n):
        slot = Event.objects.create(program=prog, event_type=EventType.get_from_desc('Volunteer'),
                                    start=start + timedelta(hours=i), end=start + timedelta(hours=i + 1),
                                    short_description=f'Release check shift {i + 1}',
                                    description=f'Release check shift {i + 1}')
        shifts.append(VolunteerRequest.objects.create(program=prog, timeslot=slot, num_volunteers=2))
    return shifts


def sign_up(run, shifts):
    """Fill in the public signup form for these shifts as a visitor who isn't logged in."""
    run.new_context()
    page = run.page
    run.goto(f'/volunteer/{PROG}/signup')
    run.shot('The volunteer signup form')
    page.locator('[name=name]').fill(NAME)
    page.locator('[name=email]').fill(EMAIL)
    page.locator('[name=phone]').fill('(201) 555-0123')
    for shift in shifts:
        page.locator(f'#grid td[name="{shift.id}"]').click()
    run.check('Clicking the grid ticks those shifts', all(
        page.locator(f'#checkboxes input[value="{shift.id}"]').is_checked() for shift in shifts))
    run.shot('Shifts chosen on the grid', full_page=False)
    page.locator('[name=confirm]').check()
    submit(run, page.locator('#volunteer_form_submit'))


@scenario('Volunteer registration > Signup form')
def signup(run):
    from esp.program.models import VolunteerOffer
    prog = program()
    with volunteer_rows():
        first, second = make_shifts(prog, 2)
        sign_up(run, [first, second])
        run.shot('After signing up')
        offers = VolunteerOffer.objects.filter(email=EMAIL, request__program=prog)
        run.check('Signing up saves an offer for each shift chosen',
                  sorted(offers.values_list('request_id', flat=True)) == sorted([first.id, second.id]),
                  list(offers.values_list('request_id', flat=True)))
        volunteer = offers.first().user if offers.exists() else None
        run.check('and makes the visitor a volunteer account', volunteer and volunteer.isVolunteer())
        mail = [m for m in run.emails() if EMAIL in str(m.get('To', ''))]
        run.check('which is emailed a link to set its password', mail, [m.get('Subject') for m in run.emails()])

        sign_up(run, [second])
        run.check('Signing up again with the same details replaces the earlier shifts',
                  list(offers.values_list('request_id', flat=True)) == [second.id],
                  list(offers.values_list('request_id', flat=True)))


@scenario('Volunteer registration > Management form', 'Volunteer registration > Volunteer list CSV')
def management(run):
    from esp.program.models import VolunteerRequest
    prog = program()
    with volunteer_rows():
        first, = make_shifts(prog, 1)
        day = first.timeslot.start.strftime('%m/%d/%Y')
        sign_up(run, [first])
        run.login_as('admin')
        page = run.page
        run.goto(f'/manage/{PROG}/volunteering')
        run.check('The management page lists the new volunteer', NAME in page.inner_text('body'))
        run.shot('The volunteer management page')

        form = page.locator('form:has([name=num_volunteers])')
        form.locator('[name=start_time]').fill(f'{day} 07:30')
        form.locator('[name=end_time]').fill(f'{day} 08:30')
        form.locator('[name=num_volunteers]').fill('3')
        form.locator('[name=description]').fill('Release check: setup crew')
        submit(run, form.locator('[type=submit]'))
        shift = VolunteerRequest.objects.filter(program=prog, timeslot__description='Release check: setup crew').first()
        run.check('Adding a shift saves it', shift and shift.num_volunteers == 3)

        run.goto(f'/manage/{PROG}/volunteering?op=edit&id={shift.id}')
        form = page.locator('form:has([name=num_volunteers])')
        run.check('Editing loads the shift into the form', form.locator('[name=num_volunteers]').input_value() == '3')
        form.locator('[name=num_volunteers]').fill('5')
        run.shot('Editing the new shift', full_page=False)
        submit(run, form.locator('[type=submit]'))
        shift.refresh_from_db()
        run.check('Saving the edit changes the shift, not a copy', shift.num_volunteers == 5
                  and VolunteerRequest.objects.filter(timeslot__description='Release check: setup crew').count() == 1)
        submit(run, page.locator(f'form:has([name=op][value=delete]):has([name=id][value="{shift.id}"]) [type=submit]'))
        run.check('Deleting removes the shift', not VolunteerRequest.objects.filter(id=shift.id).exists())
        run.shot('After deleting the new shift')

        response = run.context.request.get(run.url(f'/manage/{PROG}/volunteering/csv'))
        rows = list(csv.reader(io.StringIO(response.text())))
        run.check('The CSV has a row for the volunteer\'s shift', any(NAME in r and EMAIL in r for r in rows[1:]),
                  rows[:3])
        page.set_content(csv_table(rows, 'volunteers.csv, as downloaded'))
        run.shot('The downloaded CSV, shown as a table')
