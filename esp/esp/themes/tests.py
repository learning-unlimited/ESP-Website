"""
Tests for the theme editor.
"""

import os
import random
import re
import shutil
import tempfile
import unittest.mock as mock

from django.conf import settings
from django.core.management import call_command
from django.core.exceptions import SuspiciousFileOperation
from django.template.loader import render_to_string
from django.urls import reverse

from esp.users.models import ESPUser
from esp.tests.util import CacheFlushTestCase as TestCase
from esp.tagdict.models import Tag
from esp.themes.controllers import ThemeController
from esp.themes import settings as themes_settings
from io import open

def worker_css_file():
    """A compiled-CSS filename unique to this xdist worker, so tests running
    in parallel don't overwrite each other's output."""
    return f'theme_compiled_test_{os.environ.get("PYTEST_XDIST_WORKER", "main")}.css'

class ThemesTest(TestCase):

    def setUp(self):

        #   Create user to function as administrator
        new_admin, created = ESPUser.objects.get_or_create(username='qsd_admin')
        new_admin.set_password('password')
        new_admin.save()
        new_admin.makeRole('Administrator')
        self.admin = new_admin

        #   Redirect compiled CSS output to avoid disturbing installed setup
        self._css_file = themes_settings.COMPILED_CSS_FILE
        themes_settings.COMPILED_CSS_FILE = worker_css_file()

    def tearDown(self):

        #   Restore destination of compiled CSS output
        themes_settings.COMPILED_CSS_FILE = self._css_file

    def testAvailableThemes(self):
        """ Check that the ThemeController says we have the themes we expect to have. """

        tc = ThemeController()
        names_ref = ['barebones', 'bigpicture', 'circles', 'floaty', 'fruitsalad', 'droplets']
        names_tc = tc.get_theme_names()
        self.assertEqual(set(names_ref), set(names_tc))

    def testAuthentication(self):
        """ Check that each themes page is not available to an unprivileged user,
            but is available to an administrator. """

        urls = ['/themes/', '/themes/select/', '/themes/setup/', '/themes/customize/']
        self.client.logout()

        for url in urls:
            response = self.client.get(url)
            self.assertRedirects(response, f'/accounts/login/?next={url}')

        self.client.login(username=self.admin.username, password='password')
        for url in urls:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)

        self.client.logout()

    def test_no_theme_page_has_admin_toolbar(self):
        """With no theme loaded, pages still include the admin toolbar."""
        Tag.unSetTag('current_theme_name')
        self.client.login(username=self.admin.username, password='password')
        content = str(self.client.get('/').content, encoding='UTF-8')
        self.assertIn('id="adminbar"', content)
        self.assertIn('/media/scripts/admin_bar.js', content)

    def test_admin_toolbar_escapes_program_names_for_javascript(self):
        """A trailing backslash or a quote in a program name can't break the toolbar's script."""
        program = mock.Mock(niceName='Splash "2027" \\', getUrlBase='splash/2027')
        program.hasModule.return_value = False
        html = render_to_string('elements/admin_toolbar.html',
                                {'current_programs': [program], 'theme': {}})
        self.assertIn('name: "Splash \\u00222027\\u0022 \\u005C",', html)

    def testSelector(self):
        """ Check that theme selector functionality is working. """

        self.client.login(username=self.admin.username, password='password')

        #   Get a ThemeController for identifying available themes.
        tc = ThemeController()

        #   Get the home page (this is a fresh site) and make sure it has a link to the theme landing.
        response = self.client.get('/')
        self.assertTrue(len(re.findall(r'<a href="/themes.*?Configure site appearance.*?</a>',
                                       str(response.content, encoding='UTF-8'), flags=re.DOTALL)) == 1)

        #   Go to the themes landing page and theme selector, make sure neither errors out.
        response = self.client.get('/themes/')
        self.assertEqual(response.status_code, 200)
        response = self.client.get('/themes/select/')
        self.assertEqual(response.status_code, 200)

        # Move the existing images dir out of the way, so we don't conflict
        # with it (either what the user has there, or between themes).
        # TODO(benkraft): Do the same for styles and scripts, although in
        # practice conflicts there are less likely.
        # TODO(benkraft): This is a super hacky way to do things!  Instead we
        # should be doing all these tests in some sort of tmpdir to avoid
        # touching anything of the user's.
        images_dir = os.path.join(settings.MEDIA_ROOT, 'images', 'theme')
        # Really we should use a tempdir, but on Docker it may be on a
        # different file system, which causes problems, so we do a hackier
        # thing instead.
        images_backup_dir = os.path.join(settings.MEDIA_ROOT, 'images',
                                         'theme_backup_for_tests')
        if os.path.exists(images_dir):
            os.rename(images_dir, images_backup_dir)

        try:
            #   Test each theme that is available.
            for theme_name in tc.get_theme_names():
                #   Delete the theme_compiled.css file so we force a new one to be generated.
                css_filename = os.path.join(settings.MEDIA_ROOT, 'styles', themes_settings.COMPILED_CSS_FILE)
                if os.path.exists(css_filename):
                    os.remove(css_filename)
                # Clobber any stray theme images dir, to avoid conflicts.
                # Note that we've already backed up any one the user had
                # created, above.
                if os.path.exists(images_dir):
                    shutil.rmtree(images_dir)

                # Make sure there won't be any conflicts between this theme and
                # existing files -- since they would cause harder-to-understand
                # errors later on.
                self.assertFalse(tc.check_local_modifications(theme_name))

                #   POST to the theme selector with our choice of theme
                response = self.client.post('/themes/select/', {'action': 'select', 'theme': theme_name})
                self.assertEqual(response.status_code, 200)

                #   Supply more settings if the theme asks for them.
                if '<form id="theme_setup_form"' in str(response.content, encoding='UTF-8'):
                    field_matches = re.findall(r'<(input id="\S+"|textarea).*?name="(\S+)".*?>',
                                               str(response.content, encoding='UTF-8'), flags=re.DOTALL)
                    #   This is the union of all the theme configuration settings that
                    #   have a non-trivial form (e.g. key = value fails validation).
                    settings_dict = {
                        'theme': theme_name,
                        'full_group_name': 'themetest',
                        'titlebar_prefix': 'themetest',
                        'welcome_message': 'themetest',
                        'title_text': 'themetest',
                        'subtitle_text': 'themetest',
                        'contact_info': 'themetest',
                        'just_selected': 'True',
                        'show_email': 'True',
                        'show_group_name': 'True',
                        'front_page_style': 'bubblesfront.html',
                        'facebook_link': 'http://somehost.net',
                        'faq_link': '/faq.html',
                        'nav_structure': '[{"header": "header", "header_link": "/header_link/", "links": [{"link": "link1", "text": "text1"}]}]',
                        'contact_links': '[{"link": "link1", "text": "text1"}]',
                    }
                    for entry in field_matches:
                        if entry[1] not in settings_dict:
                            #   Supply value = key if we do not already know what to say
                            settings_dict[entry[1]] = entry[1]

                    #   If theme setup succeeded, we will be redirected to the landing page.
                    response = self.client.post('/themes/setup/', settings_dict, follow=True)
                    self.assertTrue(('/themes/', 302) in response.redirect_chain)

                #   Check that the CSS stylesheet has been included in the page.
                self.assertTrue('/media/styles/theme_compiled.css' in str(response.content, encoding='UTF-8'))

                #   Check that the CSS stylesheet has been compiled.
                self.assertTrue(os.path.exists(css_filename))
                self.assertTrue(len(open(css_filename).read()) > 1000)  #   Hacky way to check that content is substantial

                #   Check that the template override is marked with the theme name.
                self.assertTrue((f'<!-- Theme: {theme_name} -->') in str(response.content, encoding='UTF-8'))

            self.client.logout()

        finally:
            # Restore the backed up images dir.
            if os.path.exists(images_dir):
                shutil.rmtree(images_dir)
            if os.path.exists(images_backup_dir):
                os.rename(images_backup_dir, images_dir)

    def testSharedBanners(self):
        """ Check that the default template and every theme render the shared banners exactly once. """

        tc = ThemeController()
        self.client.login(username=self.admin.username, password='password')
        self.client.cookies['esp_testing_role'] = 'student'

        for theme_name in ['default'] + tc.get_theme_names():
            with self.subTest(theme=theme_name):
                Tag.setTag('current_theme_name', value=theme_name)
                response = self.client.get('/themes/')
                self.assertEqual(response.status_code, 200)
                content = str(response.content, encoding='UTF-8')
                self.assertEqual(content.count('Testing Mode (student)'), 1)
                self.assertEqual(content.count(f'href="{reverse("myesp_stop_testing")}"'), 1)

        Tag.unSetTag('current_theme_name')
        self.client.logout()

    def test_editor_colour_pickers_start_with_hex_values(self):
        """The colour picker reads any other value (e.g. an SCSS reference) as #000000,
        which the next save then stores as an override."""
        #   A scratch MEDIA_ROOT, so clear_theme() can't delete real theme media
        #   or race other test workers.
        tmp_media = tempfile.mkdtemp()
        os.makedirs(os.path.join(tmp_media, 'styles'))
        self.addCleanup(shutil.rmtree, tmp_media, ignore_errors=True)
        self.addCleanup(setattr, settings, 'MEDIA_ROOT', settings.MEDIA_ROOT)
        settings.MEDIA_ROOT = tmp_media
        self.client.login(username=self.admin.username, password='password')
        tc = ThemeController()
        for theme_name in tc.get_theme_names():
            if not tc.has_scss(theme_name):
                continue
            tc.clear_theme()
            tc.load_theme(theme_name)
            html = self.client.get('/themes/customize/').content.decode()
            for tag in re.findall(r'<input[^>]*\bclass="color"[^>]*>', html):
                name = re.search(r'\bname="([^"]+)"', tag).group(1)
                value = re.search(r'\bvalue="([^"]*)"', tag).group(1)
                self.assertRegex(value, r'^#[0-9a-fA-F]{3}([0-9a-fA-F]{3})?$', f'{theme_name}: {name}')

    def test_editor_hides_sidebar_active_colours_for_circles(self):
        """circles has no active sidebar link for these fields to colour."""
        #   A scratch MEDIA_ROOT, so clear_theme() can't delete real theme media
        #   or race other test workers.
        tmp_media = tempfile.mkdtemp()
        os.makedirs(os.path.join(tmp_media, 'styles'))
        self.addCleanup(shutil.rmtree, tmp_media, ignore_errors=True)
        self.addCleanup(setattr, settings, 'MEDIA_ROOT', settings.MEDIA_ROOT)
        settings.MEDIA_ROOT = tmp_media
        self.client.login(username=self.admin.username, password='password')
        tc = ThemeController()
        tc.clear_theme()
        tc.load_theme('circles')
        html = self.client.get('/themes/customize/').content.decode()
        self.assertIn('name="sidebarLink"', html)
        self.assertNotIn('name="sidebarActive"', html)
        self.assertNotIn('name="sidebarActiveBackground"', html)

    def testEditor(self):
        """ Check that the theme editor backend functionality is working. """

        """
        TODO:
        -   Check that theme specific properties show up on the form
        -   Check load, save, delete modes as well as test
        """

        #   Log in as administrator and load the theme editor
        self.client.login(username=self.admin.username, password='password')
        response = self.client.get('/themes/customize/')
        self.assertEqual(response.status_code, 200)

        #   Check that the "advanced" properties for all themes show up in the form
        #   (using ThemeController directly for theme switching, since testSelector()
        #   covers the Web interface)
        tc = ThemeController()
        theme_names = tc.get_theme_names()
        for theme_name in theme_names:
            theme_data_dir = os.path.join(settings.PROJECT_ROOT, 'esp', 'themes', 'theme_data', theme_name)
            variables_filename = os.path.join(theme_data_dir, 'scss', 'variables.scss')
            var_pattern = r'\$([a-zA-Z0-9_]+):\s+?(\S+);'
            if os.path.exists(variables_filename):
                # Themes with a config form need template settings (see testSelector).
                if tc.get_config_form_class(theme_name) is not None:
                    continue
                tc.clear_theme()
                tc.load_theme(theme_name)
                response = self.client.get('/themes/customize/')
                self.assertEqual(response.status_code, 200)
                variables = re.findall(var_pattern, open(variables_filename).read())
                for (varname, value) in variables:
                    # Derived expressions (e.g. darken()) are not exposed as simple editor inputs.
                    if '(' in value:
                        continue
                    self.assertTrue(len(re.findall(rf'<input[^>]*\bname="{re.escape(varname)}"',
                                    str(response.content, encoding='UTF-8'), flags=re.I)) > 0,
                                    f'Missing editor input for {theme_name} variable {varname}')

        #   Test that we can change a parameter and the right value appears in the stylesheet.
        #   Bootstrap 5 exposes $link-color as the --bs-link-color CSS custom property in :root,
        #   so we check for the custom property rather than a direct `a { color: ... }` rule.
        def verify_linkcolor(color_str, absent_color_str=None):
            css_filename = os.path.join(settings.MEDIA_ROOT, 'styles', themes_settings.COMPILED_CSS_FILE)
            regexp = rf'--bs-link-color:\s*{re.escape(color_str)};'
            with open(css_filename) as f:
                css = f.read()
            self.assertGreaterEqual(len(re.findall(regexp, css, flags=re.I)), 1,
                                    f'Expected --bs-link-color: {color_str} in compiled CSS')
            if absent_color_str is not None:
                #   Recompiling must replace the old declaration, not append to it.
                old_regexp = rf'--bs-link-color:\s*{re.escape(absent_color_str)};'
                self.assertEqual(len(re.findall(old_regexp, css, flags=re.I)), 0,
                                 f'Stale --bs-link-color: {absent_color_str} still in compiled CSS')

        #   The editor uses Post/Redirect/Get, so each POST returns a 302 to the
        #   editor; follow=True lands on the resulting 200 GET (and the CSS is
        #   compiled during the POST, before the redirect).
        color_str1 = '#%06X' % random.randint(0, 1 << 24)
        config_dict = {'apply': True, 'linkColor': color_str1}
        response = self.client.post('/themes/customize/', config_dict, follow=True)
        self.assertEqual(response.status_code, 200)
        verify_linkcolor(color_str1)

        #   Test that we can save this setting, change it, and reload
        config_dict = {'save': True, 'linkColor': color_str1, 'saveThemeName': 'save_test'}
        response = self.client.post('/themes/customize/', config_dict, follow=True)
        self.assertEqual(response.status_code, 200)

        color_str2 = '#%06X' % random.randint(0, 1 << 24)
        config_dict = {'apply': True, 'linkColor': color_str2}
        response = self.client.post('/themes/customize/', config_dict, follow=True)
        self.assertEqual(response.status_code, 200)
        verify_linkcolor(color_str2, absent_color_str=color_str1)

        config_dict = {'load': True, 'loadThemeName': 'save_test'}
        response = self.client.post('/themes/customize/', config_dict, follow=True)
        self.assertEqual(response.status_code, 200)
        verify_linkcolor(color_str1)

        #   We're done.  Log out.
        self.client.logout()

    def testEditorBootswatchApplyAndSaveLoad(self):
        """ PR #5862 review comments #2 and #3:
        - Switching the Bootswatch dropdown and editing a field in the same
          "Apply" must apply both changes together, not drop the field edit.
        - Saving a customization while a Bootswatch theme is active must
          persist that theme, so Loading the customization later restores it
          regardless of whichever Bootswatch theme happens to be active. """
        tc = ThemeController()
        scss_themes = [n for n in tc.get_theme_names() if tc.has_scss(n)]
        bw_themes = tc.get_bootswatch_themes()
        if not scss_themes or not bw_themes:
            self.skipTest('No SCSS theme / Bootswatch package available')
        theme_name = scss_themes[0]
        bw_a = bw_themes[0]
        bw_b = bw_themes[1] if len(bw_themes) > 1 else bw_themes[0]

        tc.clear_theme()
        tc.load_theme(theme_name)
        Tag.unSetTag('bootswatch_theme')

        self.client.login(username=self.admin.username, password='password')
        try:
            #   Comment #2: switch the Bootswatch theme AND edit a field in
            #   one Apply -- both must take effect.
            custom_color = '#%06X' % random.randint(0, 1 << 24)
            config_dict = {'apply': True, 'bootswatch_theme': bw_a, 'linkColor': custom_color}
            response = self.client.post('/themes/customize/', config_dict, follow=True)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(Tag.getTag('bootswatch_theme', default=''), bw_a)
            self.assertEqual(tc.get_current_params().get('linkColor'), custom_color)

            #   Comment #3: saving while bw_a is active persists it in the
            #   customization file; switching the live tag away and then
            #   Loading that customization must restore bw_a.
            config_dict = {'save': True, 'bootswatch_theme': bw_a, 'linkColor': custom_color,
                            'saveThemeName': 'bootswatch_save_test'}
            response = self.client.post('/themes/customize/', config_dict, follow=True)
            self.assertEqual(response.status_code, 200)

            Tag.setTag('bootswatch_theme', value=bw_b)
            config_dict = {'load': True, 'loadThemeName': 'bootswatch_save_test'}
            response = self.client.post('/themes/customize/', config_dict, follow=True)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(Tag.getTag('bootswatch_theme', default=''), bw_a)
        finally:
            self.client.logout()
            try:
                tc.delete_customizations('bootswatch_save_test')
            except OSError:
                pass
            Tag.unSetTag('bootswatch_theme')

    def testBigpictureSidebarLinkCanBeSavedWithoutHoverOverride(self):
        tc = ThemeController()
        bootswatch_theme = tc.get_bootswatch_themes()[0]
        save_name = f'bigpicture_sidebar_{random.randint(0, 1 << 24):06x}'
        tc.clear_theme()
        tc.load_theme('bigpicture')
        Tag.setTag('bootswatch_theme', value=bootswatch_theme)
        self.client.login(username=self.admin.username, password='password')
        try:
            response = self.client.get('/themes/customize/')
            self.assertEqual(response.status_code, 200)
            self.assertEqual(
                len(re.findall(r'<input[^>]*\bname="sidebarLink"', str(response.content, encoding='UTF-8'))),
                1,
            )
            advanced = tc.find_theme_variables('bigpicture', theme_only=True)
            self.assertFalse(any(
                key.startswith('sidebar') for variables in advanced.values() for key in variables
            ))
            initial_hover = response.context['sidebarLinkHover']

            # Defaults depend only on the palette, so an untouched hover stays untouched.
            sidebar_link = '#123456'
            response = self.client.post('/themes/customize/', {
                'save': True,
                'saveThemeName': save_name,
                'bootswatch_theme': bootswatch_theme,
                'sidebarLink': sidebar_link,
                'sidebarLinkHover': initial_hover,
            }, follow=True)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(tc.get_current_params().get('sidebarLink'), sidebar_link)
            self.assertNotIn('sidebarLinkHover', tc.get_current_params())
            self.assertEqual(response.context['sidebarLinkHover'], initial_hover)
            self.assertEqual(response.context['variable_defaults']['sidebarLinkHover'], initial_hover)

            saved_vars, _, _ = tc.load_customizations(save_name)
            self.assertEqual(saved_vars['sidebarLink'], sidebar_link)

            response = self.client.post('/themes/customize/', {
                'load': True,
                'loadThemeName': save_name,
            }, follow=True)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(tc.get_current_params().get('sidebarLink'), sidebar_link)
            self.assertNotIn('sidebarLinkHover', tc.get_current_params())
        finally:
            self.client.logout()
            try:
                tc.delete_customizations(save_name)
            except OSError:
                pass
            Tag.unSetTag('bootswatch_theme')

    def testRecompileThemeCreatesMissingCustomization(self):
        """ Check that recompile_theme does not crash and leaves the system in a consistent state
            by creating the customization file if it is missing. """
        import tempfile
        import uuid

        tc = ThemeController()
        tc.clear_theme()
        tc.load_theme('barebones')

        # Use a temporary directory + unique filename to avoid dirtying the working tree
        original_themes_dir = themes_settings.themes_dir
        themes_settings.themes_dir = tempfile.mkdtemp()
        fake_customization_name = f'test_missing_{uuid.uuid4().hex}'
        customization_file = os.path.join(themes_settings.themes_dir, f'{fake_customization_name}.less')

        tc.set_current_customization(fake_customization_name)

        try:
            # This shouldn't raise FileNotFoundError; it should catch it and create the file
            tc.recompile_theme(customization_name=fake_customization_name)

            # The file should be created now
            self.assertTrue(os.path.exists(customization_file))
        finally:
            # Cleanup tag and temporary files
            tc.unset_current_customization()
            shutil.rmtree(themes_settings.themes_dir, ignore_errors=True)
            themes_settings.themes_dir = original_themes_dir


