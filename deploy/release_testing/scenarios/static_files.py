"""Static file management through the admin file browser. The scenario uploads a small image it makes, then
deletes it through the file browser; the file is removed anyway when the scenario ends."""

import io
import os
import time

from scenarios import scenario
from scenarios.accounts import toggle_toolbar
from scenarios.teacher_reg import submit

FOLDER = 'images'


def png():
    from PIL import Image
    data = io.BytesIO()
    Image.new('RGB', (40, 40), (200, 30, 90)).save(data, 'PNG')
    return data.getvalue()


@scenario('Static file management > Go to /admin/filebrowser/browse/. (There should be a link for this in your admin '
          'toolbar.)',
          'Static file management > Ensure that you can upload a file (e.g. to /images) and that it then appears at '
          'the URL you uploaded to.',
          'Static file management > Check that you can delete the file and it is no longer served.')
def upload_and_delete(run):
    from django.conf import settings
    name = f'release_check_{time.strftime("%H%M%S")}.png'
    path = os.path.join(settings.MEDIA_ROOT, FOLDER, name)
    served = f'{settings.MEDIA_URL}{FOLDER}/{name}'
    try:
        run.login_as('admin')
        page = run.page
        run.goto('/')
        # Since #4525 the toolbar link opens the Site Media Manager, which links to the file browser
        toggle_toolbar(run, True)
        with page.expect_navigation():
            page.locator('#adminbar').get_by_role('link', name='Manage media files').click()
        run.check('The admin toolbar\'s "Manage media files" opens the Site Media Manager',
                  '/manage/site_media' in page.url, f'it opens {page.url}')
        toggle_toolbar(run, False)
        run.shot('Where "Manage media files" in the admin toolbar leads')
        link = page.locator('#content a[href*="/admin/filebrowser/browse"]')
        run.check('The Site Media Manager links to the file browser', link.count() > 0)
        run.goto('/admin/filebrowser/browse/')
        run.shot('The file browser')
        run.goto(f'/admin/filebrowser/upload/?dir={FOLDER}')
        page.locator('input[type=file]').set_input_files({'name': name, 'mimeType': 'image/png', 'buffer': png()})
        page.locator('.qq-upload-success, .qq-upload-fail').first.wait_for()
        run.shot(f'Uploading {name} to /{FOLDER}', full_page=False)
        run.check('The upload succeeds', os.path.exists(path))
        response = run.context.request.get(run.url(served))
        run.check(f'and the file is served at {served}', response.ok and response.body() == png(), response.status)
        run.goto(served)
        run.shot('The uploaded file at its URL', full_page=False)

        run.goto(f'/admin/filebrowser/browse/?dir={FOLDER}')
        run.check('The file browser lists it', page.locator(f'text={name}').count() > 0)
        run.shot('The folder, listing the new file')
        run.goto(f'/admin/filebrowser/detail/?dir={FOLDER}&filename={name}')
        run.shot('The file\'s detail page')
        with page.expect_navigation():
            page.locator('a.deletelink, a[href*="delete"]').first.click()
        run.shot('Confirming the deletion', full_page=False)
        submit(run, page.locator('#content form [type=submit]').first)
        run.check('Deleting removes the file', not os.path.exists(path))
        response = run.context.request.get(run.url(served))
        run.check('and it is no longer served', response.status == 404, response.status)
        run.shot('After deleting')
    finally:
        if os.path.exists(path):
            os.remove(path)
