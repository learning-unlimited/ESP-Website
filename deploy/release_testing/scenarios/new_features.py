"""New and recently added program management features: where approving, rejecting, cancelling and deleting a
class lands, and the contact form tag. The class scenarios use a throwaway class taught by teacher1, deleted
when each one ends."""

from contextlib import contextmanager

from scenarios import scenario
from scenarios.program_management import PROG, flush_cache, program
from scenarios.support import new_rows_removed, tags_set
from scenarios.teacher_reg import dialogs, submit

MANAGE = f'/manage/{PROG}'
TITLE = 'Release Check Throwaway Class'


@contextmanager
def throwaway_class():
    """An unreviewed, unscheduled class with one section."""
    from esp.program.models import ClassSection, ClassSubject
    from esp.users.models import ESPUser
    prog = program()
    with new_rows_removed(ClassSubject, ClassSection):
        cls = ClassSubject.objects.create(
            parent_program=prog, title=TITLE, category=prog.class_categories.first(),
            class_info='A class made for the release check.', grade_min=prog.grade_min, grade_max=prog.grade_max,
            class_size_max=30, status=0, allow_lateness=False, message_for_directors='', session_count=1,
            duration=1.0)
        cls.teachers.add(ESPUser.objects.get(username='teacher1'))
        ClassSection.objects.create(parent_class=cls, status=0, registration_status=0, duration=1.0,
                                    max_class_capacity=30, enrolled_students=0, attending_students=0)
        flush_cache()
        yield cls


def status_of(cls):
    from esp.program.models import ClassSubject
    return ClassSubject.objects.get(id=cls.id).status


def on_manageclass(run, cls):
    return run.page.url.split('?')[0].endswith(f'{MANAGE}/manageclass/{cls.id}')


@scenario('Program management > Approving, cancelling, or rejecting a class (from that class\' management page) '
          'redirects to /manageclass')
def class_review_redirects(run):
    from esp.program.class_status import ClassStatus
    with throwaway_class() as cls:
        run.login_as('admin')
        page = run.page
        run.goto(f'{MANAGE}/manageclass/{cls.id}')
        run.shot('The throwaway class\'s management page, unreviewed')
        with page.expect_navigation():
            page.get_by_role('link', name='Approve Now').click()
        run.check('"Approve Now" accepts the class', status_of(cls) == ClassStatus.ACCEPTED, status_of(cls))
        run.check('and lands back on its management page', on_manageclass(run, cls), page.url)
        run.shot('After "Approve Now"')

        form = page.locator('form[name=classmanage][action$="action=modify_cls"]')
        form.locator('#id_status').select_option(label='Rejected')
        submit(run, form.locator('[type=submit][value=Save]'))
        run.check('Choosing "Rejected" and saving rejects the class', status_of(cls) == ClassStatus.REJECTED,
                  status_of(cls))
        run.check('and lands back on its management page', on_manageclass(run, cls), page.url)
        run.shot('After rejecting with the status menu')

        # The cancel form only shows for an accepted class with a scheduled section
        cls.accept()
        cls.get_sections()[0].meeting_times.add(program().getTimeSlots()[3])
        flush_cache()
        run.goto(f'{MANAGE}/manageclass/{cls.id}')
        form = page.locator('form[name=class_cancel]')
        form.locator('[name=explanation]').fill('Cancelled for the release check.')
        form.locator('[name=acknowledgement]').check()
        run.shot('The cancel form, filled in', locator=form)
        submit(run, form.locator('[type=submit][value="Cancel Class"]'))
        run.check('"Cancel Class" cancels the class', status_of(cls) == ClassStatus.CANCELLED, status_of(cls))
        run.check('and lands back on its management page', on_manageclass(run, cls), page.url)
        run.shot('After cancelling')


@scenario('Program management > Deleting a class from the dashboard redirects to dashboard')
def dashboard_delete(run):
    from esp.program.models import ClassSubject
    with throwaway_class() as cls:
        run.login_as('admin')
        page = run.page
        seen = dialogs(run)
        run.goto(f'{MANAGE}/dashboard')
        row = page.locator(f'tr[id="{cls.id}"]')
        row.wait_for()
        run.reveal(row).scroll_into_view_if_needed()
        run.shot('The dashboard\'s class list, with the throwaway class', full_page=False)
        submit(run, row.locator('[type=submit][value=Delete]'))
        run.check('Deleting asks to confirm first', bool(seen), seen)
        run.check('The class is deleted', not ClassSubject.objects.filter(id=cls.id).exists())
        run.check('and the page lands back on the dashboard', page.url.rstrip('/').endswith(f'{MANAGE}/dashboard'),
                  page.url)
        first_row = page.locator('tr[id]').first
        first_row.wait_for()
        run.check('which no longer lists it', page.locator(f'tr[id="{cls.id}"]').count() == 0)
        run.reveal(first_row).scroll_into_view_if_needed()
        run.shot('After deleting: back on the dashboard\'s class list', full_page=False)