class ScssPipelineTest(TestCase):
    """Unit tests for the Bootstrap 5 SCSS theme compilation pipeline."""

    def setUp(self):
        self._css_file = themes_settings.COMPILED_CSS_FILE
        themes_settings.COMPILED_CSS_FILE = worker_css_file()
        self.tc = ThemeController()
        self.css_filename = os.path.join(settings.MEDIA_ROOT, 'styles', themes_settings.COMPILED_CSS_FILE)

    def tearDown(self):
        themes_settings.COMPILED_CSS_FILE = self._css_file
        if os.path.exists(self.css_filename):
            os.remove(self.css_filename)

    def test_all_themes_use_scss_pipeline(self):
        """Every bundled theme should have a scss/ directory (Bootstrap 5 pipeline)."""
        for theme_name in self.tc.get_theme_names():
            self.assertTrue(
                self.tc.has_scss(theme_name),
                f'{theme_name} is missing scss/ — expected Bootstrap 5 SCSS pipeline',
            )

    def test_get_scss_names_includes_theme_editor_sources(self):
        """get_scss_names() includes theme-editor and theme SCSS before Bootstrap import."""
        names = [f.replace('\\', '/') for f in self.tc.get_scss_names('barebones')]
        self.assertTrue(
            any('theme_editor/scss/variables_custom.scss' in f for f in names),
            'variables_custom.scss should be included',
        )
        self.assertTrue(
            any('theme_data/barebones/scss/main.scss' in f for f in names),
            'theme main.scss should be included',
        )
        self.assertFalse(
            any('.less' in f for f in names),
            'Legacy LESS sources should not appear in SCSS pipeline',
        )

    def test_compile_css_produces_bs5_markers(self):
        """compile_css() output contains BS5 markers and no BS3 glyphicon class."""
        self.tc.compile_css('barebones', {}, self.css_filename)
        with open(self.css_filename) as f:
            css = f.read()
        self.assertGreater(len(css), 10000)
        self.assertIn('.navbar-toggler', css, 'Missing .navbar-toggler — BS5 not compiling')
        self.assertIn('.card', css, 'Missing .card — BS5 not compiling')
        self.assertIn('.bi', css, 'Missing .bi — Bootstrap Icons not included')
        self.assertNotIn('.glyphicon', css, '.glyphicon present — BS3 leaked into BS5 output')

    def _read_compiled_css(self):
        with open(self.css_filename) as f:
            return f.read()

    def test_compile_default_css_produces_bs5_markers(self):
        """compile_default_css() builds stock Bootstrap 5 without any theme."""
        self.tc.compile_default_css()
        css = self._read_compiled_css()
        self.assertIn('.navbar-toggler', css, 'Missing .navbar-toggler — BS5 not compiling')
        self.assertIn('.card', css, 'Missing .card — BS5 not compiling')
        self.assertIn('.bi', css, 'Missing .bi — Bootstrap Icons not included')

    def test_clear_theme_leaves_default_stylesheet(self):
        """clear_theme() replaces the compiled CSS with stock Bootstrap rather than deleting it."""
        #   A scratch MEDIA_ROOT, so clear_theme() can't delete real theme media
        #   or race other test workers.
        tmp_media = tempfile.mkdtemp()
        os.makedirs(os.path.join(tmp_media, 'styles'))
        self.addCleanup(shutil.rmtree, tmp_media, ignore_errors=True)
        self.addCleanup(setattr, settings, 'MEDIA_ROOT', settings.MEDIA_ROOT)
        settings.MEDIA_ROOT = tmp_media
        tc = ThemeController()
        tc.clear_theme()
        with open(tc.css_filename) as f:
            self.assertIn('.card', f.read())
        #   getTag() falls back to a default, so check that a version was stored
        self.assertTrue(Tag.objects.filter(key='current_theme_version').exists())

    def test_recompile_theme_without_theme_compiles_default_stylesheet(self):
        """recompile_theme() on a site with no theme compiles stock Bootstrap instead of failing."""
        Tag.unSetTag('current_theme_name')
        self.tc.recompile_theme()
        self.assertIn('.card', self._read_compiled_css())

    def _scratch_css_filename(self):
        """Point MEDIA_ROOT at a temporary directory and return its stylesheet path."""
        tmp_media = tempfile.mkdtemp()
        os.makedirs(os.path.join(tmp_media, 'styles'))
        self.addCleanup(shutil.rmtree, tmp_media, ignore_errors=True)
        self.addCleanup(setattr, settings, 'MEDIA_ROOT', settings.MEDIA_ROOT)
        settings.MEDIA_ROOT = tmp_media
        return ThemeController().css_filename

    def test_clear_theme_keeps_backup_info_when_default_compile_fails(self):
        """A failed stock compile still returns the kept files, so a theme switch can restore them."""
        css_filename = self._scratch_css_filename()
        kept = os.path.join(settings.MEDIA_ROOT, 'images', 'theme', 'header.png')
        os.makedirs(os.path.dirname(kept))
        with open(kept, 'w') as f:
            f.write('header')
        with open(css_filename, 'w') as f:
            f.write('/* old theme */')
        with mock.patch.object(ThemeController, 'compile_default_css', side_effect=RuntimeError('sass failed')), \
                self.assertLogs('esp.themes.controllers', 'ERROR'):
            backup_info = ThemeController().clear_theme(keep_files=['images/theme/header.png'])
        self.assertEqual([name for name, _ in backup_info], ['images/theme/header.png'])
        self.addCleanup(lambda: [os.remove(path) for _, path in backup_info if os.path.exists(path)])
        self.assertFalse(os.path.exists(css_filename))

    def test_ensure_theme_css_creates_default_stylesheet_without_theme(self):
        css_filename = self._scratch_css_filename()
        Tag.unSetTag('current_theme_name')
        call_command('ensure_theme_css')
        with open(css_filename) as f:
            self.assertIn('.card', f.read())

    def test_ensure_theme_css_does_not_reload_selected_theme(self):
        """A missing stylesheet for a selected theme is reported, not rebuilt."""
        css_filename = self._scratch_css_filename()
        Tag.setTag('current_theme_name', value='barebones')
        self.addCleanup(Tag.unSetTag, 'current_theme_name')
        with mock.patch.object(ThemeController, 'clear_theme') as clear_theme, \
                self.assertLogs('esp.themes.management.commands.ensure_theme_css', 'WARNING'):
            call_command('ensure_theme_css')
        clear_theme.assert_not_called()
        self.assertFalse(os.path.exists(css_filename))

    def test_ensure_theme_css_leaves_existing_stylesheet(self):
        css_filename = self._scratch_css_filename()
        with open(css_filename, 'w') as f:
            f.write('/* existing */')
        call_command('ensure_theme_css')
        with open(css_filename) as f:
            self.assertEqual(f.read(), '/* existing */')

    def test_get_variable_defaults_roundtrip(self):
        """get_variable_defaults() compiles and returns a non-empty dict for every theme."""
        for theme_name in self.tc.get_theme_names():
            defaults = self.tc.get_variable_defaults(theme_name)
            self.assertIsInstance(defaults, dict)
            self.assertGreater(len(defaults), 0, f'{theme_name}: get_variable_defaults() returned empty dict')

    def test_get_bootswatch_themes_returns_sorted_list(self):
        """get_bootswatch_themes() returns a sorted list; empty list when npm package absent."""
        themes_list = self.tc.get_bootswatch_themes()
        self.assertIsInstance(themes_list, list)
        self.assertEqual(themes_list, sorted(themes_list), 'Bootswatch theme list must be sorted')

    def test_bootswatch_themes_have_required_scss_files(self):
        """Each discovered Bootswatch theme has _variables.scss and _bootswatch.scss (Bootswatch 5 SCSS layout)."""
        bootswatch_dist = os.path.normpath(os.path.join(
            themes_settings.scss_dir, '..', 'node_modules', 'bootswatch', 'dist'
        ))
        for name in self.tc.get_bootswatch_themes():
            self.assertTrue(
                os.path.exists(os.path.join(bootswatch_dist, name, '_variables.scss')),
                f'bootswatch/dist/{name}/_variables.scss missing'
            )
            self.assertTrue(
                os.path.exists(os.path.join(bootswatch_dist, name, '_bootswatch.scss')),
                f'bootswatch/dist/{name}/_bootswatch.scss missing'
            )

    def test_compile_css_with_scss_bootswatch_produces_valid_output(self):
        """compile_css() with a Bootswatch 5 skin on an SCSS theme compiles to non-trivial CSS."""
        scss_themes = [n for n in self.tc.get_theme_names() if self.tc.has_scss(n)]
        if not scss_themes:
            self.skipTest('No SCSS themes available')
        themes_list = self.tc.get_bootswatch_themes()
        if not themes_list:
            self.skipTest('Bootswatch 5 npm package not installed')
        self.tc.compile_css(scss_themes[0], {}, self.css_filename, bootswatch_theme=themes_list[0])
        with open(self.css_filename) as f:
            css = f.read()
        self.assertGreater(len(css), 10000)
        self.assertIn('--bs-', css, 'Compiled CSS should contain Bootstrap 5 custom properties')

    def test_compile_css_raises_for_unknown_explicit_bootswatch(self):
        """compile_css() raises ValueError when an unknown Bootswatch skin is passed explicitly."""
        scss_themes = [n for n in self.tc.get_theme_names() if self.tc.has_scss(n)]
        if not scss_themes:
            self.skipTest('No SCSS themes available')
        with self.assertRaises(ValueError):
            self.tc.compile_css(scss_themes[0], {}, self.css_filename,
                                bootswatch_theme='no-such-bootswatch-skin')

    def test_compile_css_raises_for_theme_without_scss(self):
        """compile_css() rejects themes that lack SCSS sources."""
        with self.assertRaises(ValueError):
            self.tc.compile_css('nonexistent_theme_xyz', {}, self.css_filename)

    def test_get_variable_defaults_raises_for_theme_without_scss(self):
        """get_variable_defaults() rejects known theme names that lack SCSS."""
        # Force a name that is in _ALL_THEMES but not _SCSS_THEMES by patching.
        import esp.themes.controllers as controllers_mod
        with mock.patch.object(controllers_mod, '_ALL_THEMES', frozenset({'fake_less_only'})):
            with mock.patch.object(controllers_mod, '_SCSS_THEMES', frozenset()):
                with self.assertRaises(ValueError) as ctx:
                    self.tc.get_variable_defaults('fake_less_only')
        self.assertIn('no SCSS sources', str(ctx.exception))


