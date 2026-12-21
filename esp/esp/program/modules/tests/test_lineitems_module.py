"""
Tests for esp.program.modules.handlers.lineitemsmodule
Source: esp/esp/program/modules/handlers/lineitemsmodule.py
"""
from decimal import Decimal
from unittest.mock import MagicMock, patch

from django.contrib.auth.models import Group

from esp.tests.util import CacheFlushTestCase as TestCase
from esp.program.tests import ProgramFrameworkTest
from esp.program.models import Program, ProgramModule
from esp.program.modules.handlers.lineitemsmodule import LineItemsModule
from esp.program.modules.admin_search import AdminSearchEntry
from esp.accounting.models import LineItemOptions, LineItemType, Transfer
from esp.users.models import ESPUser, Permission


def _setup_roles():
    for name in ['Student', 'Teacher', 'Educator',
                 'Guardian', 'Volunteer', 'Administrator']:
        Group.objects.get_or_create(name=name)


class LineItemsModuleAdminSearchTest(TestCase):
    """Tests for get_admin_search_entry classmethod."""

    def test_wrong_view_name_returns_none(self):
        """get_admin_search_entry should return None for non-matching view names."""
        result = LineItemsModule.get_admin_search_entry(
            None, None, "wrongview", None
        )
        self.assertIsNone(result)

    def test_correct_view_name_returns_admin_search_entry(self):
        """get_admin_search_entry should return AdminSearchEntry for 'lineitems'."""
        program = MagicMock()
        program.getUrlBase.return_value = "test/program"
        result = LineItemsModule.get_admin_search_entry(
            program, None, "lineitems", None
        )
        self.assertIsInstance(result, AdminSearchEntry)

    def test_correct_view_name_returns_correct_id(self):
        """get_admin_search_entry should return entry with id 'manage_lineitems'."""
        program = MagicMock()
        program.getUrlBase.return_value = "test/program"
        result = LineItemsModule.get_admin_search_entry(
            program, None, "lineitems", None
        )
        self.assertEqual(result.id, "manage_lineitems")

    def test_correct_view_name_returns_correct_url(self):
        """get_admin_search_entry should return correct management URL."""
        program = MagicMock()
        program.getUrlBase.return_value = "test/program"
        result = LineItemsModule.get_admin_search_entry(
            program, None, "lineitems", None
        )
        self.assertEqual(result.url, "/manage/test/program/lineitems")

    def test_correct_view_name_returns_correct_category(self):
        """get_admin_search_entry should return entry in 'Program Management and Settings' category."""
        program = MagicMock()
        program.getUrlBase.return_value = "test/program"
        result = LineItemsModule.get_admin_search_entry(
            program, None, "lineitems", None
        )
        self.assertEqual(result.category, "Program Management and Settings")

    def test_correct_view_name_returns_correct_keywords(self):
        """get_admin_search_entry should include relevant financial keywords."""
        program = MagicMock()
        program.getUrlBase.return_value = "test/program"
        result = LineItemsModule.get_admin_search_entry(
            program, None, "lineitems", None
        )
        self.assertIn("fees", result.keywords)
        self.assertIn("payments", result.keywords)


class LineItemsModuleIsCompletedTest(TestCase):
    """Tests for isCompleted method."""

    def setUp(self):
        super().setUp()
        _setup_roles()

    def test_is_completed_false_when_no_lineitems(self):
        """isCompleted should return False when no line items exist."""
        module = LineItemsModule()
        mock_program = MagicMock()
        mock_program.lineitemtype_set.exclude.return_value.exists.return_value = False
        with patch.object(LineItemsModule, 'program', mock_program):
            self.assertFalse(module.isCompleted())

    def test_is_completed_true_when_lineitems_exist(self):
        """isCompleted should return True when line items exist."""
        module = LineItemsModule()
        mock_program = MagicMock()
        mock_program.lineitemtype_set.exclude.return_value.exists.return_value = True
        with patch.object(LineItemsModule, 'program', mock_program):
            self.assertTrue(module.isCompleted())

    def test_is_completed_returns_boolean(self):
        """isCompleted should always return a boolean value."""
        module = LineItemsModule()
        mock_program = MagicMock()
        mock_program.lineitemtype_set.exclude.return_value.exists.return_value = False
        with patch.object(LineItemsModule, 'program', mock_program):
            result = module.isCompleted()
            self.assertIsInstance(result, bool)


