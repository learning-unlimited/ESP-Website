"""Quasi static data: editing a static page inline and in the Static Page Editor. Each scenario makes its own
page, views it logged out first so it is cached, and deletes the page and its saved versions when it ends."""

from contextlib import contextmanager

from scenarios import scenario
from scenarios.program_management import flush_cache
from scenarios.support import new_rows_removed
from scenarios.teacher_reg import submit

URL = 'releasecheck'
ORIGINAL = 'Original release check text.'


@contextmanager
def release_page():
    from reversion.models import Revision, Version
    from esp.qsd.models import QuasiStaticData
    from esp.users.models import ESPUser
    with new_rows_removed(Revision, Version, QuasiStaticData):
        QuasiStaticData.objects.create(url=URL, name=URL, title='Release check page', content=f'<p>{ORIGINAL}</p>',
                                       author=ESPUser.objects.get(username='admin'))
        flush_cache()
        yield


def logged_out_text(run):
    """The page's text as a visitor who isn't logged in sees it."""
    run.new_context()
    run.goto(f'/{URL}.html')
    return run.page.inner_text('body')


def type_into_editor(page, editor, text):
    """Replace the content of a Jodit editor by typing, as a person would."""
    area = editor.locator('.jodit_wysiwyg')
    area.click()
    page.keyboard.press('Control+A')
    page.keyboard.type(text)


def latest_content():
    from esp.qsd.models import QuasiStaticData
    return QuasiStaticData.objects.get_by_url(URL).content


@scenario('Quasi Static Data (QSD) > Editing inline, saving changes should immediately update the page and flush the '
          'cache for that page',
          'Quasi Static Data (QSD) > Editing inline, saving changes should immediately update the page and flush the '
          'cache for that page > Edit the page inline, then refresh the page - is the new content displayed on reload?')
def inline(run):
    new_text = 'Edited inline for the release check.'
    with release_page():
        run.check('Logged out, the page shows its original text', ORIGINAL in logged_out_text(run))
        run.login_as('admin')
        page = run.page
        run.goto(f'/{URL}.html')
        run.shot('The page as an admin, with its "editable text" bar')
        # A theme can have other editable text above the page's own
        page.locator(f'.qsd_header[data-qsd-url="{URL}"]').click()
        editor = page.locator(f'.qsd_bits[data-qsd-url="{URL}"]:has(.jodit_container)')
        editor.locator('.jodit_container').wait_for()
        type_into_editor(page, editor, new_text)
        run.shot('Editing the text inline', full_page=False)
        with page.expect_navigation():
            editor.get_by_role('button', name='Save changes').click()
        run.check('Saving stores the new text', new_text in latest_content(), latest_content())
        run.check('and the page reloads showing it', new_text in page.inner_text('body'))
        run.shot('After saving: the page reloads')
        page.reload()
        run.check('Refreshing still shows it', new_text in page.inner_text('body'))
        run.check('Logged out, the page shows the new text too (its cache was flushed)', new_text in logged_out_text(run))
        run.shot('The page logged out, after the edit')


@scenario('Quasi Static Data (QSD) > Editing the page from the Static Page Editor (if the page is *.html, go to '
          '*.edit.html) should immediately update the page and flush the cache for that page. After saving and '
          'clicking "Back to Page View" at the top, is the new content displayed?')
def static_editor(run):
    new_text = 'Edited in the Static Page Editor for the release check.'
    with release_page():
        run.check('Logged out, the page shows its original text', ORIGINAL in logged_out_text(run))
        run.login_as('admin')
        page = run.page
        run.goto(f'/{URL}.edit.html')
        form = page.locator('form:has(#qsd_content)')
        form.locator('.jodit_container').wait_for()
        run.shot('The Static Page Editor')
        type_into_editor(page, form, new_text)
        submit(run, form.locator('[type=submit]'))
        run.check('Saving stores the new text', new_text in latest_content(), latest_content())
        run.shot('After saving')
        with page.expect_navigation():
            page.get_by_role('link', name='Back to Page View').first.click()
        run.check('"Back to Page View" shows the new text', new_text in page.inner_text('body'))
        run.shot('After "Back to Page View"')
        run.check('Logged out, the page shows the new text too (its cache was flushed)', new_text in logged_out_text(run))