class DropletsFooterStylingTest(TestCase):
    """Footer background/text/link colors must be independently customizable
    from the navbar's, defaulting to the previous (shared) appearance so
    existing sites see no visual change. See issue #5028: the footer's <nav>
    reuses the navbar's .bg-dark class, so without a footer-specific rule any
    navbarInverseBackground change also (unintentionally) recolors the footer."""

    def setUp(self):
        self._css_file = themes_settings.COMPILED_CSS_FILE
        themes_settings.COMPILED_CSS_FILE = worker_css_file()
        self.tc = ThemeController()
        self.css_filename = os.path.join(settings.MEDIA_ROOT, 'styles', themes_settings.COMPILED_CSS_FILE)
        if not self.tc.has_scss('droplets'):
            self.skipTest('droplets theme has no SCSS sources')

    def tearDown(self):
        themes_settings.COMPILED_CSS_FILE = self._css_file
        if os.path.exists(self.css_filename):
            os.remove(self.css_filename)

    def test_footer_background_defaults_to_stock_navbar_inverse_background(self):
        """Leaving both navbarInverseBackground and footerBackground untouched
        must render the footer identically to the navbar. No footer-specific
        rule is emitted at all -- the footer's <nav> inherits the navbar's
        .navbar.bg-dark rule (#111111 stock default), keeping it in lockstep
        with the navbar exactly as it was before #5028."""
        self.tc.compile_css('droplets', {}, self.css_filename)
        with open(self.css_filename) as f:
            css = f.read()
        self.assertIn('.navbar.bg-dark {\n  background-color: #111111 !important;\n}', css)
        self.assertNotIn('.footer-container .navbar.bg-dark', css)

    def test_footer_background_navbar_only_override_still_tracks(self):
        """Overriding navbarInverseBackground alone (footerBackground left
        untouched) must recolor the footer along with the navbar rather than
        pinning it to the $footerBackground default -- the pre-#5028 inherited
        behavior. Without this, deploying #5028 would visibly change every site
        that had customized only its navbar color."""
        self.tc.compile_css(
            'droplets', {'navbarInverseBackground': '#00ff00'}, self.css_filename,
        )
        with open(self.css_filename) as f:
            css = f.read()
        self.assertNotIn('.footer-container .navbar.bg-dark', css)
        self.assertIn('.navbar.bg-dark {\n  background-color: #00ff00 !important;\n}', css)

    def test_footer_text_and_link_default_to_inherited_translucent_white(self):
        """With footerText/footerLinkColor untouched, the footer text and links
        keep their previous translucent-white rendering rather than the literal
        $footer* hex defaults, so an unmodified site is unchanged (#5028)."""
        self.tc.compile_css('droplets', {}, self.css_filename)
        with open(self.css_filename) as f:
            css = f.read()
        self.assertIn('#footer .navbar-nav a {\n  color: rgba(255, 255, 255, 0.85);', css)
        self.assertIn('#footer .qsd_header {\n  color: rgba(255, 255, 255, 0.7);', css)

    def test_footer_background_can_be_customized_independently(self):
        """Setting footerBackground must recolor only the footer, leaving the
        navbar's own background-color rule at its own (different) value."""
        self.tc.compile_css(
            'droplets',
            {'navbarInverseBackground': '#00ff00', 'footerBackground': '#ff00ff'},
            self.css_filename,
        )
        with open(self.css_filename) as f:
            css = f.read()
        self.assertIn('.footer-container .navbar.bg-dark {\n  background-color: #ff00ff !important;\n}', css)
        self.assertIn('.navbar.bg-dark {\n  background-color: #00ff00 !important;\n}', css)

    def test_footer_background_bootswatch_default_has_no_override_rule(self):
        """Under an active Bootswatch theme, an untouched footerBackground must
        not emit a footer-specific rule at all -- the footer should flow
        through as pure Bootswatch, same as the navbar."""
        bw_themes = self.tc.get_bootswatch_themes()
        if not bw_themes:
            self.skipTest('Bootswatch 5 npm package not installed')
        self.tc.compile_css('droplets', {}, self.css_filename, bootswatch_theme=bw_themes[0])
        with open(self.css_filename) as f:
            css = f.read()
        self.assertNotIn('.footer-container .navbar.bg-dark', css)

    def test_footer_background_bootswatch_explicit_override(self):
        """Under an active Bootswatch theme, explicitly setting footerBackground
        must still emit a footer-only override rule."""
        bw_themes = self.tc.get_bootswatch_themes()
        if not bw_themes:
            self.skipTest('Bootswatch 5 npm package not installed')
        self.tc.compile_css(
            'droplets', {'footerBackground': '#ff00ff'}, self.css_filename, bootswatch_theme=bw_themes[0],
        )
        with open(self.css_filename) as f:
            css = f.read()
        self.assertIn('.footer-container .navbar.bg-dark {\n  background: #ff00ff !important;\n}', css)

    def test_footer_text_and_link_colors_are_customizable(self):
        """footerText/footerLinkColor must be substitutable independently of
        the navbar's own text/link color variables, and must land on the
        footer-scoped selectors specifically (not merely appear anywhere in
        the compiled CSS)."""
        self.tc.compile_css(
            'droplets',
            {'footerText': '#123456', 'footerLinkColor': '#654321'},
            self.css_filename,
        )
        with open(self.css_filename) as f:
            css = f.read()
        self.assertIn('#footer .qsd_header {\n  color: #123456;', css)
        self.assertIn('#footer .navbar-nav a {\n  color: #654321 !important;', css)
        self.assertIn('#footer .qsd_view_visible {\n  border: none;\n  color: #654321;', css)

    def test_footer_background_bootswatch_navbar_only_override_still_tracks(self):
        """Under an active Bootswatch theme, overriding navbarInverseBackground
        alone (footerBackground left untouched) must still recolor the footer:
        with no footer-specific rule emitted, the footer's <nav> falls through
        to the same .navbar.bg-dark rule the navbar override adds."""
        bw_themes = self.tc.get_bootswatch_themes()
        if not bw_themes:
            self.skipTest('Bootswatch 5 npm package not installed')
        self.tc.compile_css(
            'droplets', {'navbarInverseBackground': '#123456'}, self.css_filename, bootswatch_theme=bw_themes[0],
        )
        with open(self.css_filename) as f:
            css = f.read()
        self.assertNotIn('.footer-container .navbar.bg-dark', css)
        self.assertIn('.navbar.bg-dark {\n  background: #123456 !important;\n}', css)

    def test_footer_variables_are_literal_hex_for_editor_type_detection(self):
        """Regression guard for the editor's type-sniffing heuristic
        (views.py editor(), which classifies each 'advanced' variable's
        <input> as color/length/text): it infers 'color' input type ONLY
        from a raw SCSS value starting with '#' -- a variable reference
        (e.g. '$navbarInverseBackground') or an rgba() default silently
        falls through to a plain text field showing the raw SCSS source
        text as the value, instead of a color picker.
        footerBackground/footerText/footerLinkColor must therefore stay
        declared as literal hex in variables.scss."""
        variables = self.tc.find_theme_variables('droplets', theme_only=True, flat=True)
        for varname in ('footerBackground', 'footerText', 'footerLinkColor'):
            self.assertTrue(
                variables[varname].startswith('#'),
                f'{varname} = {variables[varname]!r} does not start with "#" -- '
                'the theme editor will render it as a plain text field, not a color picker',
            )

    def test_theme_rule_files_declare_no_editor_variables(self):
        """Every `$name:` in a theme's SCSS becomes an editor field, so rule files
        must not assign variables: a duplicate of a built-in field (e.g. bigpicture's
        sidebarLink) is submitted twice and the later copy discards the admin's edit."""
        for theme in self.tc.get_theme_names():
            if not self.tc.has_scss(theme):
                continue
            for filename, variables in self.tc.find_theme_variables(theme, theme_only=True).items():
                if not os.path.basename(filename).startswith('variables'):
                    self.assertEqual(variables, {}, f'{theme}: {filename} declares editor variables')