class LineItemsModuleIsStepTest(TestCase):
    """Tests for isStep method."""

    def setUp(self):
        super().setUp()
        _setup_roles()

    def test_is_step_false_when_no_student_extra_costs_module(self):
        """isStep should return False when program doesn't have StudentExtraCosts."""
        module = LineItemsModule()
        mock_program = MagicMock()
        mock_program.hasModule.return_value = False
        with patch.object(LineItemsModule, 'program', mock_program):
            self.assertFalse(module.isStep())

    def test_is_step_true_when_student_extra_costs_module_exists(self):
        """isStep should return True when program has StudentExtraCosts module."""
        module = LineItemsModule()
        mock_program = MagicMock()
        mock_program.hasModule.return_value = True
        with patch.object(LineItemsModule, 'program', mock_program):
            self.assertTrue(module.isStep())

    def test_is_step_checks_correct_module_name(self):
        """isStep should check for StudentExtraCosts specifically."""
        module = LineItemsModule()
        mock_program = MagicMock()
        mock_program.hasModule.return_value = False
        with patch.object(LineItemsModule, 'program', mock_program):
            module.isStep()
            mock_program.hasModule.assert_called_once_with("StudentExtraCosts")


class LineItemsModulePropertiesTest(TestCase):
    """Tests for module_properties classmethod."""

    def test_module_properties_returns_dict(self):
        """module_properties should return a dictionary."""
        props = LineItemsModule.module_properties()
        self.assertIsInstance(props, dict)

    def test_module_properties_has_required_keys(self):
        """module_properties should contain all required keys."""
        props = LineItemsModule.module_properties()
        self.assertIn("admin_title", props)
        self.assertIn("link_title", props)
        self.assertIn("module_type", props)

    def test_module_properties_is_manage_type(self):
        """LineItemsModule should be a manage-type module."""
        props = LineItemsModule.module_properties()
        self.assertEqual(props["module_type"], "manage")

    def test_module_has_correct_admin_title(self):
        """LineItemsModule should have correct admin title."""
        props = LineItemsModule.module_properties()
        self.assertEqual(props["admin_title"], "Line Items Module")

    def test_setup_title_exists(self):
        """LineItemsModule should have a setup_title defined."""
        self.assertTrue(hasattr(LineItemsModule, 'setup_title'))
        self.assertIsInstance(LineItemsModule.setup_title, str)