@contextmanager
def default_contact_text():
    """Move the seed's edited contact page aside, so /contact.html shows its default text."""
    from esp.qsd.models import QuasiStaticData
    moved = list(QuasiStaticData.objects.filter(url='contact').values_list('id', flat=True))
    QuasiStaticData.objects.filter(id__in=moved).update(url='contact-release-check-aside')
    flush_cache()
    try:
        yield
    finally:
        QuasiStaticData.objects.filter(id__in=moved).update(url='contact')
        flush_cache()


def send_contact_message(run, anonymous):
    """Send a message with the contact form, passing the captcha with the test keys used when none are set.
    Returns whether the captcha could be passed."""
    from django.conf import settings
    from playwright.sync_api import TimeoutError as NoCaptcha
    who = 'an anonymous visitor' if anonymous else 'a visitor who gives their email address'
    run.new_context()
    page = run.page
    run.goto('/contact/contact/')
    try:
        page.frame_locator('iframe[title="reCAPTCHA"]').locator('#recaptcha-anchor').click()
        page.wait_for_function("document.querySelector('[name=g-recaptcha-response]').value")
    except NoCaptcha:
        return False
    subject = f'Release check message from {who}'
    if anonymous:
        page.check('#id_anonymous')
        page.uncheck('#id_cc_myself')
    else:
        page.fill('#id_sender', 'visitor@example.com')
        page.fill('#id_name', 'Release Visitor')
    page.select_option('#id_topic', 'esp-web')
    page.fill('#id_subject', subject)
    page.fill('#id_message', 'Release check: is this thing on?')
    run.shot(f'The contact form, filled in by {who}')
    submit(run, page.locator('.contact-send'))
    run.shot(f'After {who} sends the message')
    run.check(f'A message from {who} is accepted', page.url.endswith('?success'),
              page.locator('#content, #divmaintext').first.inner_text()[:400])
    sent = [m for m in run.emails() if subject in ' '.join((m['Subject'] or '').split())]
    to = settings.CONTACTFORM_EMAIL_ADDRESSES['esp-web']
    run.check('and emailed to the address for its topic' + ('' if anonymous else ', with a copy to the visitor'),
              len(sent) == 1 and to in sent[0]['To'] and 'is this thing on?' in sent[0].as_string()
              and ('visitor@example.com' not in sent[0].as_string() if anonymous
                   else 'visitor@example.com' in sent[0]['To']),
              [(m['From'], m['To'], m['Subject']) for m in sent])
    return True


@scenario('Program management > Enable/disable contact form ("contact_form_enabled" tag)')
def contact_form(run):
    from django.conf import settings
    run.note('The seed has an edited contact page, which replaces the default text that links to the form or '
             'gives the email address, so it is moved aside here.')
    with default_contact_text(), tags_set({'contact_form_enabled': 'True'}):
        run.goto('/contact/contact/')
        page = run.page
        run.check('With the tag on, /contact/contact/ shows the form',
                  page.locator('form [name=message]').count() == 1, page.url)
        run.shot('The contact form, with the tag on')
        run.goto('/contact.html')
        run.check('and the contact page links to it', page.locator('a[href^="/contact/contact"]').count() > 0)
        run.shot('The contact page, with the tag on')
        if getattr(settings, 'RECAPTCHA_PUBLIC_KEY', None):
            run.manual('Send a message with the contact form: this site has real reCAPTCHA keys, which stop scripts.')
        elif not (send_contact_message(run, anonymous=True) and send_contact_message(run, anonymous=False)):
            run.manual('Send a message with the contact form: the captcha did not load (it needs the internet).')
    with default_contact_text(), tags_set({'contact_form_enabled': 'False'}):
        run.goto('/contact/contact/')
        page = run.page
        run.check('With the tag off, /contact/contact/ goes to the contact page',
                  page.url.endswith('/contact.html'), page.url)
        run.check('which gives an email address instead of the form link',
                  page.locator('a[href^="mailto:"]').count() > 0
                  and page.locator('a[href^="/contact/contact"]').count() == 0)
        run.shot('The contact page, with the tag off')