class DropletsContentBackgroundTest(TestCase):
    """droplets paints #main only when its background differs from the page's."""

    def setUp(self):
        self._css_file = themes_settings.COMPILED_CSS_FILE
        themes_settings.COMPILED_CSS_FILE = worker_css_file()
        self.tc = ThemeController()
        self.css_filename = os.path.join(settings.MEDIA_ROOT, 'styles', themes_settings.COMPILED_CSS_FILE)
        if not self.tc.has_scss('droplets'):
            self.skipTest('droplets theme has no SCSS sources')

    def tearDown(self):
        themes_settings.COMPILED_CSS_FILE = self._css_file
        if os.path.exists(self.css_filename):
            os.remove(self.css_filename)

    def main_background(self, variable_data, bootswatch_theme=None):
        """Compile droplets and return #main's background-color, or None if unpainted."""
        self.tc.compile_css('droplets', variable_data, self.css_filename, bootswatch_theme=bootswatch_theme)
        with open(self.css_filename) as f:
            css = f.read()
        match = re.search(r'^#main \{\n  background-color: ([^;]+);', css, re.MULTILINE)
        return match.group(1) if match else None

    def dark_bootswatch_theme(self):
        if 'darkly' not in self.tc.get_bootswatch_themes():
            self.skipTest('Bootswatch 5 npm package not installed')
        return 'darkly'

    def test_default_leaves_main_unpainted(self):
        self.assertIsNone(self.main_background({}))

    def test_content_background_paints_main(self):
        self.assertEqual(self.main_background({'contentBackground': '#fafafa'}), '#fafafa')

    def test_page_background_change_shows_content_background(self):
        """The editor shows Content Background as white, so a grey page gets a white panel."""
        self.assertEqual(self.main_background({'bodyBackground': '#e0e0e0'}), '#fff')

    def test_matching_backgrounds_leave_main_unpainted(self):
        self.assertIsNone(self.main_background({'bodyBackground': '#e0e0e0', 'contentBackground': '#e0e0e0'}))

    def test_bootswatch_default_leaves_main_unpainted(self):
        self.assertIsNone(self.main_background({}, self.dark_bootswatch_theme()))

    def test_bootswatch_page_background_keeps_skin_content_background(self):
        """An untouched Content Background keeps the skin's $body-bg, as the editor shows it."""
        bootswatch_theme = self.dark_bootswatch_theme()
        expected = self.tc.get_bootswatch_esp_vars(bootswatch_theme, esp_theme='droplets')['contentBackground']
        background = self.main_background({'bodyBackground': '#123456'}, bootswatch_theme)
        self.assertIsNotNone(background)
        self.assertEqual(self.tc._norm_hex(background), expected)

    def test_bootswatch_content_background_paints_main(self):
        self.assertEqual(
            self.main_background({'contentBackground': '#fefefe'}, self.dark_bootswatch_theme()), '#fefefe',
        )


