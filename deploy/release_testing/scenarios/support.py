"""Helpers for scenarios that turn program modules on, set tags, add rows or move timeslots, and put things back."""

import time
from contextlib import contextmanager
from datetime import date, datetime, timedelta

from scenarios.program_management import flush_cache


@contextmanager
def modules_enabled(prog, *handlers):
    """Turn on the program modules with these handler names while the block runs."""
    from esp.program.models import ProgramModule
    added = []
    for handler in handlers:
        module = ProgramModule.objects.get(handler=handler)
        if not prog.program_modules.filter(id=module.id).exists():
            prog.program_modules.add(module)
            added.append(module)
    flush_cache()
    try:
        yield
    finally:
        for module in added:
            prog.program_modules.remove(module)
        flush_cache()


@contextmanager
def tags_set(values, target=None):
    """Set tags (global, or on a program) while the block runs; a value of None unsets one."""
    from django.contrib.contenttypes.models import ContentType
    from esp.tagdict.models import Tag
    rows = Tag.objects.filter(key__in=values)
    if target is None:
        rows = rows.filter(content_type__isnull=True)
    else:
        rows = rows.filter(content_type=ContentType.objects.get_for_model(target), object_id=target.id)
    before = dict(rows.values_list('key', 'value'))
    try:
        for key, value in values.items():
            if value is None:
                Tag.unSetTag(key, target=target)
            else:
                Tag.setTag(key, target=target, value=value)
        flush_cache()
        yield
    finally:
        for key in values:
            if key in before:
                Tag.setTag(key, target=target, value=before[key])
            else:
                Tag.unSetTag(key, target=target)
        flush_cache()


def recount_students():
    """Update the sections' stored counts of enrolled and attending students, which deleting or bulk updating
    registrations skips, and empty the cache."""
    from esp.program.models import ClassSection
    flush_cache()
    for sec in ClassSection.objects.all():
        ClassSection.objects.filter(id=sec.id).update(enrolled_students=sec.count_enrolled_students(),
                                                      attending_students=sec.count_attending_students())
    flush_cache()


@contextmanager
def new_rows_removed(*models):
    """Delete rows of these models that were added while the block ran."""
    from django.db.models import Max
    marks = [(model, model.objects.aggregate(m=Max('id'))['m'] or 0) for model in models]
    try:
        yield
    finally:
        # Newest first, so rows that point at others go before them
        for model, mark in reversed(marks):
            model.objects.filter(id__gt=mark).delete()
        recount_students()


@contextmanager
def program_accounting(prog, cost=20):
    """Give the program accounts and a `cost` admission charge (the seed's is free) while the block runs."""
    from django.db.models import Max
    from esp.accounting.controllers import ProgramAccountingController
    from esp.accounting.models import Account, LineItemType, Transfer
    marks = {model: model.objects.aggregate(m=Max('id'))['m'] or 0 for model in (Transfer, LineItemType, Account)}
    pac = ProgramAccountingController(prog)
    if pac.default_program_account() is None:
        pac.setup_accounts()
    # The newest admission item is the one charged
    pac.setup_lineitemtypes(cost)
    flush_cache()
    try:
        yield
    finally:
        # Payments point at the charges they paid, which blocks deleting them
        Transfer.objects.filter(id__gt=marks[Transfer]).update(paid_in=None)
        for model, mark in marks.items():
            model.objects.filter(id__gt=mark).delete()
        flush_cache()


@contextmanager
def timeslots_today(*events):
    """Move these timeslots to today, keeping their times of day, while the block runs."""
    before = [(e, e.start, e.end) for e in events]
    for event in events:
        shift = date.today() - event.start.date()
        event.start += shift
        event.end += shift
        event.save()
    flush_cache()
    try:
        yield
    finally:
        for event, start, end in before:
            event.start, event.end = start, end
            event.save()
        flush_cache()


def slot_around(now):
    """The start and end of a timeslot that is in progress and ends today, or None in the day's last two minutes."""
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    last = midnight + timedelta(days=1, seconds=-1)
    if last - now < timedelta(minutes=2):
        return None
    return max(now - timedelta(minutes=30), midnight), min(now + timedelta(minutes=30), last)


@contextmanager
def timeslot_now(event):
    """Move this timeslot so it is in progress (and ends today) while the block runs. Just before midnight, wait
    for the next day, so the timeslot can't end while the block runs."""
    before = (event.start, event.end)
    while not (slot := slot_around(datetime.now())):
        time.sleep(5)
    event.start, event.end = slot
    event.save()
    flush_cache()
    try:
        yield
    finally:
        event.start, event.end = before
        event.save()
        flush_cache()


@contextmanager
def temp_user(username, role, first='Release', last='Check'):
    """A new user with this role (e.g. 'Teacher') and contact info, deleted with what it owns afterwards."""
    from esp.users.models import ContactInfo, ESPUser
    user = ESPUser.objects.create(username=username, first_name=first, last_name=last,
                                  email=f'{username}@example.com')
    user.set_password('password')
    user.save()
    user.makeRole(role)
    ContactInfo.objects.create(user=user, first_name=first, last_name=last, e_mail=user.email,
                               phone_day='555-0199', address_country='US', receive_txt_message=False)
    try:
        yield user
    finally:
        from esp.accounting.models import Transfer
        # A fee's paid_in link protects the payment it points to, which would stop the user's delete
        Transfer.objects.filter(user=user).update(paid_in=None)
        ESPUser.objects.filter(id=user.id).delete()
        recount_students()


@contextmanager
def temp_student(username, prog, grade=10, profile=True):
    """A new student in this grade; with `profile`, one whose profile for the program is already filled in."""
    from django.utils import timezone
    from esp.program.models import RegistrationProfile
    from esp.users.models import ContactInfo, ESPUser, StudentInfo
    with temp_user(username, 'Student', first='Student', last='Release') as student:
        info = StudentInfo.objects.create(user=student, graduation_year=ESPUser.YOGFromGrade(
            grade, ESPUser.program_schoolyear(prog)), dob=timezone.now().date().replace(year=timezone.now().year - grade - 6, day=1))
        if profile:
            guardian = ContactInfo.objects.create(user=student, first_name='Guardian', last_name='Release',
                                                  e_mail='guardian@example.com', phone_day='555-0197')
            RegistrationProfile.objects.create(user=student, program=prog, student_info=info,
                                               contact_user=student.contactinfo_set.first(), contact_guardian=guardian,
                                               contact_emergency=guardian, most_recent_profile=True)
        flush_cache()
        yield student
