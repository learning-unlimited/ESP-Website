import os

from django.conf import settings
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

from esp.seltests.util import SeleniumTestCase, try_normal_login
from esp.tagdict.models import Tag
from esp.themes import settings as themes_settings
from esp.themes.controllers import ThemeController
from esp.themes.tests import worker_css_file
from esp.users.models import ESPUser


class ThemeEditorContrastWarningTest(SeleniumTestCase):
    """The theme editor warns about text colours below the WCAG AA contrast minimum."""

    PASSWORD = 'password'

    def setUp(self):
        super().setUp()
        self._css_file = themes_settings.COMPILED_CSS_FILE
        themes_settings.COMPILED_CSS_FILE = worker_css_file()
        self.addCleanup(self.restore_css_file)
        Tag.unSetTag('bootswatch_theme')
        self.tc = ThemeController()
        self.tc.load_theme('droplets')
        self.admin, _ = ESPUser.objects.get_or_create(username='contrast_admin')
        self.admin.set_password(self.PASSWORD)
        self.admin.save()
        self.admin.makeAdmin()
        self.selenium.get(self.live_server_url + '/')
        try_normal_login(self.selenium, self.live_server_url, self.admin.username, self.PASSWORD)
        self.selenium.get(self.live_server_url + '/themes/customize/')
        WebDriverWait(self.selenium, 10).until(
            EC.presence_of_element_located((By.ID, 'contrast-summary'))
        )

    def restore_css_file(self):
        css_filename = os.path.join(settings.MEDIA_ROOT, 'styles', themes_settings.COMPILED_CSS_FILE)
        themes_settings.COMPILED_CSS_FILE = self._css_file
        if os.path.exists(css_filename):
            os.remove(css_filename)

    def set_color(self, name, value):
        self.selenium.execute_script(
            "var $i = $j('#theme_editor_accordion input.color[name=\"' + arguments[0] + '\"]');"
            "$i.spectrum('set', arguments[1]); $i.trigger('move.spectrum');",
            name, value,
        )

    def warning_for(self, name):
        return self.selenium.execute_script(
            "return $j('#theme_editor_accordion input.color[name=\"' + arguments[0] + '\"]')"
            ".closest('.controls').find('.contrast-warning').text();",
            name,
        )

    def test_contrast_ratio_matches_server(self):
        ratio = self.selenium.execute_script("return contrastRatio('#777777', '#ffffff');")
        self.assertAlmostEqual(ratio, ThemeController._contrast_ratio('#777777', '#ffffff'), places=6)

    def test_low_contrast_text_warns_until_reset(self):
        self.assertEqual(self.warning_for('textColor'), '')
        self.set_color('textColor', '#eeeeee')
        self.assertIn('1.1:1', self.warning_for('textColor'))
        summary = self.selenium.execute_script(
            "return $j('#contrast-summary').prop('hidden') ? '' : $j('#contrast-summary').text();"
        )
        self.assertIn('Text on Content Background', summary)
        #   Each summary item opens the field's section.
        section = self.selenium.execute_script(
            "return $j('#theme_editor_accordion input.color[name=textColor]').closest('.collapse')[0];"
        )
        self.assertNotIn('show', section.get_attribute('class'))
        self.selenium.find_element(By.CSS_SELECTOR, '#contrast-summary li a').click()
        WebDriverWait(self.selenium, 10).until(lambda d: 'show' in section.get_attribute('class'))
        self.selenium.execute_script(
            "$j('#theme_editor_accordion input.color[name=textColor]').siblings('.reset-color').click();"
        )
        self.assertEqual(self.warning_for('textColor'), '')

    def test_bootswatch_button_label_following_its_background_is_not_checked(self):
        bootswatch_themes = self.tc.get_bootswatch_themes()
        if 'darkly' not in bootswatch_themes:
            self.skipTest('Bootswatch 5 npm package not installed')
        self.selenium.execute_script("$j('#bootswatch-theme-select').val('darkly').trigger('change');")
        self.set_color('btnBackground', '#ffffff')
        self.assertEqual(self.warning_for('btnLinkColor'), '')
        self.set_color('btnLinkColor', '#eeeeee')
        self.assertIn('below the WCAG AA minimum', self.warning_for('btnLinkColor'))

    def test_navbar_highlight_checked_only_where_drawn(self):
        self.set_color('navbarInverseBackgroundHighlight', '#ffffff')
        self.set_color('navbarInverseLinkColorHover', '#eeeeee')
        self.assertIn('below the WCAG AA minimum', self.warning_for('navbarInverseLinkColorHover'))
        if 'darkly' not in self.tc.get_bootswatch_themes():
            self.skipTest('Bootswatch 5 npm package not installed')
        #   Under Bootswatch the highlight is only drawn once edited; until then hovered
        #   items sit on the navbar itself.
        self.selenium.execute_script("$j('#bootswatch-theme-select').val('darkly').trigger('change');")
        self.set_color('navbarInverseLinkColorHover', '#eeeeee')
        self.assertEqual(self.warning_for('navbarInverseLinkColorHover'), '')
        self.set_color('navbarInverseBackground', '#ffffff')
        self.assertIn('Contrast with Background', self.warning_for('navbarInverseLinkColorHover'))
        self.set_color('navbarInverseBackgroundHighlight', '#ffffff')
        self.set_color('navbarInverseLinkColor', '#eeeeee')
        self.assertIn('Contrast with Highlight', self.warning_for('navbarInverseLinkColor'))

    def test_bigpicture_navbar_text_on_highlight_only_without_bootswatch(self):
        self.tc.clear_theme()
        self.tc.load_theme('bigpicture')
        self.selenium.get(self.live_server_url + '/themes/customize/')
        WebDriverWait(self.selenium, 10).until(
            EC.presence_of_element_located((By.ID, 'contrast-summary'))
        )
        self.set_color('navbarBackground', '#000000')
        self.set_color('navbarBackgroundHighlight', '#ffffff')
        self.set_color('navbarText', '#eeeeee')
        self.assertIn('Contrast with Highlight', self.warning_for('navbarText'))
        if 'darkly' not in self.tc.get_bootswatch_themes():
            self.skipTest('Bootswatch 5 npm package not installed')
        #   Under Bootswatch the highlighted buttons are labelled with color-contrast($primary).
        self.selenium.execute_script("$j('#bootswatch-theme-select').val('darkly').trigger('change');")
        self.set_color('navbarBackground', '#000000')
        self.set_color('navbarBackgroundHighlight', '#ffffff')
        self.set_color('navbarText', '#eeeeee')
        self.assertEqual(self.warning_for('navbarText'), '')

    def test_barebones_navbar_and_sidebar_pairs(self):
        self.tc.clear_theme()
        self.tc.load_theme('barebones')
        self.selenium.get(self.live_server_url + '/themes/customize/')
        WebDriverWait(self.selenium, 10).until(
            EC.presence_of_element_located((By.ID, 'contrast-summary'))
        )
        self.set_color('navbarLinkColor', '#eeeeee')
        self.assertIn('Contrast with Background is', self.warning_for('navbarLinkColor'))
        #   The highlight is only checked once edited.
        self.assertNotIn('Highlight', self.warning_for('navbarLinkColor'))
        self.set_color('navbarBackgroundHighlight', '#ffffff')
        self.assertIn('Contrast with Highlight', self.warning_for('navbarLinkColor'))
        #   With the link colour unedited, hovered links take the hover colour.
        self.set_color('sidebarHover', '#0077aa')
        self.assertIn('Contrast with Hover Link Background is', self.warning_for('sidebarLinkHover'))
        self.set_color('sidebarHover', '#ffffff')
        self.set_color('sidebarLink', '#fefefe')
        self.assertIn('Contrast with Background is', self.warning_for('sidebarLink'))
        #   An edited link colour holds on hover, so the unedited hover colour isn't checked.
        self.set_color('sidebarHover', '#000000')
        self.assertEqual(self.warning_for('sidebarLinkHover'), '')
        self.set_color('sidebarLink', '#111111')
        self.assertIn('Contrast with Hover Link Background is', self.warning_for('sidebarLink'))
        self.set_color('sidebarLink', '#fefefe')
        self.set_color('sidebarHover', '#ffffff')
        #   Hovered links sit on the sidebar until the hover background is edited.
        self.set_color('sidebarBackground', '#000000')
        self.set_color('sidebarLinkHover', '#111111')
        self.assertIn('Contrast with Background is', self.warning_for('sidebarLinkHover'))
        self.set_color('sidebarHover', '#eeeeee')
        self.assertEqual(self.warning_for('sidebarLinkHover'), '')
        self.set_color('sidebarLinkHover', '#ffffff')
        self.assertIn('Contrast with Hover Link Background is', self.warning_for('sidebarLinkHover'))
        #   Likewise the current page's link until the active background is edited, once its
        #   own colour is edited.
        self.set_color('sidebarBackground', '#0088cc')
        self.assertEqual(self.warning_for('sidebarActive'), '')
        self.set_color('sidebarBackground', '#000000')
        #   An edited active background then sits behind the link colours.
        self.set_color('sidebarActiveBackground', '#fefefe')
        self.assertIn('Contrast with Active Background is', self.warning_for('sidebarLinkHover'))
        self.set_color('sidebarActiveBackground', '#ffffff')
        self.assertNotIn('Active Background', self.warning_for('sidebarLinkHover'))
        self.set_color('sidebarActive', '#111111')
        self.assertIn('Contrast with Background is', self.warning_for('sidebarActive'))
        self.set_color('sidebarBackground', '#ffffff')
        self.set_color('sidebarHover', '#000000')
        self.assertIn('Contrast with Hover Link Background is', self.warning_for('sidebarActive'))
        self.set_color('sidebarActiveBackground', '#eeeeee')
        self.assertEqual(self.warning_for('sidebarActive'), '')