class HeadingsColorTest(TestCase):
    """The Headings colour must reach Bootstrap's $headings-color without Bootswatch."""

    def setUp(self):
        self._css_file = themes_settings.COMPILED_CSS_FILE
        themes_settings.COMPILED_CSS_FILE = worker_css_file()
        self.tc = ThemeController()
        self.css_filename = os.path.join(settings.MEDIA_ROOT, 'styles', themes_settings.COMPILED_CSS_FILE)
        if not self.tc.has_scss('droplets'):
            self.skipTest('droplets theme has no SCSS sources')

    def tearDown(self):
        themes_settings.COMPILED_CSS_FILE = self._css_file
        if os.path.exists(self.css_filename):
            os.remove(self.css_filename)

    def test_headings_color_customized(self):
        self.tc.compile_css('droplets', {'headingsColor': '#0088cc'}, self.css_filename)
        with open(self.css_filename) as f:
            css = f.read()
        self.assertIn('--bs-heading-color: #0088cc;', css)


class BarebonesEditorFieldsTest(TestCase):
    """barebones applies the navbar, sidebar and hero fields the editor shows for it,
    each only once the admin changes it."""

    def setUp(self):
        self._css_file = themes_settings.COMPILED_CSS_FILE
        themes_settings.COMPILED_CSS_FILE = worker_css_file()
        self.tc = ThemeController()
        self.css_filename = os.path.join(settings.MEDIA_ROOT, 'styles', themes_settings.COMPILED_CSS_FILE)

    def tearDown(self):
        themes_settings.COMPILED_CSS_FILE = self._css_file
        if os.path.exists(self.css_filename):
            os.remove(self.css_filename)

    def compile(self, variable_data, bootswatch_theme=None):
        self.tc.compile_css('barebones', variable_data, self.css_filename, bootswatch_theme=bootswatch_theme)
        with open(self.css_filename) as f:
            return f.read()

    def test_navbar_unchanged_by_default(self):
        self.assertNotIn('.navbar.bg-light {', self.compile({}))

    def test_navbar_fields_apply(self):
        css = self.compile({'navbarBackground': '#1a2b3c', 'navbarText': '#fefefe',
                            'navbarLinkColor': '#dddddd', 'navbarLinkColorHover': '#eeeeee'})
        self.assertIn('background: #1a2b3c !important;', css)
        self.assertIn('--bs-navbar-brand-color: #fefefe;', css)
        self.assertIn('--bs-navbar-color: #dddddd;', css)
        self.assertIn('--bs-navbar-hover-color: #eeeeee;', css)

    def test_navbar_background_fades_into_changed_highlight(self):
        css = self.compile({'navbarBackground': '#1a2b3c', 'navbarBackgroundHighlight': '#3c2b1a'})
        self.assertIn('background: linear-gradient(#1a2b3c, #3c2b1a) !important;', css)

    def test_navbar_highlight_alone_keeps_bootswatch_background(self):
        if 'darkly' not in self.tc.get_bootswatch_themes():
            self.skipTest('Bootswatch 5 npm package not installed')
        css = self.compile({'navbarBackgroundHighlight': '#123456'}, bootswatch_theme='darkly')
        self.assertIn('background: linear-gradient(#adb5bd, #123456) !important;', css)

    def test_navbar_editor_defaults_follow_bootswatch_light_navbar(self):
        """Darkly sets $navbar-light-color to rgba($gray-900, .7) over its $light."""
        if 'darkly' not in self.tc.get_bootswatch_themes():
            self.skipTest('Bootswatch 5 npm package not installed')
        derived = self.tc.get_bootswatch_esp_vars('darkly', esp_theme='barebones')
        self.assertEqual(derived['navbarBackground'], '#adb5bd')
        self.assertEqual(derived['navbarText'], '#222222')
        self.assertEqual(derived['navbarLinkColor'], ThemeController._mix_hex('#222222', '#adb5bd', 0.7))

    def test_sidebar_unchanged_by_default(self):
        self.assertNotIn('.sidebar', self.compile({}))

    def test_sidebar_fields_apply(self):
        css = self.compile({'sidebarBackground': '#1a2b3c', 'sidebarHeader': '#fefefe',
                            'sidebarLink': '#dddddd', 'sidebarLinkHover': '#eeeeee', 'sidebarHover': '#2b3c4d',
                            'sidebarActive': '#ffffff', 'sidebarActiveBackground': '#3c4d5e'})
        self.assertIn('.sidebar {\n  background: #1a2b3c;', css)
        self.assertIn('.sidebar .dropdown-header {\n  color: #fefefe;', css)
        self.assertIn('.sidebar li:not(.dropdown-header) > a {\n  color: #dddddd;', css)
        self.assertIn('background-color: #2b3c4d;', css)
        self.assertIn('color: #eeeeee;', css)
        self.assertIn('.sidebar li:not(.dropdown-header).active {\n  background-color: #3c4d5e;', css)
        self.assertIn('.sidebar li:not(.dropdown-header).active > a {\n  color: #ffffff;', css)

    def test_hero_unit_unchanged_by_default(self):
        self.assertNotIn('.jumbotron {\n  background-color:', self.compile({}))

    def test_hero_unit_background_applies(self):
        self.assertIn('.jumbotron {\n  background-color: #1a2b3c;', self.compile({'heroUnitBackground': '#1a2b3c'}))


