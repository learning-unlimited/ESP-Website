"""Accounts: account creation, logging in and out, password recovery."""

import re
import time

from scenarios import scenario

PASSWORD = 'password'
# A page other than the home page, for logging in "from anywhere"
OTHER_PAGE = '/learn/SplashDev/2026/catalog'


# Themes lay out the login box differently but share these classes and ids
LOGIN_BOX = '.not_logged_in'


def welcome_name(run):
    """The name in the welcome box, or '' when logged out."""
    if not run.page.locator('.logged_in:visible').count():
        return ''
    # A page script fills the name in after the page loads
    try:
        run.page.wait_for_function("(document.getElementById('user_first_name') || {}).textContent", timeout=5000)
    except Exception:
        pass
    return run.page.locator('#user_first_name').inner_text().strip()


def admin_links(run):
    """How many visible links go to administration pages (/manage, /admin), counting the
    "Admin Toolbar" button or menu that holds them until it is opened."""
    return run.page.locator('a[href^="/manage"]:visible, a[href^="/admin"]:visible, '
                            'a:text-is("Admin Toolbar"):visible, button:text-is("Admin Toolbar"):visible').count()


def toggle_toolbar(run, show):
    """Open or close the admin toolbar: a tab at the side of the page (a bar at the top on phones), or on
    droplets a menu in the navigation bar, which closes on each new page."""
    button = run.page.locator('#adminbar > button.title, a:text-is("Admin Toolbar")')
    if (button.get_attribute('aria-expanded') == 'true') != show:
        button.click()
        run.page.wait_for_timeout(300)  # It slides for 0.2 s


def navbar_login(run, username, password):
    run.page.fill(f'{LOGIN_BOX} input[name=username]:visible', username)
    run.page.fill(f'{LOGIN_BOX} input[name=password]:visible', password)
    with run.page.expect_navigation():
        run.page.click(f'{LOGIN_BOX} [type=submit]:visible')
    # A successful login shows /myesp/login briefly, then a script redirects onward
    try:
        run.page.wait_for_url(lambda u: '/myesp/login' not in u, timeout=5000)
    except Exception:
        pass
    run.page.wait_for_load_state('load')


@scenario('User account creation', themed=True)
def account_creation(run):
    from django.contrib.auth.models import Group
    from esp.users.models import ESPUser
    username = 'newstud' + time.strftime('%H%M%S')
    address = f'{username}@example.com'

    run.goto('/myesp/register/')
    run.shot('Account creation, step 1: email and account type')
    run.page.fill('input[name=email]', address)
    run.page.fill('input[name=confirm_email]', 'typo-' + address)
    run.page.select_option('select[name=initial_role]', 'Student')
    run.page.click('input[name=submit_btn]')
    run.shot('Mismatched email addresses are refused with an error')
    run.check('Mismatched emails keep you on step 1', '/myesp/register/information' not in run.page.url,
              run.page.url)

    run.page.fill('input[name=email]', address)
    run.page.fill('input[name=confirm_email]', address)
    run.page.select_option('select[name=initial_role]', 'Student')
    run.page.click('input[name=submit_btn]')
    run.page.wait_for_load_state('load')
    run.shot('Step 2: username, name and password')
    run.page.fill('input[name=username]', username)
    run.page.fill('input[name=first_name]', 'Nova')
    run.page.fill('input[name=last_name]', 'Tester')
    run.page.fill('input[name=password]', 'Release-check-42')
    run.page.fill('input[name=confirm_password]', 'Release-check-42')
    run.page.locator('form:has(input[name=username]) [type=submit]').click()
    run.page.wait_for_load_state('load')
    run.shot('After creating the account: logged in and sent to the profile form')

    user = ESPUser.objects.filter(username=username).first()
    run.require('The account exists', user is not None, username)
    run.check('It is in the Student group', user.groups.filter(name='Student').exists(),
              ', '.join(user.groups.values_list('name', flat=True)))
    run.check('It is active and has the password typed', user.is_active and user.check_password('Release-check-42'))
    run.check('The welcome box greets the new user', welcome_name(run) == 'Nova', welcome_name(run))
    run.check('No other account was created with that email',
              ESPUser.objects.filter(email=address).count() == 1)
    run.note(f'Created {username} ({address}); Student group exists: {Group.objects.filter(name="Student").exists()}')


def toolbar_views(run):
    """Open the admin toolbar on a wide window, then on one the size of a phone."""
    page = run.page
    media_link = page.locator('#adminbar_content a:text-is("Manage media files")')
    if page.locator('a:text-is("Admin Toolbar"):visible').count():
        # droplets has a menu in its navigation bar instead
        toggle_toolbar(run, True)
        run.check('Opening the admin toolbar menu shows its links', media_link.is_visible())
        run.shot('The admin toolbar menu, opened', full_page=False)
        return
    run.check('The admin toolbar starts closed', not media_link.is_visible())
    toggle_toolbar(run, True)
    run.check('Opening it shows its links', media_link.is_visible())
    run.shot('The admin toolbar, opened from the tab at the side', full_page=False)
    run.goto(OTHER_PAGE)
    run.check('It stays open on the next page', media_link.is_visible())
    size = page.viewport_size
    page.set_viewport_size({'width': 390, 'height': 844})
    run.goto(OTHER_PAGE)
    run.check('On a phone it starts closed, even if it was left open on a wide window', not media_link.is_visible())
    run.shot('On a phone the admin toolbar is a bar at the top of the page', full_page=False)
    toggle_toolbar(run, True)
    run.check('Opening it on a phone shows its links', media_link.is_visible())
    run.shot('The admin toolbar opened on a phone', full_page=False)
    page.set_viewport_size(size)


