import json
import datetime
import tempfile
from django.test import SimpleTestCase, override_settings
from esp.utils.widgets import (
    ClassAttrMergingSelect, NullCheckboxSelect, DummyWidget,
    BlankSelectWidget, NullRadioSelect, ContactFieldsWidget,
    DateTimeWidget, DateWidget, SplitDateWidget, NavStructureWidget,
    NavStructureWidgetWithIcons, bootstrap_icons
)

class UtilsWidgetsTests(SimpleTestCase):

    def test_class_attr_merging_select(self):
        """Test that extra 'class' attributes are merged, not overwritten."""
        widget = ClassAttrMergingSelect()
        base_attrs = {'class': 'base-class', 'id': 'my-id'}
        extra_attrs = {'class': 'extra-class', 'name': 'test-name'}

        merged = widget.build_attrs(base_attrs, extra_attrs)

        self.assertEqual(merged['class'], 'base-class extra-class')
        self.assertEqual(merged['id'], 'my-id')
        self.assertEqual(merged['name'], 'test-name')

    def test_null_checkbox_select_logic(self):
        """Test that 'on', 'true', and 'false' strings are parsed to booleans."""
        widget = NullCheckboxSelect()

        self.assertTrue(widget.value_from_datadict({'my_field': 'on'}, {}, 'my_field'))
        self.assertTrue(widget.value_from_datadict({'my_field': 'true'}, {}, 'my_field'))
        self.assertFalse(widget.value_from_datadict({'my_field': 'false'}, {}, 'my_field'))
        self.assertFalse(widget.value_from_datadict({}, {}, 'my_field'))

    def test_dummy_widget(self):
        """Test that DummyWidget always returns True for data."""
        widget = DummyWidget()
        self.assertTrue(widget.value_from_datadict({'random_key': 'data'}, {}, 'random_key'))

    def test_blank_select_widget_init(self):
        """Test that BlankSelectWidget initializes with correct blank choices."""
        widget = BlankSelectWidget(blank_choice=('empty_val', 'Empty Label'))
        self.assertEqual(widget.blank_value, 'empty_val')
        self.assertEqual(widget.blank_label, 'Empty Label')

        default_widget = BlankSelectWidget()
        self.assertEqual(default_widget.blank_value, '')
        self.assertEqual(default_widget.blank_label, '')

    def test_null_radio_select_init(self):
        """Test that NullRadioSelect forces choices to Yes/No booleans."""
        widget = NullRadioSelect()
        self.assertEqual(list(widget.choices), [(True, 'Yes'), (False, 'No')])

    def test_contact_fields_widget_datadict(self):
        """Test JSON parsing in ContactFieldsWidget with multiple entries."""
        widget = ContactFieldsWidget()
        test_data_list = [
            {"icon": "envelope", "link": "/contact", "text": "email us"},
            {"icon": "phone", "link": "/call", "text": "call us"}
        ]
        test_json = json.dumps(test_data_list)
        test_data = {'contact_data': test_json}

        result = widget.value_from_datadict(test_data, {}, 'contact_data')

        # Verify the structure matches what was dumped
        self.assertEqual(len(result), 2)
        self.assertEqual(result[0]["icon"], "envelope")
        self.assertEqual(result[1]["icon"], "phone")
        self.assertEqual(result, test_data_list)

    def test_datetime_widget_parsing(self):
        """Test parsing of date strings into datetime objects."""
        widget = DateTimeWidget()
        data = {'event_date': '2026-03-27 09:00:00'}
        value = widget.value_from_datadict(data, {}, 'event_date')
        self.assertIsNotNone(value)

    def test_date_widget_parsing(self):
        """Test that DateWidget parses date-only strings (Django 5 dropped
        date-only formats from DATETIME_INPUT_FORMATS)."""
        widget = DateWidget()
        value = widget.value_from_datadict({'d': '03/27/2026'}, {}, 'd')
        self.assertEqual(value, datetime.date(2026, 3, 27))
        value = widget.value_from_datadict({'d': '2026-03-27'}, {}, 'd')
        self.assertEqual(value, datetime.date(2026, 3, 27))
        self.assertIsNone(widget.value_from_datadict({'d': 'not a date'}, {}, 'd'))
        self.assertIsNone(widget.value_from_datadict({}, {}, 'd'))

    def test_split_date_logic(self):
        """Test breaking a date into [Month, Day, Year]."""
        widget = SplitDateWidget()
        test_date = datetime.date(2026, 3, 27)
        self.assertEqual(widget.decompress(test_date), [3, 27, 2026])

    def test_link_widgets_set_input_values_with_val(self):
        """Saved text goes in with .val(), so an apostrophe (e.g. "Parents' night") isn't cut off."""
        for widget in (ContactFieldsWidget(), NavStructureWidget()):
            with self.subTest(widget=type(widget).__name__):
                html = widget.render('links', [{'text': "Parents' night", 'link': '/p', 'header': 'H',
                                                'header_link': '/h', 'links': []}], attrs={})
                self.assertNotIn("value='\" +", html)
                self.assertIn('.val(data.text)', html)

    def test_nav_structure_json(self):
        """Test JSON encoding/decoding for navigation structures."""
        widget = NavStructureWidget()
        test_data = [{"header": "Home", "links": []}]
        result = widget.value_from_datadict({'nav': json.dumps(test_data)}, {}, 'nav')
        self.assertEqual(result[0]['header'], "Home")

    def test_bootstrap_icons_reads_installed_package(self):
        """The icon list comes from the Bootstrap Icons package the themes render."""
        icons = bootstrap_icons()
        self.assertIn('house', icons)
        self.assertIn('envelope', icons)
        self.assertIsInstance(icons['house'], int)

    def test_bootstrap_icons_missing_package_returns_empty(self):
        """A host without the npm package gets an empty list rather than an error."""
        with override_settings(MEDIA_ROOT=tempfile.mkdtemp()):
            with self.assertLogs('esp.utils.widgets', level='WARNING'):
                self.assertEqual(bootstrap_icons(), {})

    def test_nav_structure_with_icons_offers_bootstrap_icons(self):
        """The menu editor's picker lists Bootstrap Icons names, not Glyphicons."""
        html = NavStructureWidgetWithIcons().render('nav', [], attrs={'id': 'id_nav'})
        self.assertIn('var nav_icons = ', html)
        self.assertIn('["house", %d]' % bootstrap_icons()['house'], html)
        self.assertNotIn('Glyphicons Halflings', html)