class BigpictureAccentTest(TestCase):
    """Under a Bootswatch theme, bigpicture's accents apply only once the admin edits them."""

    def setUp(self):
        self._css_file = themes_settings.COMPILED_CSS_FILE
        themes_settings.COMPILED_CSS_FILE = worker_css_file()
        self.tc = ThemeController()
        self.css_filename = os.path.join(settings.MEDIA_ROOT, 'styles', themes_settings.COMPILED_CSS_FILE)
        if 'darkly' not in self.tc.get_bootswatch_themes():
            self.skipTest('Bootswatch 5 npm package not installed')

    def tearDown(self):
        themes_settings.COMPILED_CSS_FILE = self._css_file
        if os.path.exists(self.css_filename):
            os.remove(self.css_filename)

    def compile(self, variable_data):
        self.tc.compile_css('bigpicture', variable_data, self.css_filename, bootswatch_theme='darkly')
        with open(self.css_filename) as f:
            return f.read()

    def test_accents_omitted_until_edited(self):
        self.assertNotIn('#main h1, #main .h1 {\n  color:', self.compile({}))

    def test_edited_accents_apply(self):
        css = self.compile({'accent2': '#1a2b3c', 'accent1': '#3c2b1a'})
        self.assertIn('#main h1, #main .h1 {\n  color: #1a2b3c;', css)
        self.assertIn('#main .btn:active, #main .btn:focus {\n  border-color: #3c2b1a;', css)

    def test_edited_headings_and_links_win_over_edited_accent(self):
        css = self.compile({'accent2': '#1a2b3c', 'headingsColor': '#3c2b1a', 'linkColor': '#4d3c2b'})
        self.assertNotIn('#main h1, #main .h1 {\n  color:', css)
        self.assertNotIn('#main a:where(:not(.btn, .module_link_large, .link_button)) {\n  color:', css)

    def test_edited_link_hover_wins_over_edited_accent(self):
        css = self.compile({'accent2': '#1a2b3c', 'linkColorHover': '#abcdef'})
        self.assertIn(':hover, #main a:where(:not(.btn, .module_link_large, .link_button)):focus {\n  color: #abcdef;', css)


class RecompileThemeCommandTest(TestCase):
    """recompile_theme management command must resolve names before retry."""

    def test_retry_reuses_theme_and_customization_resolved_up_front(self):
        from esp.themes.management.commands.recompile_theme import Command

        tc = mock.Mock()
        tc.get_current_theme.return_value = 'droplets'
        tc.get_current_customization.return_value = 'my_custom'
        tc.recompile_theme.side_effect = [RuntimeError('first failure'), None]

        with mock.patch('esp.themes.controllers.ThemeController', return_value=tc):
            Command().handle()

        self.assertEqual(tc.recompile_theme.call_count, 2)
        for call_args in tc.recompile_theme.call_args_list:
            self.assertEqual(call_args.kwargs['theme_name'], 'droplets')
            self.assertEqual(call_args.kwargs['customization_name'], 'my_custom')
        # Names are read once before any attempt (not again on retry).
        tc.get_current_theme.assert_called_once()
        tc.get_current_customization.assert_called_once()


class ShortHexOverrideTest(TestCase):
    """Colour pickers submit #333 as #333333; an unchanged default must not become an override."""

    def setUp(self):
        self._css_file = themes_settings.COMPILED_CSS_FILE
        themes_settings.COMPILED_CSS_FILE = worker_css_file()
        self.tc = ThemeController()
        self.css_filename = os.path.join(settings.MEDIA_ROOT, 'styles', themes_settings.COMPILED_CSS_FILE)
        self.tc.load_theme('fruitsalad')
        Tag.unSetTag('bootswatch_theme')

    def tearDown(self):
        themes_settings.COMPILED_CSS_FILE = self._css_file
        if os.path.exists(self.css_filename):
            os.remove(self.css_filename)
        Tag.setTag('current_theme_params', value='{}')

    def test_normalized_scss_value(self):
        from esp.themes.controllers import _normalized_scss_value
        self.assertEqual(_normalized_scss_value(' #3A3 '), '#33aa33')
        self.assertEqual(_normalized_scss_value('#08cf'), '#0088ccff')
        self.assertEqual(_normalized_scss_value('#123456'), '#123456')
        self.assertEqual(_normalized_scss_value('14px'), '14px')

    def test_six_digit_form_of_short_default_is_not_an_override(self):
        defaults = self.tc.find_theme_variables('fruitsalad', flat=True)
        self.assertEqual(defaults['textColor'], '#333')
        submitted = dict(defaults, textColor='#333333', linkColor='#c0392b')
        self.tc.customize_theme(submitted)
        self.assertEqual(self.tc.get_current_params(), {'linkColor': '#c0392b'})


class EspOverriddenBehaviorTest(TestCase):
    """Guarantees around the $esp-overridden set when a Bootswatch theme is
    active: fields matching the displayed (Bootswatch-derived) default must
    not become overrides, genuinely changed fields must, and switching themes
    must not carry stale overrides forward. (Raised in PR review as untested.)"""

    def setUp(self):
        self._css_file = themes_settings.COMPILED_CSS_FILE
        themes_settings.COMPILED_CSS_FILE = worker_css_file()
        self.tc = ThemeController()
        self.css_filename = os.path.join(settings.MEDIA_ROOT, 'styles', themes_settings.COMPILED_CSS_FILE)
        scss_themes = [n for n in self.tc.get_theme_names() if self.tc.has_scss(n)]
        if not scss_themes:
            self.skipTest('No SCSS themes available')
        self.theme_name = scss_themes[0]
        bw_themes = self.tc.get_bootswatch_themes()
        if not bw_themes:
            self.skipTest('Bootswatch 5 npm package not installed')
        self.bw_theme = bw_themes[0]
        self.tc.load_theme(self.theme_name)
        Tag.setTag('bootswatch_theme', value=self.bw_theme)

    def tearDown(self):
        themes_settings.COMPILED_CSS_FILE = self._css_file
        if os.path.exists(self.css_filename):
            os.remove(self.css_filename)
        Tag.unSetTag('bootswatch_theme')
        Tag.setTag('current_theme_params', value='{}')

    def test_effective_defaults_include_bootswatch_derivation(self):
        """get_effective_defaults() must be overlaid with the Bootswatch theme's
        derived colours, not just the raw SCSS defaults."""
        bw_vars = self.tc.get_bootswatch_esp_vars(self.bw_theme, esp_theme=self.theme_name)
        effective = self.tc.get_effective_defaults(self.theme_name, self.bw_theme)
        for key, val in bw_vars.items():
            self.assertEqual(effective[key], val)

    def test_unchanged_prefilled_values_do_not_become_overrides(self):
        """Submitting the form exactly as displayed (Bootswatch-derived
        defaults, nothing edited by the admin) must not persist any override."""
        effective = self.tc.get_effective_defaults(self.theme_name, self.bw_theme)
        self.tc.customize_theme(dict(effective))
        self.assertEqual(self.tc.get_current_params(), {})

    def test_genuinely_changed_value_is_persisted_as_override(self):
        """A field the admin actually edited away from the displayed default
        must be persisted, and only that field."""
        effective = dict(self.tc.get_effective_defaults(self.theme_name, self.bw_theme))
        effective['linkColor'] = '#123456'
        self.tc.customize_theme(effective)
        saved = self.tc.get_current_params()
        self.assertEqual(saved, {'linkColor': '#123456'})

    def test_switching_bootswatch_theme_does_not_carry_over_stale_overrides(self):
        """Save cleanly under theme A, then switch to theme B and resubmit the
        (dropdown-updated) form untouched: theme B's override set must be
        empty, not polluted with theme A's leftover colours."""
        effective_a = self.tc.get_effective_defaults(self.theme_name, self.bw_theme)
        self.tc.customize_theme(dict(effective_a))
        self.assertEqual(self.tc.get_current_params(), {})

        other_bw_themes = [t for t in self.tc.get_bootswatch_themes() if t != self.bw_theme]
        if not other_bw_themes:
            self.skipTest('Only one Bootswatch theme installed')
        theme_b = other_bw_themes[0]
        Tag.setTag('bootswatch_theme', value=theme_b)
        effective_b = self.tc.get_effective_defaults(self.theme_name, theme_b)
        self.tc.customize_theme(dict(effective_b))
        self.assertEqual(self.tc.get_current_params(), {})


class SafeCustomizationPathTest(TestCase):
    """Tests for the _safe_customization_path security helper."""

    def setUp(self):
        self.tc = ThemeController()
        # Use a temporary directory so tests don't touch working tree
        self._original_themes_dir = themes_settings.themes_dir
        self._tmpdir = tempfile.mkdtemp()
        themes_settings.themes_dir = self._tmpdir

    def tearDown(self):
        themes_settings.themes_dir = self._original_themes_dir
        shutil.rmtree(self._tmpdir, ignore_errors=True)

    def test_normal_name_returns_path_inside_themes_dir(self):
        """A simple alphanumeric name should resolve inside themes_dir."""
        path = self.tc._safe_customization_path('my_theme')
        self.assertTrue(path.startswith(os.path.realpath(self._tmpdir) + os.sep))
        self.assertTrue(path.endswith('.less'))

    def test_traversal_with_dotdot_raises(self):
        """Names containing '..' that escape themes_dir must raise."""
        with self.assertRaises(SuspiciousFileOperation):
            self.tc._safe_customization_path('../../etc/passwd')

    def test_absolute_path_raises(self):
        """An absolute path like '/tmp/evil' must raise."""
        with self.assertRaises(SuspiciousFileOperation):
            self.tc._safe_customization_path('/tmp/evil')

    def test_name_with_slash_raises(self):
        """A name with embedded slashes that escapes themes_dir must raise."""
        with self.assertRaises(SuspiciousFileOperation):
            self.tc._safe_customization_path('subdir/../../../etc/shadow')