class LineItemsModuleViewTest(ProgramFrameworkTest):
    """View-level tests for LineItemsModule using real HTTP requests."""

    def setUp(self):
        modules = [
            ProgramModule.objects.get(handler='LineItemsModule'),
            ProgramModule.objects.get(handler='AdminCore'),
        ]
        super().setUp(modules=modules)

        self.adminUser, created = ESPUser.objects.get_or_create(
            username='lineitemsadmin'
        )
        self.adminUser.set_password('password')
        self.adminUser.makeAdmin()

        self.student = self.students[0]
        self.student.set_password('password')
        self.student.save()

        self.url = '/manage/' + self.program.url + '/lineitems'

    def test_admin_can_access_lineitems_view(self):
        """Admin users should get 200 response from lineitems view."""
        self.client.login(username='lineitemsadmin', password='password')
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)

    def test_non_admin_cannot_access_lineitems_view(self):
        """Non-admin users should not see line items management content."""
        self.client.login(username=self.student.username,password='password')
        response = self.client.get(self.url)
        self.assertNotContains(response, 'Line Items Management', status_code=response.status_code)

    def test_unauthenticated_user_redirected(self):
        """Unauthenticated users should be redirected from lineitems view."""
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)

    def test_lineitems_view_contains_program_in_context(self):
        """Lineitems view should include program in context."""
        self.client.login(username='lineitemsadmin', password='password')
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertIn('prog', response.context)

    def test_get_delete_shows_confirmation(self):
        """GET with op=delete should show delete confirmation page."""
        self.client.login(username='lineitemsadmin', password='password')
        lineitem = LineItemType.objects.create(
            text='Test Item',
            amount_dec=10.00,
            program=self.program,
            required=False,
        )
        response = self.client.get(
            self.url + '?op=delete&id=' + str(lineitem.id)
        )
        self.assertEqual(response.status_code, 200)

    def test_post_delete_removes_lineitem(self):
        """POST with command=reallyremove should delete the line item."""
        self.client.login(username='lineitemsadmin', password='password')
        lineitem = LineItemType.objects.create(
            text='Delete Me',
            amount_dec=5.00,
            program=self.program,
            required=False,
        )
        lineitem_id = lineitem.id
        self.client.post(self.url, {
            'command': 'reallyremove',
            'id': lineitem_id,
        })
        self.assertFalse(
            LineItemType.objects.filter(id=lineitem_id).exists()
        )

    def test_lineitems_view_shows_existing_lineitems(self):
        """Lineitems view should list existing line items in context."""
        self.client.login(username='lineitemsadmin', password='password')
        LineItemType.objects.create(
            text='Visible Item',
            amount_dec=20.00,
            program=self.program,
            required=False,
        )
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertIn('lineitems', response.context)

    def test_get_edit_loads_lineitem_form(self):
        """GET with op=edit should load the line item form with correct instance."""
        self.client.login(username='lineitemsadmin', password='password')
        lineitem = LineItemType.objects.create(
            text='Edit Me',
            amount_dec=15.00,
            program=self.program,
            required=False,
        )
        response = self.client.get(
            self.url + '?op=edit&id=' + str(lineitem.id)
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn('lineitem_form', response.context)
        self.assertIn('lineitem', response.context)
        self.assertEqual(response.context['lineitem'].id, lineitem.id)


class LineItemsModuleProgramScopingTest(ProgramFrameworkTest):
    """An admin of one program cannot view, edit or delete another program's line items (#6374)."""

    def setUp(self):
        modules = [
            ProgramModule.objects.get(handler='LineItemsModule'),
            ProgramModule.objects.get(handler='AdminCore'),
        ]
        super().setUp(modules=modules)

        # Admin of self.program only, through a program-scoped permission
        self.progAdmin, created = ESPUser.objects.get_or_create(username='lineitemsprogadmin')
        self.progAdmin.set_password('password')
        self.progAdmin.save()
        Permission.objects.create(user=self.progAdmin, permission_type='Administer', program=self.program)

        self.other_program = Program.objects.create(
            url='Other/2099_Spring', name='Other Program', grade_min=7, grade_max=12,
        )
        self.assertTrue(self.progAdmin.isAdmin(self.program))
        self.assertFalse(self.progAdmin.isAdmin(self.other_program))

        self.other_item = LineItemType.objects.create(
            text='Other T-shirt', amount_dec=Decimal('12.00'), program=self.other_program,
        )
        self.other_option = LineItemOptions.objects.create(
            lineitem_type=self.other_item, description='Medium',
        )
        self.other_transfer = Transfer.objects.create(
            user=self.students[0], line_item=self.other_item, amount_dec=Decimal('12.00'),
        )

        self.url = '/manage/' + self.program.url + '/lineitems'
        self.assertTrue(self.client.login(username='lineitemsprogadmin', password='password'))

    def _addedit_data(self, **extra):
        data = {
            'command': 'addedit',
            'text': 'Other T-shirt',
            'amount_dec': '12.00',
            'max_quantity': '1',
            'selection_type': 'single',
            'options-TOTAL_FORMS': '0',
            'options-INITIAL_FORMS': '0',
            'options-MIN_NUM_FORMS': '0',
            'options-MAX_NUM_FORMS': '1000',
        }
        data.update(extra)
        return data

    def assertOtherItemUnchanged(self):
        self.other_item.refresh_from_db()
        self.other_option.refresh_from_db()
        self.assertEqual(self.other_item.program, self.other_program)
        self.assertEqual(self.other_item.text, 'Other T-shirt')
        self.assertEqual(self.other_option.lineitem_type, self.other_item)
        self.assertEqual(self.other_option.description, 'Medium')
        self.assertTrue(Transfer.objects.filter(id=self.other_transfer.id).exists())

    def test_edit_other_program_lineitem_rejected(self):
        response = self.client.get(self.url, {'op': 'edit', 'id': self.other_item.id})
        self.assertContains(response, 'Invalid or missing Line Item ID.', status_code=500)
        self.assertNotIn('lineitem', response.context)

    def test_delete_page_other_program_lineitem_rejected(self):
        response = self.client.get(self.url, {'op': 'delete', 'id': self.other_item.id})
        self.assertContains(response, 'Invalid or missing Line Item ID.', status_code=500)
        self.assertNotIn('lineitem', response.context)

    def test_reallyremove_other_program_lineitem_rejected(self):
        response = self.client.post(self.url, {'command': 'reallyremove', 'id': self.other_item.id})
        self.assertContains(response, 'Invalid or missing Line Item ID.', status_code=500)
        self.assertOtherItemUnchanged()

    def test_addedit_other_program_lineitem_rejected(self):
        response = self.client.post(self.url, self._addedit_data(**{
            'id_lineitem': self.other_item.id,
            'text': 'Moved T-shirt',
            'options-TOTAL_FORMS': '1',
            'options-INITIAL_FORMS': '1',
            'options-0-id': self.other_option.id,
            'options-0-description': 'Changed',
        }))
        self.assertContains(response, 'Invalid or missing Line Item ID.', status_code=500)
        self.assertOtherItemUnchanged()
        self.assertFalse(self.program.lineitemtype_set.filter(text='Moved T-shirt').exists())

    def test_add_new_lineitem_cannot_take_other_program_option(self):
        response = self.client.post(self.url, self._addedit_data(**{
            'text': 'New T-shirt',
            'options-TOTAL_FORMS': '1',
            'options-INITIAL_FORMS': '1',
            'options-0-id': self.other_option.id,
            'options-0-description': 'Changed',
        }))
        self.assertEqual(response.status_code, 200)
        self.assertOtherItemUnchanged()
        # The posted id is ignored and the option is saved as a new one
        new_item = self.program.lineitemtype_set.get(text='New T-shirt')
        new_options = list(new_item.lineitemoptions_set.all())
        self.assertEqual(len(new_options), 1)
        self.assertNotEqual(new_options[0].id, self.other_option.id)
        self.assertEqual(new_options[0].description, 'Changed')

    def test_scoped_admin_can_edit_and_delete_own_program_lineitem(self):
        own_item = LineItemType.objects.create(
            text='Own T-shirt', amount_dec=Decimal('10.00'), program=self.program,
        )
        own_option = LineItemOptions.objects.create(lineitem_type=own_item, description='Small')

        response = self.client.get(self.url, {'op': 'edit', 'id': own_item.id})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['lineitem'].id, own_item.id)

        response = self.client.post(self.url, self._addedit_data(**{
            'id_lineitem': own_item.id,
            'text': 'Own T-shirt renamed',
            'options-TOTAL_FORMS': '2',
            'options-INITIAL_FORMS': '1',
            'options-0-id': own_option.id,
            'options-0-description': 'Small fit',
            'options-1-description': 'Large',
        }))
        self.assertEqual(response.status_code, 200)
        own_item.refresh_from_db()
        self.assertEqual(own_item.text, 'Own T-shirt renamed')
        self.assertEqual(own_item.program, self.program)
        self.assertEqual(
            sorted(own_item.lineitemoptions_set.values_list('description', flat=True)),
            ['Large', 'Small fit'],
        )

        response = self.client.get(self.url, {'op': 'delete', 'id': own_item.id})
        self.assertEqual(response.status_code, 200)
        self.client.post(self.url, {'command': 'reallyremove', 'id': own_item.id})
        self.assertFalse(LineItemType.objects.filter(id=own_item.id).exists())
        self.assertOtherItemUnchanged()

    def test_add_new_lineitem_with_options(self):
        response = self.client.post(self.url, self._addedit_data(**{
            'text': 'Lunch',
            'options-TOTAL_FORMS': '2',
            'options-0-description': 'Veg',
            'options-1-description': 'Non-veg',
        }))
        self.assertEqual(response.status_code, 200)
        lunch = self.program.lineitemtype_set.get(text='Lunch')
        self.assertEqual(
            sorted(lunch.lineitemoptions_set.values_list('description', flat=True)),
            ['Non-veg', 'Veg'],
        )
        self.assertOtherItemUnchanged()

    def _make_administered_program(self):
        """Another program with a line item that progAdmin also administers."""
        third_program = Program.objects.create(
            url='Third/2099_Fall', name='Third Program', grade_min=7, grade_max=12,
        )
        third_item = LineItemType.objects.create(
            text='Third T-shirt', amount_dec=Decimal('8.00'), program=third_program,
        )
        LineItemOptions.objects.create(lineitem_type=third_item, description='Small')
        Permission.objects.create(user=self.progAdmin, permission_type='Administer', program=third_program)
        return third_program

    def test_import_choices_only_administered_programs(self):
        third_program = self._make_administered_program()
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        choices = response.context['import_lineitem_form'].fields['program'].queryset
        self.assertIn(third_program, choices)
        self.assertNotIn(self.other_program, choices)
        self.assertNotIn(self.program, choices)

    def test_import_preview_other_program_rejected(self):
        response = self.client.post(self.url + '?op=import', {'program': self.other_program.id})
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('past_program', response.context)
        self.assertIn('program', response.context['import_lineitem_form'].errors)
        self.assertNotContains(response, 'Other T-shirt')

    def test_reallyimport_other_program_rejected(self):
        response = self.client.post(self.url, {'command': 'reallyimport', 'program': self.other_program.id})
        self.assertContains(response, 'Invalid or missing Program ID.', status_code=500)
        self.assertFalse(self.program.lineitemtype_set.filter(text='Other T-shirt').exists())
        self.assertOtherItemUnchanged()

    def test_import_from_administered_program(self):
        third_program = self._make_administered_program()
        response = self.client.post(self.url + '?op=import', {'program': third_program.id})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['past_program'], third_program)
        self.assertContains(response, 'Third T-shirt')

        response = self.client.post(self.url, {'command': 'reallyimport', 'program': third_program.id})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(self.program.lineitemtype_set.filter(text='Third T-shirt').exists())
        self.assertEqual(third_program.lineitemtype_set.count(), 1)

    def test_global_admin_can_import_from_any_program(self):
        global_admin, created = ESPUser.objects.get_or_create(username='lineitemsglobaladmin')
        global_admin.set_password('password')
        global_admin.makeAdmin()
        self.assertTrue(self.client.login(username='lineitemsglobaladmin', password='password'))

        response = self.client.get(self.url)
        self.assertIn(self.other_program, response.context['import_lineitem_form'].fields['program'].queryset)

        self.client.post(self.url, {'command': 'reallyimport', 'program': self.other_program.id})
        self.assertTrue(self.program.lineitemtype_set.filter(text='Other T-shirt').exists())
        self.assertOtherItemUnchanged()