@scenario('Login: from anywhere on the site...', themed=True)
def login_logout(run):
    from esp.users.models import ESPUser
    student = ESPUser.objects.get(username='student1')
    admin = ESPUser.objects.get(username='admin')

    run.goto('/')
    run.shot('Logged out: the username and password prompt is in the header')
    navbar_login(run, 'student1', PASSWORD)
    run.shot(f'Logged in from the home page as a student: the welcome box should say "Hello, {student.first_name}!" '
             'and there are no administrator links')
    run.check('Welcome box shows the student\'s first name', welcome_name(run) == student.first_name,
              welcome_name(run))
    run.check('No administrator links are visible to a student', admin_links(run) == 0, f'{admin_links(run)} visible')

    with run.page.expect_navigation():
        run.page.click('.logged_in a[href*=signout]')
    run.goto('/')
    run.shot('After logging out: the welcome box is gone and the login prompt is back')
    run.check('Login prompt is back after logout', run.page.locator(f'{LOGIN_BOX} input[name=username]:visible').count() > 0)

    run.goto(OTHER_PAGE)
    navbar_login(run, 'admin', PASSWORD)
    run.shot(f'Logged in as an administrator from {OTHER_PAGE}: the welcome box says "Hello, {admin.first_name}!" '
             'and administrator links are shown')
    run.check('Welcome box shows the admin\'s first name', welcome_name(run) == admin.first_name, welcome_name(run))
    run.check('Administrator links are visible to an admin', admin_links(run) > 0, f'{admin_links(run)} visible')
    run.note(f'After logging in from {OTHER_PAGE} the browser was on {run.page.url.replace(run.base_url, "")}')
    toolbar_views(run)
    run.manual('Logging in on other browsers and operating systems (this run uses Chromium on Linux only).')


@scenario('Check that invalid username/password errors work from login page and random pages', themed=True)
def login_errors(run):
    run.goto('/accounts/login/')
    run.page.fill('form.form-horizontal input[name=username]', 'student1')
    run.page.fill('form.form-horizontal input[name=password]', 'not-the-password')
    run.page.click('form.form-horizontal [type=submit]')
    run.page.wait_for_load_state('load')
    run.shot('Wrong password on the login page: an error is shown and you stay logged out')
    run.check('Still logged out after a wrong password', not welcome_name(run))

    run.goto(OTHER_PAGE)
    navbar_login(run, 'no-such-user-xyz', 'whatever')
    run.shot(f'Unknown username from the header box on {OTHER_PAGE}: an error is shown')
    run.check('Still logged out after an unknown username', not welcome_name(run))
    text = run.page.inner_text('body').lower()
    run.check('The page says the login failed', any(w in text for w in ('not valid', 'invalid', 'incorrect')),
              'looked for "not valid", "invalid" or "incorrect"')


@scenario('Password recovery', themed=True)
def password_recovery(run):
    from esp.users.models import ESPUser
    user = ESPUser.objects.get(username='student2')
    new_password = 'Recovered-pass-77'

    run.goto('/myesp/passwdrecover/')
    run.shot('Password recovery form')
    run.page.fill('form:has(input[name=submit_btn]) input[name=username]', 'student2')
    run.page.click('input[name=submit_btn]')
    run.page.wait_for_load_state('load')
    run.shot('After asking for a recovery email')

    mail = [m for m in run.emails() if user.email in str(m.get('To', ''))]
    run.require('A recovery email was sent to the user', mail, f'{len(run.emails())} emails saved in this scenario')
    from screens import email_text
    body = email_text(mail[-1])
    run.show_email(mail[-1], 'The recovery email')
    links = re.findall(r'https?://\S+', body)
    links = [l for l in links if 'reset' in l.lower() or 'recover' in l.lower()]
    run.require('The email has a reset link', links, body[:300])
    path = re.sub(r'^https?://[^/]+', '', links[0]).rstrip('.>)')

    run.goto(path)
    run.shot('The reset link opens a form for a new password')
    boxes = run.page.locator('input[type=password]')
    for i in range(boxes.count()):
        boxes.nth(i).fill(new_password)
    run.page.locator('form:has(input[type=password]) [type=submit]').last.click()
    run.page.wait_for_load_state('load')
    run.shot('After setting the new password')
    user.refresh_from_db()
    run.check('The new password works', user.check_password(new_password))

    run.new_context()
    run.goto('/')
    navbar_login(run, 'student2', new_password)
    run.check('Logging in with the new password works', welcome_name(run) == user.first_name, welcome_name(run))
    user.set_password(PASSWORD)
    user.save()