class FindScssVariablesSecurityTest(TestCase):
    """Tests for find_scss_variables path-safety validation."""

    def setUp(self):
        self.tc = ThemeController()

    def test_find_scss_variables_rejects_path_outside_safe_roots(self):
        """find_scss_variables silently skips filenames that resolve outside safe roots."""
        outside_path = '/tmp/evil.scss'
        with mock.patch.object(self.tc, 'get_scss_names', return_value=[outside_path]):
            with self.assertLogs('esp.themes.controllers', level='WARNING') as cm:
                result = self.tc.find_scss_variables('barebones', flat=True)
        self.assertEqual(result, {})
        self.assertTrue(any('rejecting' in msg for msg in cm.output))

    def test_get_scss_names_unknown_theme_returns_global_files_only(self):
        """get_scss_names for an unknown theme returns only the global SCSS files."""
        names = self.tc.get_scss_names('nonexistent_theme_xyz')
        self.assertTrue(all('theme_data' not in f for f in names),
                        'Unknown theme should not produce theme_data/ entries')
        self.assertTrue(any('variables_custom.scss' in f for f in names))

    def test_find_theme_variables_uses_scss_pipeline(self):
        """find_theme_variables always delegates to find_scss_variables."""
        with mock.patch.object(self.tc, 'find_scss_variables', return_value={'x': '1'}) as mock_scss:
            result = self.tc.find_theme_variables('barebones')
        mock_scss.assert_called_once()
        self.assertEqual(result, {'x': '1'})


class FindScssVariablesCommentsTest(TestCase):
    """find_scss_variables ignores `$name: value;` text in SCSS comments."""

    def test_fruitsalad_comment_is_not_a_variable(self):
        variables = ThemeController().find_scss_variables('fruitsalad', flat=True)
        self.assertIn('tabcolor0_base_color', variables)
        self.assertNotIn('name', variables)

    def test_line_comments_are_skipped(self):
        variables = ThemeController().find_scss_variables('barebones', flat=True)
        self.assertNotIn('x', variables)

    def test_block_comment_start_inside_line_comment_is_ignored(self):
        from esp.themes.controllers import _strip_scss_comments
        scss = '// see /* note\n$brand: #123456;\n/* $fake: 1; */\n$url: url(http://a/b.png);\n$q: "a//b /* c";\n'
        variables = dict(re.findall(r'\$([a-zA-Z0-9_-]+):\s*(.*?);', _strip_scss_comments(scss)))
        self.assertEqual(variables, {'brand': '#123456', 'url': 'url(http://a/b.png)', 'q': '"a//b /* c"'})


class SanitizeScssValueTest(TestCase):
    """Tests for _sanitize_scss_value injection guard."""

    def setUp(self):
        from esp.themes.controllers import _sanitize_scss_value
        self._fn = _sanitize_scss_value

    def test_accepts_plain_color(self):
        self.assertEqual(self._fn('color', '#ff0000'), '#ff0000')

    def test_accepts_px_value(self):
        self.assertEqual(self._fn('font-size', '14px'), '14px')

    def test_rejects_at_import(self):
        with self.assertLogs('esp.themes.controllers', level='WARNING'):
            self.assertIsNone(self._fn('color', '@import "evil"'))

    def test_rejects_url(self):
        with self.assertLogs('esp.themes.controllers', level='WARNING'):
            self.assertIsNone(self._fn('bg', 'url(/evil)'))

    def test_rejects_semicolon(self):
        with self.assertLogs('esp.themes.controllers', level='WARNING'):
            self.assertIsNone(self._fn('color', 'red; background: evil'))

    def test_rejects_braces(self):
        with self.assertLogs('esp.themes.controllers', level='WARNING'):
            self.assertIsNone(self._fn('color', '{color: red}'))


class BigpictureSidebarBootswatchVarsTest(TestCase):
    """bigpicture's Bootswatch-derived sidebar colours must stay legible and
    mirror the `@if $bootswatch-active` derivation in bigpicture/scss/main.scss."""

    def _derive(self, variables):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        os.makedirs(os.path.join(tmp, 'fake'))
        with open(os.path.join(tmp, 'fake', '_variables.scss'), 'w') as f:
            f.write(''.join('$%s: %s !default;\n' % kv for kv in variables.items()))
        tc = ThemeController()
        with mock.patch('esp.themes.controllers._BOOTSWATCH_DIST', tmp), \
                mock.patch.object(ThemeController, 'get_bootswatch_themes', return_value=['fake']):
            return tc.get_bootswatch_esp_vars('fake', esp_theme='bigpicture')

    def test_contrast_ratio(self):
        self.assertAlmostEqual(ThemeController._contrast_ratio('#ffffff', '#000000'), 21)
        self.assertEqual(ThemeController._contrast_ratio('#123456', '#123456'), 1)

    def test_dark_theme_sidebar_follows_body(self):
        result = self._derive({'body-bg': '#222222', 'body-color': '#ffffff', 'primary': '#375a7f'})
        self.assertEqual(result['sidebarBackground'], ThemeController._mix_hex('#ffffff', '#222222', 0.05))
        self.assertEqual(result['sidebarText'], '#ffffff')
        # $primary is unreadable on the dark sidebar, so headers use the body colour.
        self.assertEqual(result['sidebarHeader'], '#ffffff')
        self.assertEqual(result['sidebarActiveBackground'], '#375a7f')

    def test_light_theme_keeps_primary_header(self):
        result = self._derive({'body-bg': '#ffffff', 'body-color': '#212529', 'primary': '#2c3e50'})
        self.assertEqual(result['sidebarHeader'], '#2c3e50')

    def test_body_color_falls_back_to_gray_900(self):
        # Bootstrap's $body-color defaults to $gray-900 (e.g. journal sets #222).
        result = self._derive({'gray-900': '#222', 'primary': '#eb6864'})
        self.assertEqual(result['textColor'], '#222222')

    def test_darkened_link_color_is_resolved(self):
        # morph: $link-color: darken($body-color, 20%)
        result = self._derive({'body-color': '#7b8ab8', 'primary': '#378dfc',
                               'link-color': 'darken($body-color, 20%)'})
        self.assertEqual(result['linkColor'], '#485785')


class CompileScssErrorPathTest(TestCase):
    """Tests for compile_scss error handling."""

    def setUp(self):
        self.tc = ThemeController()

    def test_compile_scss_raises_on_nonzero_returncode(self):
        """compile_scss raises ESPError_Log when the sass subprocess exits non-zero."""
        import unittest.mock as mock
        from esp.middleware.esperrormiddleware import ESPError_Log
        mock_proc = mock.Mock()
        mock_proc.returncode = 1
        mock_proc.communicate.return_value = (b'', b'Error: bad scss')
        with mock.patch('esp.themes.controllers.subprocess.Popen', return_value=mock_proc):
            with self.assertRaises(ESPError_Log):
                self.tc.compile_scss('$broken: {;')


class GetVariableDefaultsUnknownThemeTest(TestCase):
    """Tests for get_variable_defaults fallback to barebones on unknown theme."""

    def setUp(self):
        self.tc = ThemeController()

    def test_unknown_theme_falls_back_to_barebones(self):
        """get_variable_defaults with an unknown name must not raise and must return a dict."""
        result = self.tc.get_variable_defaults('__nonexistent_xyz__')
        self.assertIsInstance(result, dict)
        self.assertGreater(len(result), 0)


class EnsureThemeMediaTest(TestCase):
    """Tests for ThemeController.ensure_theme_media()."""

    def setUp(self):
        self.tc = ThemeController()
        self._tmpdir = tempfile.mkdtemp()
        self._orig_media = settings.MEDIA_ROOT
        settings.MEDIA_ROOT = self._tmpdir

    def tearDown(self):
        settings.MEDIA_ROOT = self._orig_media
        shutil.rmtree(self._tmpdir, ignore_errors=True)

    def _write_file(self, rel, content=b'data'):
        path = os.path.join(self._tmpdir, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'wb') as f:
            f.write(content)
        return path

    def test_missing_logo_is_copied_from_default(self):
        """Logo is copied from default_images when it does not exist yet."""
        self._write_file('default_images/theme/logo.png', b'reallogo')
        self.tc.ensure_theme_media()
        dest = os.path.join(self._tmpdir, 'images', 'theme', 'logo.png')
        self.assertTrue(os.path.exists(dest))

    def test_placeholder_logo_is_replaced(self):
        """Placeholder logo (matching MD5) is replaced with the default."""
        import hashlib
        from esp.themes.controllers import PLACEHOLDER_LOGO_MD5
        placeholder = b'placeholder'
        # Write a file whose MD5 matches PLACEHOLDER_LOGO_MD5 by patching the constant
        with mock.patch('esp.themes.controllers.PLACEHOLDER_LOGO_MD5',
                        hashlib.md5(placeholder).hexdigest()):
            self._write_file('images/theme/logo.png', placeholder)
            self._write_file('default_images/theme/logo.png', b'reallogo')
            self.tc.ensure_theme_media()
        dest = os.path.join(self._tmpdir, 'images', 'theme', 'logo.png')
        with open(dest, 'rb') as f:
            self.assertEqual(f.read(), b'reallogo')

    def test_non_placeholder_logo_is_kept(self):
        """An existing logo with a non-placeholder MD5 must not be overwritten."""
        self._write_file('images/theme/logo.png', b'customlogo')
        self._write_file('default_images/theme/logo.png', b'defaultlogo')
        self.tc.ensure_theme_media()
        dest = os.path.join(self._tmpdir, 'images', 'theme', 'logo.png')
        with open(dest, 'rb') as f:
            self.assertEqual(f.read(), b'customlogo')


class RecompileThemeMediaPreservationTest(TestCase):
    """Tests that uploaded logo, header, and extra theme images survive recompile_theme()."""

    def setUp(self):
        self._tmpdir = tempfile.mkdtemp()
        os.makedirs(os.path.join(self._tmpdir, 'styles'), exist_ok=True)
        self._orig_media = settings.MEDIA_ROOT
        settings.MEDIA_ROOT = self._tmpdir
        self._css_file = themes_settings.COMPILED_CSS_FILE
        themes_settings.COMPILED_CSS_FILE = worker_css_file()
        self.tc = ThemeController()

    def tearDown(self):
        Tag.unSetTag('current_theme_name')
        Tag.unSetTag('current_theme_params')
        Tag.unSetTag('current_theme_palette')
        Tag.unSetTag('prev_theme_customization')
        themes_settings.COMPILED_CSS_FILE = self._css_file
        settings.MEDIA_ROOT = self._orig_media
        shutil.rmtree(self._tmpdir, ignore_errors=True)

    def _write_file(self, rel, content):
        path = os.path.join(self._tmpdir, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'wb') as f:
            f.write(content)
        return path

    def _read_file(self, rel):
        with open(os.path.join(self._tmpdir, rel), 'rb') as f:
            return f.read()

    def test_recompile_preserves_custom_logo_and_header_on_barebones(self):
        """barebones ships neither logo.png nor header.png; custom uploads must survive recompile."""
        self._write_file('default_images/theme/logo.png', b'default-logo')
        self._write_file('default_images/theme/header.png', b'default-header')
        self._write_file('images/theme/logo.png', b'custom-logo')
        self._write_file('images/theme/header.png', b'custom-header')
        Tag.setTag('current_theme_name', value='barebones')

        with mock.patch.object(ThemeController, 'compile_css'), \
                mock.patch.object(ThemeController, 'compile_default_css'):
            self.tc.recompile_theme()

        self.assertEqual(self._read_file('images/theme/logo.png'), b'custom-logo')
        self.assertEqual(self._read_file('images/theme/header.png'), b'custom-header')

    def test_recompile_preserves_custom_header_on_circles(self):
        """circles ships logo.png but not header.png; both custom uploads must survive recompile."""
        self._write_file('default_images/theme/logo.png', b'default-logo')
        self._write_file('default_images/theme/header.png', b'default-header')
        self._write_file('images/theme/logo.png', b'custom-logo')
        self._write_file('images/theme/header.png', b'custom-header')
        Tag.setTag('current_theme_name', value='circles')

        with mock.patch.object(ThemeController, 'compile_css'), \
                mock.patch.object(ThemeController, 'compile_default_css'):
            self.tc.recompile_theme()

        self.assertEqual(self._read_file('images/theme/logo.png'), b'custom-logo')
        self.assertEqual(self._read_file('images/theme/header.png'), b'custom-header')

    def test_recompile_preserves_extra_images_in_theme_dir(self):
        """Extra files added to images/theme/ survive recompile_theme()."""
        self._write_file('default_images/theme/logo.png', b'default-logo')
        self._write_file('default_images/theme/header.png', b'default-header')
        self._write_file('images/theme/extra_banner.png', b'extra-image-bytes')
        Tag.setTag('current_theme_name', value='droplets')

        with mock.patch.object(ThemeController, 'compile_css'), \
                mock.patch.object(ThemeController, 'compile_default_css'):
            self.tc.recompile_theme()

        self.assertEqual(self._read_file('images/theme/extra_banner.png'), b'extra-image-bytes')

    def test_clear_theme_for_switch_does_not_keep_extra_images_but_keeps_custom_logo(self):
        """Theme switches (preserve_extra_images=False) keep custom logo/header but drop extra files."""
        self._write_file('default_images/theme/logo.png', b'default-logo')
        self._write_file('images/theme/logo.png', b'custom-logo')
        self._write_file('images/theme/stale_extra.png', b'stale-image')
        Tag.setTag('current_theme_name', value='barebones')

        with mock.patch.object(ThemeController, 'compile_default_css'):
            backup_info = self.tc.clear_theme()
        try:
            backed_up_names = {name for name, _path in backup_info}
            self.assertIn(os.path.join('images', 'theme', 'logo.png'), backed_up_names)
            self.assertNotIn(os.path.join('images', 'theme', 'stale_extra.png'), backed_up_names)
        finally:
            for _name, path in backup_info:
                if os.path.exists(path):
                    os.remove(path)

    def test_default_logo_and_header_not_backed_up(self):
        """Untouched default media are not treated as customizations."""
        self._write_file('default_images/theme/logo.png', b'default-logo')
        self._write_file('default_images/theme/header.png', b'default-header')
        self._write_file('images/theme/logo.png', b'default-logo')
        self._write_file('images/theme/header.png', b'default-header')
        Tag.setTag('current_theme_name', value='barebones')

        self.assertEqual(self.tc.backup_files(self._tmpdir), [])

    def test_recompile_replaces_placeholder_logo(self):
        """A leftover placeholder logo is still replaced with the default on recompile."""
        with open(os.path.join(self.tc.base_dir('circles'), 'images', 'logo.png'), 'rb') as f:
            self._write_file('images/theme/logo.png', f.read())
        self._write_file('default_images/theme/logo.png', b'default-logo')
        Tag.setTag('current_theme_name', value='barebones')

        with mock.patch.object(ThemeController, 'compile_css'), \
                mock.patch.object(ThemeController, 'compile_default_css'):
            self.tc.recompile_theme()

        self.assertEqual(self._read_file('images/theme/logo.png'), b'default-logo')

    def _select_barebones(self, old_theme, logo=None):
        """Switch from old_theme to barebones on the theme selector."""
        self._write_file('default_images/theme/logo.png', b'default-logo')
        os.makedirs(os.path.join(self._tmpdir, 'images', 'theme'), exist_ok=True)
        self._login_admin()
        with mock.patch.object(ThemeController, 'compile_css'), \
                mock.patch.object(ThemeController, 'compile_default_css'), \
                mock.patch.object(ThemeController, 'save_customizations'):
            self.tc.load_theme(old_theme)
            if logo is not None:
                self._write_file('images/theme/logo.png', logo)
            response = self.client.post(reverse('themes_select'), {'action': 'select', 'theme': 'barebones'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.tc.get_current_theme(), 'barebones')

    def test_switch_does_not_keep_logo_shipped_by_old_theme(self):
        """fruitsalad's own logo differs from the default, but is not a customization."""
        self._select_barebones('fruitsalad')
        self.assertEqual(self._read_file('images/theme/logo.png'), b'default-logo')

    def test_switch_to_barebones_keeps_custom_logo(self):
        self._select_barebones('circles', logo=b'custom-logo')
        self.assertEqual(self._read_file('images/theme/logo.png'), b'custom-logo')

    def _login_admin(self):
        admin, _created = ESPUser.objects.get_or_create(username='theme_media_admin')
        admin.set_password('password')
        admin.save()
        admin.makeRole('Administrator')
        self.assertTrue(self.client.login(username=admin.username, password='password'))

    def test_web_recompile_only_overwrites_files_the_user_was_asked_about(self):
        """The confirmation page can't offer files the theme doesn't ship, so they are kept."""
        self._write_file('default_images/theme/logo.png', b'default-logo')
        self._write_file('default_images/theme/header.png', b'default-header')
        self._login_admin()

        for choice, expected_logo in (('keep', b'custom-logo'), ('overwrite', b'default-logo')):
            with self.subTest(choice=choice):
                self._write_file('images/theme/logo.png', b'custom-logo')
                self._write_file('images/theme/header.png', b'custom-header')
                self._write_file('images/theme/extra/banner.png', b'extra-image')
                Tag.setTag('current_theme_name', value='circles')
                differences = self.tc.check_local_modifications('circles')
                self.assertEqual([diff['filename'] for diff in differences], ['images/theme/logo.png'])

                with mock.patch.object(ThemeController, 'compile_css'), \
                        mock.patch.object(ThemeController, 'compile_default_css'):
                    response = self.client.post(reverse('themes_confirm_overwrite'), {
                        'confirm_overwrite': '1',
                        'orig_view': 'recompile',
                        'theme': 'circles',
                        f'overwrite_{differences[0]["filename_hash"]}': choice,
                    })
                self.assertRedirects(response, reverse('themes_landing'), fetch_redirect_response=False)

                self.assertEqual(self._read_file('images/theme/logo.png'), expected_logo)
                self.assertEqual(self._read_file('images/theme/header.png'), b'custom-header')
                self.assertEqual(self._read_file('images/theme/extra/banner.png'), b'extra-image')

    def test_backup_ignores_files_outside_theme_directories(self):
        """keep_files is submitted with the theme setup form, so it can't be trusted."""
        outside = self._write_file('private.txt', b'private')
        self._write_file('images/theme/logo.png', b'custom-logo')

        backup_info = self.tc.backup_files(self._tmpdir, keep_files=[
            outside, 'private.txt', 'images/theme/../../private.txt', 'images/theme/missing.png',
        ])
        self.assertEqual(backup_info, [])
