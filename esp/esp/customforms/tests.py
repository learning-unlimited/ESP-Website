__author__    = "Individual contributors (see AUTHORS file)"
__date__      = "$DATE$"
__rev__       = "$REV$"
__license__   = "AGPL v.3"
__copyright__ = """
This file is part of the ESP Web Site
Copyright (c) 2014 by the individual contributors
  (see AUTHORS file)

The ESP Web Site is free software; you can redistribute it and/or
modify it under the terms of the GNU Affero General Public License
as published by the Free Software Foundation; either version 3
of the License, or (at your option) any later version.

This program is distributed in the hope that it will be useful,
but WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
GNU Affero General Public License for more details.

You should have received a copy of the GNU Affero General Public
License along with this program; if not, write to the Free Software
Foundation, Inc., 51 Franklin Street, Fifth Floor, Boston, MA 02110-1301, USA.

Contact information:
MIT Educational Studies Program
  84 Massachusetts Ave W20-467, Cambridge, MA 02139
  Phone: 617-253-4882
  Email: esp-webmasters@mit.edu
Learning Unlimited, Inc.
  527 Franklin St, Cambridge, MA 02139
  Phone: 617-379-0178
  Email: web-team@learningu.org
"""

import json
from importlib import import_module
import threading
import time
from unittest.mock import patch

import psycopg2
from django.db import connection, transaction
from django.db.utils import IntegrityError, OperationalError
from django.test import RequestFactory, TransactionTestCase, override_settings

from esp.customforms.models import Form, Field, Page, Section, Attribute
from esp.customforms.DynamicModel import (
    DynamicModelHandler, PG_LOCK_NOT_AVAILABLE, lock_timeout, schema_lock)
from esp.customforms.DynamicForm import FormHandler
from esp.customforms.views import hasPerm
from esp.middleware import ESPError
from esp.middleware.esperrormiddleware import ESPError_NoLog
from esp.program.models import RegistrationProfile
from esp.users.models import ESPUser, AnonymousESPUser, ContactInfo, TeacherInfo
from esp.tests.util import CacheFlushTestCase as TestCase

class CustomFormsTest(TestCase):
    """ Tests for the backend views/models provided by the custom forms app. """

    def setUp(self):
        """ Create a test non-admin account and a test admin account. """

        new_admin, created = ESPUser.objects.get_or_create(username='forms_admin')
        new_admin.set_password('password')
        new_admin.save()
        new_admin.makeRole('Administrator')
        self.admin = new_admin

        new_student, created = ESPUser.objects.get_or_create(username='forms_student')
        new_student.set_password('password')
        new_student.save()
        new_student.makeRole('Student')
        self.student = new_student

    def tearDown(self):
        for form in Form.objects.all():
            dmh = DynamicModelHandler(form)
            dmh.purgeDynModel()

    def testAuthentication(self):
        """ Make sure custom forms pages send anonymous users to log in, refuse
            unprivileged users, and are viewable to admins. """

        urls = ['/customforms/', '/customforms/create/']
        builder_urls = urls + [
            '/customforms/submit/', '/customforms/modify/', '/customforms/getData/',
            '/customforms/metadata/', '/customforms/getperms/', '/customforms/getlinks/',
            '/customforms/getmodules/', '/customforms/builddata/', '/customforms/exceldata/1/',
            '/customforms/bulkdownloadfiles/',
        ]

        self.client.logout()
        for url in builder_urls:
            response = self.client.get(url)
            self.assertRedirects(response, f'/accounts/login/?next={url}')

        # Logged-in users without access get an error, not a redirect back to the login page
        self.client.login(username=self.student.username, password='password')
        for url in builder_urls:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 403)
                self.assertContains(response, 'Only teachers and administrators can use custom forms.', status_code=403)

        self.client.login(username=self.admin.username, password='password')
        for url in urls:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)

        self.client.logout()

    def map_form_value(self, val):
        """ Converts POSTed form values to Python values.
            Within the scope of this test case, only needs to handle
            checkbox conversion to Boolean. """

        if val == 'on':
            return True
        else:
            return val

    def testForms(self):
        """ Test the basic processes of the custom forms app.
            All in a single test function to preserve state.    """

        self.client.login(username=self.admin.username, password='password')

        #   - Make sure you can get /customforms/create/
        response = self.client.get("/customforms/create/")
        self.assertEqual(response.status_code, 200)

        #   - Submit an example form
        #     (Note that this bypasses a *lot* of front-end stuff, that will
        #      need separate tests.)
        form_data = {
            'title': 'Test Form',
            'perms': '',
            'link_id': -1,
            'success_url': '/formsuccess.html',
            'success_message': 'Thank you!',
            'anonymous': False,
            'pages': [{
                'parent_id': -1,
                'sections': [{
                    'fields': [
                        {'data': {'field_type': 'textField', 'question_text': 'ShortText', 'seq': 0, 'required': True, 'parent_id': -1, 'attrs':{'correct_answer': 'Smart', 'charlimits': '0,100'}, 'help_text': 'Instructions'}},
                        {'data': {'field_type': 'phone', 'question_text': 'Your phone no.', 'seq': 1, 'required': True, 'parent_id': -1, 'attrs': {}, 'help_text': ''}},
                        {'data': {'field_type': 'gender', 'question_text': 'Your gender', 'seq': 2, 'required': True, 'parent_id': -1, 'attrs': {}, 'help_text': ''}},
                        {'data': {'field_type': 'radio', 'question_text': 'Choose an option', 'seq': 3, 'required': True, 'parent_id': -1, 'attrs': {'correct_answer': '1', 'options': 'A|B|C|'}, 'help_text': ''}},
                        {'data': {'field_type': 'boolean', 'question_text': 'True/false', 'seq': 4, 'required': True, 'parent_id': -1, 'attrs': {}, 'help_text':''}},
                        {'data': {'field_type': 'textField', 'question_text': 'NonRequired', 'seq': 5, 'required': False, 'parent_id': -1, 'attrs': {'correct_answer': '', 'charlimits': ','}, 'help_text': ''}}
                    ],
                'data': {'help_text': '', 'question_text': '', 'seq': 0}
                }],
                'seq': 0
            }],
            'link_type': '-1',
            'desc': 'Test'
        }

        response = self.client.post("/customforms/submit/", json.dumps(form_data), content_type='application/json', HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(str(response.content, encoding='UTF-8'), "OK")

        #   - Make sure the form and its fields exist and match what was specified
        forms = Form.objects.filter(title='Test Form')
        self.assertTrue(forms.exists())
        form = forms[0]
        fields = form.field_set.all()
        field_id_map = {}
        for target_field in form_data['pages'][0]['sections'][0]['fields']:
            stored_field = fields.get(label=target_field['data']['question_text'])
            field_id_map[target_field['data']['question_text']] = stored_field.id
            self.assertEqual(target_field['data']['field_type'], stored_field.field_type)
            self.assertEqual(target_field['data']['help_text'], stored_field.help_text)
            self.assertEqual(target_field['data']['seq'], stored_field.seq)
            self.assertEqual((target_field['data']['required']), stored_field.required)

        #   - Make sure you can view the form as a student
        self.client.login(username=self.student.username, password='password')
        response = self.client.get(f"/customforms/view/{form.id}/")
        self.assertEqual(response.status_code, 200)

        #   - Build an initial set of responses
        responses_initial = {}
        responses_initial[f'question_{field_id_map["ShortText"]}'] = 'Dumb'
        responses_initial[f'question_{field_id_map["Your phone no."]}'] = '(201) 426-5797'
        responses_initial[f'question_{field_id_map["Your gender"]}'] = 'F'
        responses_initial[f'question_{field_id_map["Choose an option"]}'] = 'A'
        responses_initial[f'question_{field_id_map["True/false"]}'] = 'on'
        responses_initial[f'question_{field_id_map["NonRequired"]}'] = 'test'

        #   - Make sure validation catches incorrect response
        #     (for the question with a correct answer)
        post_dict = {'combo_form-current_step': '0'}
        post_dict.update(responses_initial)
        response = self.client.post(f"/customforms/view/{form.id}/", post_dict)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Incorrect answer')
        responses_corrected = responses_initial.copy()
        responses_corrected['question_%d' % field_id_map['ShortText']] = 'Smart'
        responses_corrected['question_%d' % field_id_map['Choose an option']] = 'B'
        post_dict.update(responses_corrected)
        response = self.client.post(f"/customforms/view/{form.id}/", post_dict)
        self.assertRedirects(response, f"/customforms/success/{form.id}/")
        response = self.client.get(f"/customforms/success/{form.id}/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, form_data['success_message'])

        #   - Make sure the form response is saved correctly
        dmh = DynamicModelHandler(form)
        model = dmh.createDynModel()
        form_responses = model.objects.filter(user=self.student)
        self.assertEqual(form_responses.count(), 1)
        form_response = form_responses[0]
        for key in responses_corrected:
            self.assertEqual(self.map_form_value(responses_corrected[key]), getattr(form_response, key))

        #   - Make sure the response can be viewed by an admin and is correct
        self.client.login(username=self.admin.username, password='password')
        response = self.client.get("/customforms/getData/", {'form_id': form.id}, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 200)
        response_data = json.loads(response.content.decode('UTF-8'))
        self.assertTrue('answers' in list(response_data.keys()))
        self.assertEqual(len(response_data['answers']), 1)
        indiv_response = response_data['answers'][0]
        self.assertEqual(int(indiv_response['user_id']), self.student.id)
        for field_spec in indiv_response:
            if field_spec in ['user_id', 'user_display', 'user_email', 'username', 'id']:
                continue
            self.assertEqual(self.map_form_value(responses_corrected[field_spec]), indiv_response[field_spec])
        self.assertTrue('questions' in response_data)
        self.assertEqual(len(response_data['questions']), len(responses_initial) + 4)   #   provided fields plus user_id, user_display, user_email, username
        for entry in response_data['questions']:
            if entry[0] in ['user_id', 'user_display', 'user_email', 'username']:
                continue
            self.assertTrue(entry[0] in responses_corrected)
    def test_comboform_done_transaction_rollback(self):
        """ Test that a linked model creation failure rolls back the entire transaction. """
        from unittest.mock import patch
        from django.apps import apps
        from esp.users.models import ContactInfo
        import json

        self.client.login(username=self.admin.username, password='password')

        form_data = {
            'title': 'Test Rollback Form',
            'perms': '',
            'link_id': -1,
            'success_url': '/formsuccess.html',
            'success_message': 'Thank you!',
            'anonymous': False,
            'pages': [{
                'parent_id': -1,
                'sections': [{
                    'fields': [
                        {'data': {'field_type': 'ContactInfo_e_mail', 'question_text': 'Your Email', 'seq': 0, 'required': True, 'parent_id': -1, 'attrs':{}, 'help_text': ''}},
                        {'data': {'field_type': 'TeacherInfo_bio', 'question_text': 'Your Bio', 'seq': 1, 'required': True, 'parent_id': -1, 'attrs':{}, 'help_text': ''}},
                    ],
                'data': {'help_text': '', 'question_text': '', 'seq': 0}
                }],
                'seq': 0
            }],
            'link_type': '-1',
            'desc': 'Test'
        }

        response = self.client.post("/customforms/submit/", json.dumps(form_data), content_type='application/json', HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 200)

        forms = Form.objects.filter(title='Test Rollback Form')
        self.assertTrue(forms.exists())
        form = forms[0]
        fields = form.field_set.all()
        email_field = fields.get(label='Your Email')
        bio_field = fields.get(label='Your Bio')

        # Pre-create contact info for student so cf_link_instance finds it
        contact = ContactInfo.objects.create(
            user=self.student,
            first_name='Test',
            last_name='Student',
            e_mail='original@example.com'
        )

        fh = FormHandler(form=form, request=None)
        form_class = fh._getFormList()[0]
        bound_form = form_class(data={
            f'question_{email_field.id}': 'updated@example.com',
            f'question_{bio_field.id}': 'Some bio'
        })
        self.assertTrue(bound_form.is_valid())

        from django.test import RequestFactory
        from esp.customforms.DynamicForm import ComboForm
        rf = RequestFactory()
        request = rf.post(f"/customforms/view/{form.id}/")
        request.user = self.student

        wizard = ComboForm()
        wizard.form = form
        wizard.curr_request = request
        wizard.form_handler = FormHandler(form=form, request=request, user=self.student)

        from esp.customforms.linkfields import cf_cache
        AppsTeacherInfo = apps.get_model('users', 'TeacherInfo')
        TeacherInfo = cf_cache.modelForLinkField('TeacherInfo_bio') or AppsTeacherInfo
        TeacherInfo.objects.filter(user=self.student).delete()
        AppsTeacherInfo.objects.filter(user=self.student).delete()

        with patch.object(TeacherInfo.objects, 'create', side_effect=Exception("Simulated DB failure")), \
             patch.object(AppsTeacherInfo.objects, 'create', side_effect=Exception("Simulated DB failure")), \
             patch.object(TeacherInfo, 'save', side_effect=Exception("Simulated DB failure")), \
             patch.object(AppsTeacherInfo, 'save', side_effect=Exception("Simulated DB failure")):
            with self.assertRaises(Exception) as cm:
                wizard.done([bound_form])
            self.assertEqual(str(cm.exception), "Simulated DB failure")

        # Verify that ContactInfo was rolled back and not updated
        contact.refresh_from_db()
        self.assertEqual(contact.e_mail, 'original@example.com', "ContactInfo change was not rolled back!")
        self.assertEqual(ContactInfo.objects.filter(user=self.student).count(), 1)



class LandingViewTest(TestCase):
    """Tests for the landing() view admin vs teacher form visibility."""

    def setUp(self):
        self.admin, _ = ESPUser.objects.get_or_create(username='landing_admin')
        self.admin.set_password('password')
        self.admin.save()
        self.admin.makeRole('Administrator')

        self.teacher, _ = ESPUser.objects.get_or_create(username='landing_teacher')
        self.teacher.set_password('password')
        self.teacher.save()
        self.teacher.makeRole('Teacher')

        self.student, _ = ESPUser.objects.get_or_create(username='landing_student')
        self.student.set_password('password')
        self.student.save()
        self.student.makeRole('Student')

        self.admin_form = Form.objects.create(
            title='Admin Form', description='Test', created_by=self.admin,
            link_type='-1', link_id=-1, anonymous=False, perms='',
            success_message='OK', success_url='/'
        )
        self.teacher_form = Form.objects.create(
            title='Teacher Form', description='Test', created_by=self.teacher,
            link_type='-1', link_id=-1, anonymous=False, perms='',
            success_message='OK', success_url='/'
        )

    def tearDown(self):
        for form in Form.objects.all():
            dmh = DynamicModelHandler(form)
            dmh.purgeDynModel()

    def test_admin_sees_all_forms(self):
        """Admin should see all forms regardless of creator."""
        self.client.login(username='landing_admin', password='password')
        response = self.client.get('/customforms/')
        self.assertEqual(response.status_code, 200)
        form_ids = [f.id for f in response.context['form_list']]
        self.assertIn(self.admin_form.id, form_ids)
        self.assertIn(self.teacher_form.id, form_ids)

    def test_teacher_sees_only_own_forms(self):
        """Teacher should only see forms they created."""
        self.client.login(username='landing_teacher', password='password')
        response = self.client.get('/customforms/')
        self.assertEqual(response.status_code, 200)
        form_ids = [f.id for f in response.context['form_list']]
        self.assertIn(self.teacher_form.id, form_ids)
        self.assertNotIn(self.admin_form.id, form_ids)

    def test_student_cannot_access(self):
        """Student should be refused (no teacher/admin/morphed role)."""
        self.client.login(username='landing_student', password='password')
        response = self.client.get('/customforms/')
        self.assertEqual(response.status_code, 403)

    def test_unauthenticated_redirected(self):
        """Unauthenticated user should be redirected to login."""
        self.client.logout()
        response = self.client.get('/customforms/')
        self.assertRedirects(response, '/accounts/login/?next=/customforms/')


class HasPermTest(TestCase):
    """Tests for hasPerm() access control logic."""

    def setUp(self):
        self.user, _ = ESPUser.objects.get_or_create(username='perm_user')
        self.user.set_password('password')
        self.user.save()
        self.anon_user = AnonymousESPUser()

    def tearDown(self):
        for form in Form.objects.all():
            dmh = DynamicModelHandler(form)
            dmh.purgeDynModel()

    def test_anon_user_non_anon_form_denied(self):
        """Anonymous user should be denied access to non-anonymous form."""
        form = Form.objects.create(
            title='Test Form', created_by=self.user,
            anonymous=False, perms='',
            success_message='OK', success_url='/'
        )
        allowed, msg = hasPerm(self.anon_user, form)
        self.assertFalse(allowed)
        self.assertEqual(msg, "You need to be logged in to view this form.")

    def test_anon_user_anon_form_no_perms_allowed(self):
        """Anonymous user should be allowed if form is anonymous and has no perms."""
        form = Form.objects.create(
            title='Test Form', created_by=self.user,
            anonymous=True, perms='',
            success_message='OK', success_url='/'
        )
        allowed, msg = hasPerm(self.anon_user, form)
        self.assertTrue(allowed)
        self.assertEqual(msg, "")

    def test_authenticated_no_perms_allowed(self):
        """Authenticated user should be allowed if form has no perms."""
        form = Form.objects.create(
            title='Test Form', created_by=self.user,
            anonymous=False, perms='',
            success_message='OK', success_url='/'
        )
        allowed, msg = hasPerm(self.user, form)
        self.assertTrue(allowed)
        self.assertEqual(msg, "")

    def test_anon_user_anon_form_with_perms_denied(self):
        """Anonymous user should be denied if form has perms, even if anonymous=True."""
        form = Form.objects.create(
            title='Test Form', created_by=self.user,
            anonymous=True, perms='Teacher',
            success_message='OK', success_url='/'
        )
        allowed, msg = hasPerm(self.anon_user, form)
        self.assertFalse(allowed)
        self.assertEqual(msg, "You need to be logged in to view this form.")

    def test_user_with_matching_perm_allowed(self):
        """User with matching role should be allowed."""
        self.user.makeRole('Teacher')
        form = Form.objects.create(
            title='Test Form', created_by=self.user,
            anonymous=False, perms='Teacher',
            success_message='OK', success_url='/'
        )
        allowed, msg = hasPerm(self.user, form)
        self.assertTrue(allowed)
        self.assertEqual(msg, "")

    def test_user_without_matching_perm_denied(self):
        """User without matching role should be denied."""
        self.user.makeRole('Student')
        form = Form.objects.create(
            title='Test Form', created_by=self.user,
            anonymous=False, perms='Teacher',
            success_message='OK', success_url='/'
        )
        allowed, msg = hasPerm(self.user, form)
        self.assertFalse(allowed)
        self.assertEqual(msg, "You are not permitted to view this form.")


class ViewResponseTest(TestCase):
    """Tests for viewResponse() — permission check."""

    def setUp(self):
        self.admin, _ = ESPUser.objects.get_or_create(username='resp_admin')
        self.admin.set_password('password')
        self.admin.save()
        self.admin.makeRole('Administrator')

        self.teacher, _ = ESPUser.objects.get_or_create(username='resp_teacher')
        self.teacher.set_password('password')
        self.teacher.save()
        self.teacher.makeRole('Teacher')

        self.student, _ = ESPUser.objects.get_or_create(username='resp_student')
        self.student.set_password('password')
        self.student.save()
        self.student.makeRole('Student')

        self.admin_form = Form.objects.create(
            title='Admin Form', created_by=self.admin,
            link_type='-1', link_id=-1,
            success_message='OK', success_url='/'
        )
        self.teacher_form = Form.objects.create(
            title='Teacher Form', created_by=self.teacher,
            link_type='-1', link_id=-1,
            success_message='OK', success_url='/'
        )
        # Create dynamic model tables so views don't crash on query
        DynamicModelHandler(self.admin_form).createTable()
        DynamicModelHandler(self.teacher_form).createTable()

    def tearDown(self):
        for form in Form.objects.all():
            DynamicModelHandler(form).purgeDynModel()

    def test_admin_can_view_responses(self):
        """Admin should be able to view any form's responses page."""
        self.client.login(username='resp_admin', password='password')
        response = self.client.get('/customforms/responses/%d/' % self.admin_form.id)
        self.assertEqual(response.status_code, 200)

    def test_teacher_can_view_own_form_responses(self):
        """Teacher should be able to view responses for their own form."""
        self.client.login(username='resp_teacher', password='password')
        response = self.client.get('/customforms/responses/%d/' % self.teacher_form.id)
        self.assertEqual(response.status_code, 200)

    def test_teacher_cannot_view_others_form_responses(self):
        """Teacher should be blocked from viewing another user's form responses."""
        self.client.login(username='resp_teacher', password='password')
        response = self.client.get('/customforms/responses/%d/' % self.admin_form.id)
        self.assertEqual(response.status_code, 403)

    def test_student_cannot_access(self):
        """Student should not be able to view responses."""
        self.client.login(username='resp_student', password='password')
        response = self.client.get('/customforms/responses/%d/' % self.admin_form.id)
        # Should redirect to home page, which is '/'
        self.assertRedirects(response, '/')

    def test_unauthenticated_redirected(self):
        """Unauthenticated user should be redirected to login (by decorator)."""
        self.client.logout()
        response = self.client.get('/customforms/responses/%d/' % self.admin_form.id)
        self.assertRedirects(response, '/accounts/login/?next=/customforms/responses/%d/' % self.admin_form.id)


class FormBuilderViewTest(TestCase):
    """Tests for formBuilder() - context data and access control."""
    def setUp(self):
        self.admin, _ = ESPUser.objects.get_or_create(username='builder_admin')
        self.admin.set_password('password')
        self.admin.save()
        self.admin.makeRole('Administrator')

        self.teacher, _ = ESPUser.objects.get_or_create(username='builder_teacher')
        self.teacher.set_password('password')
        self.teacher.save()
        self.teacher.makeRole('Teacher')
        self.student, _ = ESPUser.objects.get_or_create(username='builder_student')
        self.student.set_password('password')
        self.student.save()
        self.student.makeRole('Student')

        self.admin_form = Form.objects.create(
            title='Admin Form', description='Test', created_by=self.admin,
            link_type='-1', link_id=-1, anonymous=False, perms='',
            success_message='OK', success_url='/'
        )
        self.teacher_form = Form.objects.create(
            title='Teacher Form', description='Test', created_by=self.teacher,
            link_type='-1', link_id=-1, anonymous=False, perms='',
            success_message='OK', success_url='/'
        )

    def tearDown(self):
        for form in Form.objects.all():
            dmh = DynamicModelHandler(form)
            dmh.purgeDynModel()

    def test_admin_sees_all_forms_in_context(self):
        """Admin context should include all forms."""
        self.client.login(username='builder_admin', password='password')
        response = self.client.get('/customforms/create')
        self.assertEqual(response.status_code, 200)
        # 'form_list' in context is a QuerySet
        form_ids = [f.id for f in response.context['form_list']]
        self.assertIn(self.admin_form.id, form_ids)
        self.assertIn(self.teacher_form.id, form_ids)

    def test_teacher_sees_only_own_forms(self):
        """Teacher context should only include their own forms."""
        self.client.login(username='builder_teacher', password='password')
        response = self.client.get('/customforms/create')
        self.assertEqual(response.status_code, 200)
        form_ids = [f.id for f in response.context['form_list']]
        self.assertIn(self.teacher_form.id, form_ids)
        self.assertNotIn(self.admin_form.id, form_ids)
    def test_edit_param_in_context(self):
        """If ?edit=ID is passed, it should be in the context."""
        # Note: edit param is a string in context
        self.client.login(username='builder_teacher', password='password')
        response = self.client.get('/customforms/create?edit=%d' % self.teacher_form.id)
        self.assertEqual(response.context['edit'], str(self.teacher_form.id))
    def test_student_cannot_access(self):
        """Student should be refused."""
        self.client.login(username='builder_student', password='password')
        response = self.client.get('/customforms/create')
        self.assertEqual(response.status_code, 403)

    def test_builder_config_lists_users_forms(self):
        """The builder's JSON config lists the forms the user may copy."""
        self.client.login(username='builder_teacher', password='password')
        response = self.client.get('/customforms/create')
        config = response.context['builder_config']
        self.assertEqual(config['forms'], [{'id': self.teacher_form.id, 'title': 'Teacher Form'}])
        self.assertIsNone(config['edit'])
        self.assertEqual(config['edit_error'], '')
        self.assertContains(response, 'id="cfb-config"')

    def test_builder_config_edit_own_form(self):
        self.client.login(username='builder_teacher', password='password')
        response = self.client.get('/customforms/create?edit=%d' % self.teacher_form.id)
        self.assertEqual(response.context['builder_config']['edit'], self.teacher_form.id)
        self.assertEqual(response.context['builder_config']['edit_error'], '')

    def test_builder_config_edit_other_users_form(self):
        """A teacher asking to edit someone else's form gets an error, not the form."""
        self.client.login(username='builder_teacher', password='password')
        response = self.client.get('/customforms/create?edit=%d' % self.admin_form.id)
        self.assertIsNone(response.context['builder_config']['edit'])
        self.assertIn('not found', response.context['builder_config']['edit_error'])

    def test_builder_config_edit_not_a_number(self):
        self.client.login(username='builder_admin', password='password')
        response = self.client.get('/customforms/create?edit=abc')
        self.assertIsNone(response.context['builder_config']['edit'])
        self.assertIn('not found', response.context['builder_config']['edit_error'])

    def test_metadata_includes_success_message_and_url(self):
        """Editing a form reloads its success message and URL, so saving doesn't erase them."""
        self.client.login(username='builder_admin', password='password')
        self.admin_form.success_message = 'Thanks for applying!'
        self.admin_form.success_url = '/learn/index.html'
        self.admin_form.save()
        response = self.client.get('/customforms/metadata/', {'form_id': self.admin_form.id},
                                   HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 200)
        metadata = json.loads(response.content)
        self.assertEqual(metadata['success_message'], 'Thanks for applying!')
        self.assertEqual(metadata['success_url'], '/learn/index.html')

    def _get_metadata(self, form_id):
        return self.client.get('/customforms/metadata/', {'form_id': form_id},
                               HTTP_X_REQUESTED_WITH='XMLHttpRequest')

    def test_metadata_for_own_form(self):
        self.client.login(username='builder_teacher', password='password')
        response = self._get_metadata(self.teacher_form.id)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(response.content)['title'], 'Teacher Form')
        #   Served as JSON, so user-written titles can't be rendered as HTML
        self.assertEqual(response['Content-Type'], 'application/json')

    def test_metadata_ignores_stale_cached_questions(self):
        """The builder reads questions uncached, so one a respondent's stale cache entry lacks still loads."""
        page = Page.objects.create(form=self.teacher_form, seq=0)
        section = Section.objects.create(page=page, title='Section', seq=0)
        Field.objects.create(form=self.teacher_form, section=section, field_type='textField',
                             seq=0, label='Old question', required=False)
        #   A respondent's view caches the form's questions...
        FormHandler(form=self.teacher_form, request=None)._getFormMetadata(self.teacher_form)
        #   ...and a question then appears without invalidating that entry (bulk_create sends no signals)
        Field.objects.bulk_create([Field(form=self.teacher_form, section=section, field_type='textField',
                                         seq=1, label='New question', required=False)])
        cached = FormHandler(form=self.teacher_form, request=None)._getFormMetadata(self.teacher_form)
        self.assertNotIn('New question', json.dumps(cached))

        self.client.login(username='builder_teacher', password='password')
        response = self._get_metadata(self.teacher_form.id)
        self.assertEqual(response.status_code, 200)
        labels = [f['label'] for p in json.loads(response.content)['pages'] for sec in p for f in sec]
        self.assertEqual(labels, ['Old question', 'New question'])

    def test_metadata_denied_for_other_users_form(self):
        """A teacher can't load (and so can't edit or copy) another user's form."""
        self.client.login(username='builder_teacher', password='password')
        response = self._get_metadata(self.admin_form.id)
        self.assertEqual(response.status_code, 403)
        self.assertNotIn('Admin Form', response.content.decode())

    def test_metadata_for_unknown_form(self):
        self.client.login(username='builder_admin', password='password')
        response = self._get_metadata(999999)
        self.assertEqual(response.status_code, 404)

class EmptyFormTitleValidationTest(TestCase):
    """Tests for validating that form title cannot be empty."""

    def setUp(self):
        """Create a test admin account."""
        self.admin, _ = ESPUser.objects.get_or_create(username='validation_admin')
        self.admin.set_password('password')
        self.admin.save()
        self.admin.makeRole('Administrator')

    def tearDown(self):
        for form in Form.objects.all():
            dmh = DynamicModelHandler(form)
            dmh.purgeDynModel()

    def test_create_form_with_empty_title(self):
        """Test that creating a form with an empty title is rejected."""
        self.client.login(username=self.admin.username, password='password')

        # Form data with empty title
        form_data = {
            'title': '',
            'perms': '',
            'link_id': -1,
            'success_url': '/formsuccess.html',
            'success_message': 'Thank you!',
            'anonymous': False,
            'pages': [{
                'parent_id': -1,
                'sections': [{
                    'fields': [
                        {'data': {'field_type': 'textField', 'question_text': 'Test', 'seq': 0, 'required': True, 'parent_id': -1, 'attrs': {}, 'help_text': ''}}
                    ],
                    'data': {'help_text': '', 'question_text': '', 'seq': 0}
                }],
                'seq': 0
            }],
            'link_type': '-1',
            'desc': 'Test'
        }

        response = self.client.post("/customforms/submit/", json.dumps(form_data), content_type='application/json', HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 400)
        response_data = json.loads(response.content.decode('UTF-8'))
        self.assertIn('message', response_data)
        self.assertIn('required', response_data['message'].lower())

        # Verify no form was created
        self.assertEqual(Form.objects.filter(title='').count(), 0)

    def test_create_form_with_whitespace_only_title(self):
        """Test that creating a form with whitespace-only title is rejected."""
        self.client.login(username=self.admin.username, password='password')

        # Form data with whitespace-only title
        form_data = {
            'title': '   ',
            'perms': '',
            'link_id': -1,
            'success_url': '/formsuccess.html',
            'success_message': 'Thank you!',
            'anonymous': False,
            'pages': [{
                'parent_id': -1,
                'sections': [{
                    'fields': [
                        {'data': {'field_type': 'textField', 'question_text': 'Test', 'seq': 0, 'required': True, 'parent_id': -1, 'attrs': {}, 'help_text': ''}}
                    ],
                    'data': {'help_text': '', 'question_text': '', 'seq': 0}
                }],
                'seq': 0
            }],
            'link_type': '-1',
            'desc': 'Test'
        }

        response = self.client.post("/customforms/submit/", json.dumps(form_data), content_type='application/json', HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 400)
        response_data = json.loads(response.content.decode('UTF-8'))
        self.assertIn('message', response_data)
        self.assertIn('required', response_data['message'].lower())

    def test_create_form_with_missing_or_null_title(self):
        """Test that missing/null title values are rejected with a clear validation error."""
        self.client.login(username=self.admin.username, password='password')

        base_form_data = {
            'perms': '',
            'link_id': -1,
            'success_url': '/formsuccess.html',
            'success_message': 'Thank you!',
            'anonymous': False,
            'pages': [{
                'parent_id': -1,
                'sections': [{
                    'fields': [
                        {'data': {'field_type': 'textField', 'question_text': 'Test', 'seq': 0, 'required': True, 'parent_id': -1, 'attrs': {}, 'help_text': ''}}
                    ],
                    'data': {'help_text': '', 'question_text': '', 'seq': 0}
                }],
                'seq': 0
            }],
            'link_type': '-1',
            'desc': 'Test'
        }

        form_data_missing = dict(base_form_data)
        response_missing = self.client.post("/customforms/submit/", json.dumps(form_data_missing), content_type='application/json', HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response_missing.status_code, 400)
        response_missing_data = json.loads(response_missing.content.decode('UTF-8'))
        self.assertIn('message', response_missing_data)
        self.assertIn('required', response_missing_data['message'].lower())

        form_data_null = dict(base_form_data)
        form_data_null['title'] = None
        response_null = self.client.post("/customforms/submit/", json.dumps(form_data_null), content_type='application/json', HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response_null.status_code, 400)
        response_null_data = json.loads(response_null.content.decode('UTF-8'))
        self.assertIn('message', response_null_data)
        self.assertIn('required', response_null_data['message'].lower())

    def test_modify_form_with_empty_title(self):
        """Test that modifying a form to have an empty title is rejected."""
        self.client.login(username=self.admin.username, password='password')

        # First create a valid form
        existing_form = Form.objects.create(
            title='Valid Form', description='Test', created_by=self.admin,
            link_type='-1', link_id=-1, anonymous=False, perms='',
            success_message='OK', success_url='/'
        )

        # Try to modify it with an empty title
        modify_data = {
            'form_id': existing_form.id,
            'title': '',
            'desc': 'Modified description',
            'perms': '',
            'success_message': 'OK',
            'success_url': '/',
            'link_type': '-1',
            'link_id': -1,
            'pages': []
        }

        response = self.client.post("/customforms/modify/", json.dumps(modify_data), content_type='application/json', HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 400)
        response_data = json.loads(response.content.decode('UTF-8'))
        self.assertIn('message', response_data)
        self.assertIn('required', response_data['message'].lower())

        # Verify the form title wasn't changed
        existing_form.refresh_from_db()
        self.assertEqual(existing_form.title, 'Valid Form')

    def test_create_form_with_valid_title(self):
        """Test that creating a form with a valid title succeeds."""
        self.client.login(username=self.admin.username, password='password')

        # Form data with valid title
        form_data = {
            'title': 'Valid Form Title',
            'perms': '',
            'link_id': -1,
            'success_url': '/formsuccess.html',
            'success_message': 'Thank you!',
            'anonymous': False,
            'pages': [{
                'parent_id': -1,
                'sections': [{
                    'fields': [
                        {'data': {'field_type': 'textField', 'question_text': 'Test', 'seq': 0, 'required': True, 'parent_id': -1, 'attrs': {}, 'help_text': ''}}
                    ],
                    'data': {'help_text': '', 'question_text': '', 'seq': 0}
                }],
                'seq': 0
            }],
            'link_type': '-1',
            'desc': 'Test'
        }

        response = self.client.post("/customforms/submit/", json.dumps(form_data), content_type='application/json', HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(str(response.content, encoding='UTF-8'), "OK")

        # Verify form was created with correct title
        forms = Form.objects.filter(title='Valid Form Title')
        self.assertTrue(forms.exists())
        self.assertEqual(forms.count(), 1)

    def test_modify_form_truncates_and_strips_title(self):
        """Test that modifying a form normalizes title by trimming and truncating to max length."""
        self.client.login(username=self.admin.username, password='password')

        existing_form = Form.objects.create(
            title='Valid Form', description='Test', created_by=self.admin,
            link_type='-1', link_id=-1, anonymous=False, perms='',
            success_message='OK', success_url='/'
        )

        max_len = Form._meta.get_field('title').max_length
        long_title = '  ' + ('A' * (max_len + 10)) + '  '

        modify_data = {
            'form_id': existing_form.id,
            'title': long_title,
            'desc': 'Modified description',
            'perms': '',
            'success_message': 'OK',
            'success_url': '/',
            'link_type': '-1',
            'link_id': -1,
            'pages': []
        }

        response = self.client.post("/customforms/modify/", json.dumps(modify_data), content_type='application/json', HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(str(response.content, encoding='UTF-8'), 'OK')

        existing_form.refresh_from_db()
        self.assertEqual(existing_form.title, 'A' * max_len)


class FormOwnershipAccessTest(TestCase):
    """Tests that only the form creator, admins, or morphed users can access or modify a form and its response data."""

    def setUp(self):
        self.admin, _ = ESPUser.objects.get_or_create(username='owner_admin')
        self.admin.set_password('password')
        self.admin.save()
        self.admin.makeRole('Administrator')

        self.teacher_owner, _ = ESPUser.objects.get_or_create(username='owner_teacher')
        self.teacher_owner.set_password('password')
        self.teacher_owner.save()
        self.teacher_owner.makeRole('Teacher')

        self.teacher_other, _ = ESPUser.objects.get_or_create(username='other_teacher')
        self.teacher_other.set_password('password')
        self.teacher_other.save()
        self.teacher_other.makeRole('Teacher')

        self.form = Form.objects.create(
            title='Ownership Test Form', description='Test',
            created_by=self.teacher_owner,
            link_type='-1', link_id=-1, anonymous=False, perms='',
            success_message='OK', success_url='/'
        )
        page = Page.objects.create(form=self.form, seq=1)
        section = Section.objects.create(page=page, title='Section 1', seq=1)
        #   A file question, so the bulk download tests can request it.
        self.field = Field.objects.create(
            form=self.form, section=section,
            field_type='file', seq=0, label='Q1', required=False
        )
        self.question_name = f'question_{self.field.id}'
        dmh = DynamicModelHandler(self.form)
        dmh.createTable()

    def tearDown(self):
        for form in Form.objects.all():
            dmh = DynamicModelHandler(form)
            dmh.purgeDynModel()

    def test_owner_can_view_responses(self):
        self.client.login(username='owner_teacher', password='password')
        response = self.client.get(f'/customforms/responses/{self.form.id}/')
        self.assertEqual(response.status_code, 200)

    def test_nonowner_teacher_cannot_view_responses(self):
        self.client.login(username='other_teacher', password='password')
        response = self.client.get(f'/customforms/responses/{self.form.id}/')
        self.assertEqual(response.status_code, 403)

    def test_admin_can_view_any_responses(self):
        self.client.login(username='owner_admin', password='password')
        response = self.client.get(f'/customforms/responses/{self.form.id}/')
        self.assertEqual(response.status_code, 200)

    def test_viewresponse_nonexistent_form_returns_404(self):
        self.client.login(username='owner_teacher', password='password')
        response = self.client.get('/customforms/responses/999999/')
        self.assertEqual(response.status_code, 404)

    def test_owner_can_get_excel(self):
        self.client.login(username='owner_teacher', password='password')
        response = self.client.get(f'/customforms/exceldata/{self.form.id}/')
        self.assertEqual(response.status_code, 200)

    def test_nonowner_teacher_cannot_get_excel(self):
        self.client.login(username='other_teacher', password='password')
        response = self.client.get(f'/customforms/exceldata/{self.form.id}/')
        self.assertEqual(response.status_code, 403)

    def test_admin_can_get_any_excel(self):
        self.client.login(username='owner_admin', password='password')
        response = self.client.get(f'/customforms/exceldata/{self.form.id}/')
        self.assertEqual(response.status_code, 200)

    def test_exceldata_nonexistent_form_returns_404(self):
        self.client.login(username='owner_teacher', password='password')
        response = self.client.get('/customforms/exceldata/999999/')
        self.assertEqual(response.status_code, 404)

    def test_owner_can_get_data(self):
        self.client.login(username='owner_teacher', password='password')
        response = self.client.get(
            '/customforms/getData/',
            {'form_id': self.form.id},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest'
        )
        self.assertEqual(response.status_code, 200)

    def test_nonowner_teacher_cannot_get_data(self):
        self.client.login(username='other_teacher', password='password')
        response = self.client.get(
            '/customforms/getData/',
            {'form_id': self.form.id},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest'
        )
        self.assertEqual(response.status_code, 403)

    def test_admin_can_get_any_data(self):
        self.client.login(username='owner_admin', password='password')
        response = self.client.get(
            '/customforms/getData/',
            {'form_id': self.form.id},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest'
        )
        self.assertEqual(response.status_code, 200)

    def test_getdata_nonexistent_form_returns_404(self):
        self.client.login(username='owner_teacher', password='password')
        response = self.client.get(
            '/customforms/getData/',
            {'form_id': 999999},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest'
        )
        self.assertEqual(response.status_code, 404)

    def test_nonowner_teacher_cannot_bulk_download(self):
        self.client.login(username='other_teacher', password='password')
        response = self.client.get(
            '/customforms/bulkdownloadfiles/',
            {'form_id': self.form.id, 'question_name': self.question_name},
        )
        self.assertEqual(response.status_code, 403)

    def test_admin_can_bulk_download_any(self):
        self.client.login(username='owner_admin', password='password')
        response = self.client.get(
            '/customforms/bulkdownloadfiles/',
            {'form_id': self.form.id, 'question_name': self.question_name},
        )
        # No responses exist so the zip will be empty, but access should be granted
        self.assertEqual(response.status_code, 200)

    def test_bulkdownload_nonexistent_form_returns_404(self):
        self.client.login(username='owner_teacher', password='password')
        response = self.client.get(
            '/customforms/bulkdownloadfiles/',
            {'form_id': 999999, 'question_name': self.question_name},
        )
        self.assertEqual(response.status_code, 404)

    def test_owner_can_get_metadata(self):
        self.client.login(username='owner_teacher', password='password')
        response = self.client.get(
            '/customforms/metadata/',
            {'form_id': self.form.id},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest'
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['title'], 'Ownership Test Form')

    def test_nonowner_teacher_cannot_get_metadata(self):
        """The form builder's 'create from existing form' dropdown only lists
        forms you created, but the endpoint behind it used to serve any form
        to any teacher who asked for it by id."""
        self.client.login(username='other_teacher', password='password')
        response = self.client.get(
            '/customforms/metadata/',
            {'form_id': self.form.id},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest'
        )
        self.assertEqual(response.status_code, 403)
        self.assertIn('message', response.json())

    def test_admin_can_get_any_metadata(self):
        self.client.login(username='owner_admin', password='password')
        response = self.client.get(
            '/customforms/metadata/',
            {'form_id': self.form.id},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest'
        )
        self.assertEqual(response.status_code, 200)

    def test_metadata_nonexistent_form_returns_404(self):
        """Unknown id is a 404 like the other form_id endpoints, but with a
        JSON body, since the form builder reads .message off the failure."""
        self.client.login(username='owner_teacher', password='password')
        response = self.client.get(
            '/customforms/metadata/',
            {'form_id': 999999},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest'
        )
        self.assertEqual(response.status_code, 404)
        self.assertIn('message', response.json())

    def test_metadata_missing_form_id_returns_400(self):
        self.client.login(username='owner_teacher', password='password')
        response = self.client.get(
            '/customforms/metadata/',
            HTTP_X_REQUESTED_WITH='XMLHttpRequest'
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn('message', response.json())

    def _post_modify(self, title):
        modify_data = {
            'form_id': self.form.id,
            'title': title,
            'desc': 'Test',
            'perms': '',
            'success_message': 'OK',
            'success_url': '/',
            'link_type': '-1',
            'link_id': -1,
            'pages': []
        }
        return self.client.post('/customforms/modify/', json.dumps(modify_data),
                                content_type='application/json',
                                HTTP_X_REQUESTED_WITH='XMLHttpRequest')

    def test_owner_can_modify_form(self):
        self.client.login(username='owner_teacher', password='password')
        response = self._post_modify('Renamed by owner')
        self.assertEqual(response.status_code, 200)
        self.form.refresh_from_db()
        self.assertEqual(self.form.title, 'Renamed by owner')

    def test_nonowner_teacher_cannot_modify_form(self):
        self.client.login(username='other_teacher', password='password')
        response = self._post_modify('Renamed by someone else')
        self.assertEqual(response.status_code, 403)
        self.assertIn('message', response.json())
        self.form.refresh_from_db()
        self.assertEqual(self.form.title, 'Ownership Test Form')
        self.assertTrue(Field.objects.filter(id=self.field.id).exists())

    def test_admin_can_modify_any_form(self):
        self.client.login(username='owner_admin', password='password')
        response = self._post_modify('Renamed by admin')
        self.assertEqual(response.status_code, 200)
        self.form.refresh_from_db()
        self.assertEqual(self.form.title, 'Renamed by admin')


class SetAttributeUpdateOrCreateTest(TestCase):
    def setUp(self):
        user, _ = ESPUser.objects.get_or_create(username='attr_owner')
        form = Form.objects.create(title='Attr Form', created_by=user)
        page = Page.objects.create(form=form, seq=0)
        section = Section.objects.create(page=page, title='S', seq=0)
        self.field = Field.objects.create(
            form=form, section=section, field_type='textField',
            seq=0, label='Q',
        )

    def test_set_attribute_creates_and_updates(self):
        attr = self.field.set_attribute('charlimits', '0,100')
        self.assertEqual(Attribute.objects.filter(field=self.field, attr_type='charlimits').count(), 1)
        self.assertEqual(attr.value, '0,100')

        updated = self.field.set_attribute('charlimits', '0,200')
        self.assertEqual(Attribute.objects.filter(field=self.field, attr_type='charlimits').count(), 1)
        self.assertEqual(updated.id, attr.id)
        updated.refresh_from_db()
        self.assertEqual(updated.value, '0,200')

    def test_duplicate_attribute_blocked_at_database_level(self):
        Attribute.objects.create(field=self.field, attr_type='charlimits', value='0,100')
        # Atomic block keeps the expected IntegrityError from breaking the test transaction.
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Attribute.objects.create(field=self.field, attr_type='charlimits', value='0,200')


class CustomFormModelOrderingTest(TestCase):
    def test_page_section_field_default_order_is_seq(self):
        self.assertEqual(Page._meta.ordering, ['seq'])
        self.assertEqual(Section._meta.ordering, ['seq'])
        self.assertEqual(Field._meta.ordering, ['seq'])


def lock_timeout_ms():
    """
    Returns lock_timeout in milliseconds.
    """
    with connection.cursor() as cursor:
        cursor.execute("SELECT setting FROM pg_settings WHERE name = 'lock_timeout'")
        return int(cursor.fetchone()[0])


class SchemaLockTimeoutTest(TestCase):
    """
    Tests for the lock_timeout safeguard around custom form schema changes.
    """

    def test_timeout_is_set_and_restored(self):
        """The timeout applies inside the block and is undone afterwards."""
        before = lock_timeout_ms()
        with override_settings(CUSTOMFORMS_LOCK_TIMEOUT='1234ms'):
            with lock_timeout():
                self.assertEqual(lock_timeout_ms(), 1234)
        self.assertEqual(lock_timeout_ms(), before)

    def test_timeout_is_restored_when_the_block_fails(self):
        """A failed schema change must not leave lock_timeout set."""
        before = lock_timeout_ms()
        with self.assertRaises(ValueError):
            with override_settings(CUSTOMFORMS_LOCK_TIMEOUT='1234ms'):
                with lock_timeout():
                    raise ValueError('boom')
        self.assertEqual(lock_timeout_ms(), before)

    def test_lock_timeout_error_becomes_a_readable_error(self):
        """A lock timeout is reported to the user, not dumped as a 500."""
        with self.assertRaises(ESPError_NoLog) as caught:
            with schema_lock("Could not do the thing"):
                raise self._operational_error(PG_LOCK_NOT_AVAILABLE)
        self.assertIn('Could not do the thing', str(caught.exception))

    def test_other_database_errors_are_not_swallowed(self):
        """Only lock timeouts get translated; anything else propagates as-is."""
        original = self._operational_error('08006')    # connection failure
        with self.assertRaises(OperationalError) as caught:
            with schema_lock("Could not do the thing"):
                raise original
        self.assertIs(caught.exception, original)

    def test_success_is_not_disturbed(self):
        """The wrapper is transparent when nothing goes wrong."""
        with schema_lock("Could not do the thing"):
            result = 'fine'
        self.assertEqual(result, 'fine')

    def _operational_error(self, sqlstate):
        """
        Returns a genuine OperationalError carrying the given SQLSTATE
        """
        try:
            #   The savepoint keeps the failure from poisoning the test's
            #   transaction.
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "DO $$ BEGIN RAISE EXCEPTION 'database error'"
                        f" USING ERRCODE = '{sqlstate}'; END $$")
        except OperationalError as error:
            return error
        self.fail(f'PostgreSQL did not raise an error for SQLSTATE {sqlstate}')


class SchemaLockTimeoutIntegrationTest(TransactionTestCase):
    """
    End-to-end check that a schema change gives up instead of hanging when
    another connection is holding the lock it needs.
    """

    def setUp(self):
        self.user, _ = ESPUser.objects.get_or_create(username='lock_admin')
        self.form = Form.objects.create(
            title='Lock Form', created_by=self.user,
            link_type='-1', link_id=-1,
            success_message='OK', success_url='/'
        )
        self.dmh = DynamicModelHandler(self.form)
        self.dmh.createTable()
        #   Registered as soon as the table exists: this test case commits, so
        #   a response table left behind by a failure here would break the
        #   flush at the end of every later test in this database.
        self.addCleanup(self.dmh.deleteTable)
        page = Page.objects.create(form=self.form, seq=1)
        section = Section.objects.create(page=page, title='Section 1', seq=1)
        self.field = Field.objects.create(
            form=self.form, section=section, field_type='textField', seq=1,
            label='Question', required=False)

    @override_settings(CUSTOMFORMS_LOCK_TIMEOUT='250ms')
    def test_schema_change_gives_up_when_the_table_is_locked(self):
        before = lock_timeout_ms()
        blocker = psycopg2.connect(**connection.get_connection_params())
        try:
            with blocker.cursor() as cursor:
                cursor.execute(
                    f'LOCK TABLE "customforms"."customforms_response_{self.form.id}"'
                    ' IN ACCESS EXCLUSIVE MODE')

                started = time.time()
                with self.assertRaises(ESPError_NoLog):
                    self.dmh.addField(self.field)
                #   The point of the exercise: we gave up quickly rather than
                #   blocking until the other transaction ended.
                self.assertLess(time.time() - started, 30)
        finally:
            blocker.rollback()
            blocker.close()

        #   The connection must still be usable, and the timeout must not have
        #   leaked into it.
        self.assertEqual(lock_timeout_ms(), before)


class FormRowLockTest(TransactionTestCase):
    """
    Saving a form and reading its metadata lock the form row, so the builder's
    check after an unconfirmed save can't read a save that is still running.
    """

    HOLD = 1.0

    def setUp(self):
        self.admin, _ = ESPUser.objects.get_or_create(username='rowlock_admin')
        self.admin.set_password('password')
        self.admin.save()
        self.admin.makeRole('Administrator')
        self.form = Form.objects.create(
            title='Row Lock Form', created_by=self.admin,
            link_type='-1', link_id=-1, perms='',
            success_message='OK', success_url='/'
        )
        dmh = DynamicModelHandler(self.form)
        dmh.createTable()
        #   This test case commits, so drop the response table even if a test fails
        self.addCleanup(dmh.deleteTable)
        self.client.login(username='rowlock_admin', password='password')

    def _waits_for_row_lock(self, send):
        """Runs send() while another connection holds the form row; returns its response."""
        blocker = psycopg2.connect(**connection.get_connection_params())
        result = {}

        def run():
            try:
                result['response'] = send()
            finally:
                connection.close()

        try:
            with blocker.cursor() as cursor:
                cursor.execute('SELECT id FROM customforms_form WHERE id = %s FOR UPDATE', [self.form.id])
            worker = threading.Thread(target=run)
            started = time.time()
            worker.start()
            worker.join(self.HOLD)
            self.assertTrue(worker.is_alive(), 'the request did not wait for the row lock')
        finally:
            blocker.commit()
            blocker.close()
        worker.join(30)
        self.assertFalse(worker.is_alive())
        self.assertGreaterEqual(time.time() - started, self.HOLD)
        return result['response']

    def test_metadata_waits_for_a_save_in_progress(self):
        response = self._waits_for_row_lock(lambda: self.client.get(
            '/customforms/metadata/', {'form_id': self.form.id}, HTTP_X_REQUESTED_WITH='XMLHttpRequest'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(response.content)['title'], 'Row Lock Form')

    def test_save_waits_for_a_metadata_read_in_progress(self):
        payload = {'form_id': self.form.id, 'title': 'Renamed', 'desc': '', 'anonymous': False,
                   'link_type': '-1', 'link_id': -1, 'success_message': 'OK', 'success_url': '/',
                   'perms': '', 'pages': []}
        response = self._waits_for_row_lock(lambda: self.client.post(
            '/customforms/modify/', json.dumps(payload), content_type='application/json',
            HTTP_X_REQUESTED_WITH='XMLHttpRequest'))
        self.assertEqual(response.content, b'OK')
        self.form.refresh_from_db()
        self.assertEqual(self.form.title, 'Renamed')

    def test_save_waits_until_a_metadata_read_has_finished(self):
        """The metadata view keeps the row locked for the whole read, not just while fetching the form."""
        reading, release = threading.Event(), threading.Event()
        original = FormHandler.rebuildData
        results = {}

        def paused_rebuild(handler):
            reading.set()
            release.wait(30)
            return original(handler)

        def call(name, send):
            try:
                results[name] = send()
            finally:
                connection.close()

        payload = {'form_id': self.form.id, 'title': 'Renamed', 'desc': '', 'anonymous': False,
                   'link_type': '-1', 'link_id': -1, 'success_message': 'OK', 'success_url': '/',
                   'perms': '', 'pages': []}
        with patch.object(FormHandler, 'rebuildData', paused_rebuild):
            read = threading.Thread(target=call, args=('read', lambda: self.client.get(
                '/customforms/metadata/', {'form_id': self.form.id}, HTTP_X_REQUESTED_WITH='XMLHttpRequest')))
            read.start()
            self.assertTrue(reading.wait(30))
            save = threading.Thread(target=call, args=('save', lambda: self.client.post(
                '/customforms/modify/', json.dumps(payload), content_type='application/json',
                HTTP_X_REQUESTED_WITH='XMLHttpRequest')))
            save.start()
            save.join(self.HOLD)
            try:
                self.assertTrue(save.is_alive(), 'the save did not wait for the metadata read')
            finally:
                release.set()
                read.join(30)
                save.join(30)
        #   The read saw the form as it was before the save
        self.assertEqual(json.loads(results['read'].content)['title'], 'Row Lock Form')
        self.assertEqual(results['save'].content, b'OK')


class FailedFormSaveRollbackTest(TestCase):
    """
    A custom form save that fails partway through must not leave half of the
    form behind.
    """

    def setUp(self):
        self.admin, _ = ESPUser.objects.get_or_create(username='rollback_admin')
        self.admin.set_password('password')
        self.admin.save()
        self.admin.makeRole('Administrator')
        self.client.login(username='rollback_admin', password='password')

    def tearDown(self):
        for form in Form.objects.all():
            DynamicModelHandler(form).purgeDynModel()

    def test_form_metadata_is_not_committed_when_the_table_cannot_be_made(self):
        form_data = {
            'title': 'Rollback Form',
            'perms': '',
            'link_id': -1,
            'link_type': '-1',
            'desc': 'Test',
            'success_url': '/formsuccess.html',
            'success_message': 'Thank you!',
            'anonymous': False,
            'pages': [{
                'parent_id': -1,
                'seq': 0,
                'sections': [{
                    'data': {'help_text': '', 'question_text': '', 'seq': 0},
                    'fields': [{'data': {
                        'field_type': 'textField', 'question_text': 'Q',
                        'seq': 0, 'required': True, 'parent_id': -1,
                        'attrs': {}, 'help_text': ''}}],
                }],
            }],
        }

        failure = ESPError('could not get a lock', log=False)
        with patch.object(DynamicModelHandler, 'createTable', side_effect=failure):
            response = self.client.post(
                "/customforms/submit/", json.dumps(form_data),
                content_type='application/json',
                HTTP_X_REQUESTED_WITH='XMLHttpRequest')

        self.assertEqual(response.status_code, 400)
        self.assertIn('could not get a lock',
                      json.loads(response.content)['message'])
        self.assertFalse(Form.objects.filter(title='Rollback Form').exists())
        self.assertFalse(Field.objects.filter(label='Q').exists())



class RequiredFieldValidationTest(TestCase):
    """
    Server-side enforcement of the 'required' flag on custom form fields.

    Django already enforces 'required' for nearly every field type these forms
    can build; most of these tests just lock that in so it cannot silently
    regress.  The exception is linked NullBooleanFields, whose validate() is a
    no-op in Django and which rely on RequiredNullBooleanField instead.
    """

    #   (field_type, label, required, attrs)
    FIELD_SPECS = [
        ('textField', 'Required Text', True, {'charlimits': '0,100'}),
        ('textField', 'Optional Text', False, {'charlimits': '0,100'}),
        ('multiselect', 'Required Multi', True, {'options': 'A|B|C'}),
        ('ContactInfo_phone_day', 'Required Link', True, {}),
        ('TeacherInfo_from_here', 'Required Null Boolean', True, {}),
        ('TeacherInfo_is_graduate_student', 'Optional Null Boolean', False, {}),
    ]

    def setUp(self):
        self.admin, _ = ESPUser.objects.get_or_create(username='reqfield_admin')
        self.admin.set_password('password')
        self.admin.save()
        self.admin.makeRole('Administrator')

        self.student, _ = ESPUser.objects.get_or_create(username='reqfield_student')
        self.student.set_password('password')
        self.student.save()
        self.student.makeRole('Student')

        form_data = {
            'title': 'Required Field Test Form',
            'desc': 'Test form for required field validation',
            'perms': '',
            'link_type': '-1',
            'link_id': -1,
            'success_url': '/formsuccess.html',
            'success_message': 'Thank you!',
            'anonymous': False,
            'pages': [{
                'parent_id': -1,
                'seq': 0,
                'sections': [{
                    'data': {'question_text': '', 'help_text': '', 'seq': 0},
                    'fields': [
                        {'data': {'field_type': field_type, 'question_text': label,
                                  'required': required, 'attrs': attrs,
                                  'seq': seq, 'parent_id': -1, 'help_text': ''}}
                        for seq, (field_type, label, required, attrs)
                        in enumerate(self.FIELD_SPECS)
                    ],
                }],
            }],
        }

        self.client.login(username='reqfield_admin', password='password')
        response = self.client.post("/customforms/submit/", json.dumps(form_data),
                                    content_type='application/json',
                                    HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 200)
        self.client.logout()

        self.form = Form.objects.get(title='Required Field Test Form')
        self.field_ids = {field.label: field.id for field in self.form.field_set.all()}

    def tearDown(self):
        for form in Form.objects.all():
            DynamicModelHandler(form).purgeDynModel()

    def question(self, label):
        """The POST key for the question with this label."""
        return 'question_%d' % self.field_ids[label]

    def valid_answers(self):
        """Answers that fill in every required field on the test form."""
        return {
            'Required Text': 'an answer',
            'Required Multi': ['A'],
            'Required Link': '(201) 426-5797',
            'Required Null Boolean': 'true',
        }

    def post_data(self, overrides=None):
        """Valid answers keyed by POST key, with `overrides` (by label) applied.
           A value of None omits that question from the POST entirely."""
        answers = self.valid_answers()
        answers.update(overrides or {})
        return {self.question(label): value
                for label, value in answers.items() if value is not None}

    def errors_for(self, overrides=None):
        """Bind page 0 of the generated form to post_data() and return its errors."""
        form_class = FormHandler(form=self.form, request=None)._getFormList()[0]
        return form_class(data=self.post_data(overrides)).errors

    def assertRequiredError(self, label, overrides):
        errors = self.errors_for(overrides)
        self.assertEqual(errors.get(self.question(label)), ['This field is required.'])

    def test_valid_answers_pass(self):
        """The baseline answers validate, and the optional fields may be omitted."""
        self.assertEqual(self.errors_for(), {})

    def test_required_text_field_rejects_empty(self):
        self.assertRequiredError('Required Text', {'Required Text': ''})

    def test_required_text_field_rejects_whitespace_only(self):
        self.assertRequiredError('Required Text', {'Required Text': '   '})

    def test_required_text_field_rejects_missing_key(self):
        """A crafted POST that omits the question entirely is still rejected."""
        self.assertRequiredError('Required Text', {'Required Text': None})

    def test_required_multiselect_rejects_empty(self):
        self.assertRequiredError('Required Multi', {'Required Multi': []})

    def test_required_multiselect_rejects_missing_key(self):
        self.assertRequiredError('Required Multi', {'Required Multi': None})

    def test_required_link_field_rejects_empty(self):
        """Link fields get their `required` flag from field_attrs, like any other."""
        self.assertRequiredError('Required Link', {'Required Link': ''})

    def test_required_null_boolean_link_field_rejects_null(self):
        """NullCheckboxSelect maps any non-boolean value to None; `required`
           means that null answer is not acceptable."""
        self.assertRequiredError('Required Null Boolean', {'Required Null Boolean': ''})
        self.assertRequiredError('Required Null Boolean', {'Required Null Boolean': 'unknown'})

    def test_required_null_boolean_link_field_accepts_booleans(self):
        for value in ('true', 'false'):
            self.assertEqual(self.errors_for({'Required Null Boolean': value}), {})

    def test_optional_null_boolean_link_field_accepts_null(self):
        """Only required null booleans are enforced; optional ones still accept null."""
        errors = self.errors_for({'Optional Null Boolean': 'unknown'})
        self.assertNotIn(self.question('Optional Null Boolean'), errors)

    def test_submission_surfaces_error_to_user(self):
        """End-to-end: an empty required field re-renders the form with the error."""
        self.client.login(username='reqfield_student', password='password')
        response = self.client.get("/customforms/view/%d/" % self.form.id)
        self.assertEqual(response.status_code, 200)

        post_dict = {'combo_form-current_step': '0'}
        post_dict.update(self.post_data({'Required Text': ''}))
        response = self.client.post("/customforms/view/%d/" % self.form.id, post_dict)
        self.assertEqual(response.status_code, 200)
        self.assertIn(self.question('Required Text'), response.context['form'].errors)
        self.assertContains(response, 'This field is required.')
        self.client.logout()


class AddLinkFieldToExistingFormTest(TestCase):
    """
    Adding a linked field to a form that already has a response table must
    leave the table matching the dynamic model (issue #3762).
    """

    def setUp(self):
        self.admin, _ = ESPUser.objects.get_or_create(username='linkfield_admin')
        self.admin.set_password('password')
        self.admin.save()
        self.admin.makeRole('Administrator')
        ContactInfo.objects.create(user=self.admin)
        self.client.login(username='linkfield_admin', password='password')

        self.form_data = {
            'title': 'Link Field Form',
            'desc': 'Test',
            'perms': '',
            'link_type': '-1',
            'link_id': -1,
            'success_url': '/formsuccess.html',
            'success_message': 'Thank you!',
            'anonymous': False,
            'pages': [{
                'parent_id': -1,
                'seq': 0,
                'sections': [{
                    'data': {'question_text': '', 'help_text': '', 'seq': 0, 'parent_id': -1},
                    'fields': [{'data': {
                        'field_type': 'textField', 'question_text': 'Plain',
                        'seq': 0, 'required': False, 'parent_id': -1,
                        'attrs': {}, 'help_text': ''}}],
                }],
            }],
        }
        response = self.client.post("/customforms/submit/", json.dumps(self.form_data),
                                    content_type='application/json',
                                    HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 200)
        self.form = Form.objects.get(title='Link Field Form')

    def tearDown(self):
        for form in Form.objects.all():
            DynamicModelHandler(form).purgeDynModel()

    def test_responses_readable_after_adding_link_field(self):
        modify_data = dict(self.form_data, form_id=self.form.id)
        page = Page.objects.get(form=self.form)
        section = Section.objects.get(page=page)
        plain = Field.objects.get(form=self.form)
        modify_data['pages'] = [{
            'parent_id': page.id,
            'seq': 0,
            'sections': [{
                'data': {'question_text': '', 'help_text': '', 'seq': 0, 'parent_id': section.id},
                'fields': [
                    {'data': {'field_type': 'textField', 'question_text': 'Plain',
                              'seq': 0, 'required': False, 'parent_id': plain.id,
                              'attrs': {}, 'help_text': ''}},
                    {'data': {'field_type': 'ContactInfo_e_mail', 'question_text': 'Email',
                              'seq': 1, 'required': False, 'parent_id': -1,
                              'attrs': {}, 'help_text': ''}},
                ],
            }],
        }]
        response = self.client.post("/customforms/modify/", json.dumps(modify_data),
                                    content_type='application/json',
                                    HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 200, response.content)

        email = Field.objects.get(form=self.form, label='Email')
        response = self.client.post(f"/customforms/view/{self.form.id}/", {
            'combo_form-current_step': '0',
            f'question_{plain.id}': 'hello',
            f'question_{email.id}': 'test@example.com',
        })
        self.assertRedirects(response, f"/customforms/success/{self.form.id}/")

        response = self.client.get("/customforms/getData/", {'form_id': self.form.id},
                                   HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 200)
        answers = json.loads(response.content.decode('UTF-8'))['answers']
        self.assertEqual(len(answers), 1)
        self.assertEqual(answers[0][f'question_{email.id}'], 'test@example.com')

        #   Removing the linked field again should drop the column cleanly.
        #   Flush deferred FK checks first, as committing the response would.
        with connection.cursor() as cursor:
            cursor.execute('SET CONSTRAINTS ALL IMMEDIATE')
        modify_data['pages'][0]['sections'][0]['fields'].pop()
        response = self.client.post("/customforms/modify/", json.dumps(modify_data),
                                    content_type='application/json',
                                    HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 200, response.content)
        response = self.client.get("/customforms/getData/", {'form_id': self.form.id},
                                   HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 200)


class FixLinkFieldColumnNamesMigrationTest(TestCase):
    """
    Migration 0005 renames "link_<Model>" columns left behind by #3762.
    """

    def setUp(self):
        self.migration = import_module('esp.customforms.migrations.0005_fix_link_field_column_names')
        user, _ = ESPUser.objects.get_or_create(username='migration_admin')
        self.form = Form.objects.create(
            title='Migration Form', created_by=user, link_type='-1', link_id=-1,
            success_message='OK', success_url='/')
        DynamicModelHandler(self.form).createTable()
        page = Page.objects.create(form=self.form, seq=1)
        section = Section.objects.create(page=page, title='Section', seq=1)
        Field.objects.create(form=self.form, section=section, field_type='ContactInfo_e_mail',
                             seq=1, label='Email', required=False)
        self.table = f'customforms_response_{self.form.id}'

    def tearDown(self):
        DynamicModelHandler(self.form).purgeDynModel()

    def add_column(self, column):
        with connection.cursor() as cursor:
            cursor.execute(f'ALTER TABLE "customforms"."{self.table}" ADD COLUMN "{column}" integer NULL '
                           'REFERENCES users_contactinfo(id) DEFERRABLE INITIALLY DEFERRED')

    def columns(self):
        with connection.cursor() as cursor:
            cursor.execute("SELECT column_name FROM information_schema.columns "
                           "WHERE table_schema = 'customforms' AND table_name = %s", [self.table])
            return {row[0] for row in cursor.fetchall()}

    def run_migration(self):
        with connection.schema_editor() as schema_editor:
            self.migration.rename_link_columns(None, schema_editor)

    def test_misnamed_column_is_renamed(self):
        self.add_column('link_ContactInfo')
        self.run_migration()
        self.assertIn('link_ContactInfo_id', self.columns())
        self.assertNotIn('link_ContactInfo', self.columns())

        #   The responses table is usable again, and the field can be removed
        model = DynamicModelHandler(self.form).createDynModel()
        self.assertEqual(model.objects.count(), 0)
        dmh = DynamicModelHandler(self.form)
        dmh._getModelFieldList()
        dmh.removeLinkField(Field.objects.get(form=self.form))
        self.assertNotIn('link_ContactInfo_id', self.columns())

    def test_correct_and_conflicting_columns_are_left_alone(self):
        self.add_column('link_ContactInfo_id')
        self.add_column('link_ContactInfo')
        before = self.columns()
        self.run_migration()
        self.assertEqual(self.columns(), before)


class LinkedPhoneFieldResponsesTest(TestCase):
    """
    Responses with a linked phone number field can be viewed and exported.
    """

    def setUp(self):
        self.admin, _ = ESPUser.objects.get_or_create(username='phone_admin')
        self.admin.set_password('password')
        self.admin.save()
        self.admin.makeRole('Administrator')
        ContactInfo.objects.create(user=self.admin)
        self.client.login(username='phone_admin', password='password')

        form_data = {
            'title': 'Linked Phone Form', 'desc': '', 'perms': '',
            'link_type': '-1', 'link_id': -1,
            'success_url': '/formsuccess.html', 'success_message': 'Thank you!',
            'anonymous': False,
            'pages': [{
                'parent_id': -1, 'seq': 0,
                'sections': [{
                    'data': {'question_text': '', 'help_text': '', 'seq': 0},
                    'fields': [{'data': {
                        'field_type': 'ContactInfo_phone_day', 'question_text': 'Phone',
                        'seq': 0, 'required': False, 'parent_id': -1,
                        'attrs': {}, 'help_text': ''}}],
                }],
            }],
        }
        response = self.client.post("/customforms/submit/", json.dumps(form_data),
                                    content_type='application/json',
                                    HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 200)
        self.form = Form.objects.get(title='Linked Phone Form')
        self.phone = Field.objects.get(form=self.form)
        response = self.client.post(f"/customforms/view/{self.form.id}/", {
            'combo_form-current_step': '0',
            f'question_{self.phone.id}': '(201) 426-5797',
        })
        self.assertRedirects(response, f"/customforms/success/{self.form.id}/")

    def tearDown(self):
        for form in Form.objects.all():
            DynamicModelHandler(form).purgeDynModel()

    def test_responses_can_be_viewed(self):
        response = self.client.get("/customforms/getData/", {'form_id': self.form.id},
                                   HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 200)
        answers = json.loads(response.content.decode('UTF-8'))['answers']
        self.assertEqual(answers[0][f'question_{self.phone.id}'], '(201) 426-5797')

    def test_responses_can_be_exported(self):
        response = self.client.get(f'/customforms/exceldata/{self.form.id}/')
        self.assertEqual(response.status_code, 200)


class LinkedAddressFieldExportTest(TestCase):
    """
    Responses can be exported when a linked compound field has blank parts.
    """

    def setUp(self):
        self.admin, _ = ESPUser.objects.get_or_create(username='address_admin')
        self.admin.set_password('password')
        self.admin.save()
        self.admin.makeRole('Administrator')
        #   No address on file, as for many existing users
        ContactInfo.objects.create(user=self.admin)
        self.client.login(username='address_admin', password='password')

        form_data = {
            'title': 'Linked Address Form', 'desc': '', 'perms': '',
            'link_type': '-1', 'link_id': -1,
            'success_url': '/formsuccess.html', 'success_message': 'Thank you!',
            'anonymous': False,
            'pages': [{
                'parent_id': -1, 'seq': 0,
                'sections': [{
                    'data': {'question_text': '', 'help_text': '', 'seq': 0},
                    'fields': [
                        {'data': {'field_type': 'ContactInfo_e_mail', 'question_text': 'Email',
                                  'seq': 0, 'required': False, 'parent_id': -1,
                                  'attrs': {}, 'help_text': ''}},
                        {'data': {'field_type': 'ContactInfo_address', 'question_text': 'Address',
                                  'seq': 1, 'required': False, 'parent_id': -1,
                                  'attrs': {}, 'help_text': ''}},
                    ],
                }],
            }],
        }
        response = self.client.post("/customforms/submit/", json.dumps(form_data),
                                    content_type='application/json',
                                    HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 200)
        self.form = Form.objects.get(title='Linked Address Form')
        email = Field.objects.get(form=self.form, label='Email')
        #   The optional address is left blank
        response = self.client.post(f"/customforms/view/{self.form.id}/", {
            'combo_form-current_step': '0',
            f'question_{email.id}': 'test@example.com',
        })
        self.assertRedirects(response, f"/customforms/success/{self.form.id}/")

    def tearDown(self):
        for form in Form.objects.all():
            DynamicModelHandler(form).purgeDynModel()

    def test_responses_can_be_exported(self):
        response = self.client.get(f'/customforms/exceldata/{self.form.id}/')
        self.assertEqual(response.status_code, 200)


class LinkedFieldPrefillTest(TestCase):
    """
    Linked fields are pre-filled from the user's existing records, so
    submitting the form doesn't blank them out.
    """

    def setUp(self):
        self.admin, _ = ESPUser.objects.get_or_create(username='prefill_admin')
        self.admin.set_password('password')
        self.admin.save()
        self.admin.makeRole('Administrator')
        ContactInfo.objects.create(user=self.admin, e_mail='old@example.com')
        TeacherInfo.objects.create(user=self.admin, college='Harvard')
        self.client.login(username='prefill_admin', password='password')

        def page(seq, ftype, label):
            return {'parent_id': -1, 'seq': seq, 'sections': [{
                'data': {'question_text': '', 'help_text': '', 'seq': 0},
                'fields': [{'data': {'field_type': ftype, 'question_text': label,
                                     'seq': 0, 'required': False, 'parent_id': -1,
                                     'attrs': {}, 'help_text': ''}}],
            }]}

        #   Page seqs needn't be contiguous; wizard steps are numbered by position
        form_data = {
            'title': 'Prefill Form', 'desc': '', 'perms': '',
            'link_type': '-1', 'link_id': -1,
            'success_url': '/formsuccess.html', 'success_message': 'Thank you!',
            'anonymous': False,
            'pages': [page(0, 'ContactInfo_e_mail', 'Email'), page(5, 'TeacherInfo_college', 'College')],
        }
        response = self.client.post("/customforms/submit/", json.dumps(form_data),
                                    content_type='application/json',
                                    HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 200)
        self.form = Form.objects.get(title='Prefill Form')
        self.email = Field.objects.get(form=self.form, label='Email')
        self.college = Field.objects.get(form=self.form, label='College')

    def tearDown(self):
        for form in Form.objects.all():
            DynamicModelHandler(form).purgeDynModel()

    def test_initial_data_is_keyed_by_step(self):
        fh = FormHandler(form=self.form, request=RequestFactory().get('/'), user=self.admin)
        fh.request.user = self.admin
        initial = fh.get_initial_data()
        self.assertEqual(initial['0'][f'question_{self.email.id}'], 'old@example.com')
        self.assertEqual(initial['1'][f'question_{self.college.id}'], 'Harvard')

    def test_form_renders_existing_values(self):
        response = self.client.get(f"/customforms/view/{self.form.id}/")
        self.assertContains(response, 'value="old@example.com"')


class LinkedFieldNewRecordTest(TestCase):
    """
    Answering linked fields creates the user's ContactInfo/TeacherInfo if
    they don't have one yet, and links it to the response.
    """

    def setUp(self):
        self.admin, _ = ESPUser.objects.get_or_create(username='newrecord_admin')
        self.admin.set_password('password')
        self.admin.save()
        self.admin.makeRole('Administrator')
        self.client.login(username='newrecord_admin', password='password')

        form_data = {
            'title': 'New Record Form', 'desc': '', 'perms': '',
            'link_type': '-1', 'link_id': -1,
            'success_url': '/formsuccess.html', 'success_message': 'Thank you!',
            'anonymous': False,
            'pages': [{
                'parent_id': -1, 'seq': 0,
                'sections': [{
                    'data': {'question_text': '', 'help_text': '', 'seq': 0},
                    'fields': [
                        {'data': {'field_type': ftype, 'question_text': label,
                                  'seq': seq, 'required': False, 'parent_id': -1,
                                  'attrs': {}, 'help_text': ''}}
                        for seq, (ftype, label) in enumerate([
                            ('ContactInfo_e_mail', 'Email'), ('TeacherInfo_college', 'College')])
                    ],
                }],
            }],
        }
        response = self.client.post("/customforms/submit/", json.dumps(form_data),
                                    content_type='application/json',
                                    HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 200)
        self.form = Form.objects.get(title='New Record Form')
        self.email = Field.objects.get(form=self.form, label='Email')
        self.college = Field.objects.get(form=self.form, label='College')

    def tearDown(self):
        for form in Form.objects.all():
            DynamicModelHandler(form).purgeDynModel()

    def test_records_are_created_for_the_user(self):
        response = self.client.post(f"/customforms/view/{self.form.id}/", {
            'combo_form-current_step': '0',
            f'question_{self.email.id}': 'new@example.com',
            f'question_{self.college.id}': 'MIT',
        })
        self.assertRedirects(response, f"/customforms/success/{self.form.id}/")

        contact = ContactInfo.objects.get(user=self.admin)
        teacher = TeacherInfo.objects.get(user=self.admin)
        self.assertEqual(contact.e_mail, 'new@example.com')
        self.assertEqual(teacher.college, 'MIT')

        response = DynamicModelHandler(self.form).createDynModel().objects.get(user=self.admin)
        self.assertEqual(response.link_ContactInfo_id, contact.id)
        self.assertEqual(response.link_TeacherInfo_id, teacher.id)

    def test_second_submission_reuses_the_created_record(self):
        for email in ('first@example.com', 'second@example.com'):
            self.client.post(f"/customforms/view/{self.form.id}/", {
                'combo_form-current_step': '0',
                f'question_{self.email.id}': email,
                f'question_{self.college.id}': 'MIT',
            })
        contact = ContactInfo.objects.get(user=self.admin)
        self.assertEqual(contact.e_mail, 'second@example.com')


class LinkedContactInfoIsUsersOwnTest(TestCase):
    """
    Linked ContactInfo fields read and write the user's own contact info, not
    their guardian's or emergency contact's, which are also stored with the
    student as their user.
    """

    def setUp(self):
        self.admin, _ = ESPUser.objects.get_or_create(username='owncontact_admin')
        self.admin.set_password('password')
        self.admin.save()
        self.admin.makeRole('Administrator')

        self.student, _ = ESPUser.objects.get_or_create(username='owncontact_student')
        self.student.set_password('password')
        self.student.save()
        self.student.makeRole('Student')

        #   Created in the order the profile form creates them, so the
        #   emergency contact has the highest id
        self.own = ContactInfo.objects.create(user=self.student, first_name='Stu', last_name='Dent',
                                              e_mail='student@example.com')
        self.guardian = ContactInfo.objects.create(user=self.student, first_name='Gar', last_name='Dian',
                                                   e_mail='guardian@example.com')
        self.emergency = ContactInfo.objects.create(user=self.student, first_name='Emer', last_name='Gency',
                                                    e_mail='emergency@example.com')
        RegistrationProfile.objects.create(user=self.student, contact_user=self.own,
                                           contact_guardian=self.guardian,
                                           contact_emergency=self.emergency)

        self.client.login(username='owncontact_admin', password='password')
        form_data = {
            'title': 'Own Contact Form', 'desc': '', 'perms': '',
            'link_type': '-1', 'link_id': -1,
            'success_url': '/formsuccess.html', 'success_message': 'Thank you!',
            'anonymous': False,
            'pages': [{
                'parent_id': -1, 'seq': 0,
                'sections': [{
                    'data': {'question_text': '', 'help_text': '', 'seq': 0},
                    'fields': [{'data': {'field_type': 'ContactInfo_e_mail', 'question_text': 'Email',
                                         'seq': 0, 'required': False, 'parent_id': -1,
                                         'attrs': {}, 'help_text': ''}}],
                }],
            }],
        }
        response = self.client.post("/customforms/submit/", json.dumps(form_data),
                                    content_type='application/json',
                                    HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 200)
        self.client.logout()
        self.form = Form.objects.get(title='Own Contact Form')
        self.email = Field.objects.get(form=self.form, label='Email')
        self.client.login(username='owncontact_student', password='password')

    def tearDown(self):
        for form in Form.objects.all():
            DynamicModelHandler(form).purgeDynModel()

    def test_form_prefills_the_users_own_email(self):
        response = self.client.get(f"/customforms/view/{self.form.id}/")
        self.assertContains(response, 'value="student@example.com"')
        self.assertNotContains(response, 'emergency@example.com')

    def test_profile_contact_wins_over_newer_unassociated_record(self):
        ContactInfo.objects.create(user=self.student, first_name='Stray', last_name='Record',
                                   e_mail='stray@example.com')
        response = self.client.get(f"/customforms/view/{self.form.id}/")
        self.assertContains(response, 'value="student@example.com"')
        self.assertNotContains(response, 'stray@example.com')

    def test_another_users_contact_on_the_profile_is_not_used(self):
        other_user, _ = ESPUser.objects.get_or_create(username='owncontact_other')
        other = ContactInfo.objects.create(user=other_user, first_name='Oth', last_name='Er',
                                           e_mail='other@example.com')
        profile = RegistrationProfile.objects.get(user=self.student)
        profile.contact_user = other
        profile.save()
        response = self.client.post(f"/customforms/view/{self.form.id}/", {
            'combo_form-current_step': '0',
            f'question_{self.email.id}': 'new@example.com',
        })
        self.assertRedirects(response, f"/customforms/success/{self.form.id}/")
        other.refresh_from_db()
        self.assertEqual(other.e_mail, 'other@example.com')
        self.own.refresh_from_db()
        self.assertEqual(self.own.e_mail, 'new@example.com')

    def test_cached_profile_shows_the_updated_contact(self):
        """The profile page reads the cached profile, so it must see the custom form's change."""
        #   getLastForProgram caches the profile together with its contact_user
        cached = lambda: RegistrationProfile.getLastForProgram(self.student, None).contact_user.e_mail
        self.assertEqual(cached(), 'student@example.com')
        self.client.post(f"/customforms/view/{self.form.id}/", {
            'combo_form-current_step': '0',
            f'question_{self.email.id}': 'new@example.com',
        })
        self.assertEqual(cached(), 'new@example.com')

    def test_submission_updates_only_the_users_own_record(self):
        response = self.client.post(f"/customforms/view/{self.form.id}/", {
            'combo_form-current_step': '0',
            f'question_{self.email.id}': 'new@example.com',
        })
        self.assertRedirects(response, f"/customforms/success/{self.form.id}/")
        for contact, email in ((self.own, 'new@example.com'),
                               (self.guardian, 'guardian@example.com'),
                               (self.emergency, 'emergency@example.com')):
            contact.refresh_from_db()
            self.assertEqual(contact.e_mail, email)
        row = DynamicModelHandler(self.form).createDynModel().objects.get(user=self.student)
        self.assertEqual(row.link_ContactInfo_id, self.own.id)

    def test_without_contact_user_guardian_and_emergency_contacts_are_skipped(self):
        profile = RegistrationProfile.objects.get(user=self.student)
        profile.contact_user = None
        profile.save()
        response = self.client.post(f"/customforms/view/{self.form.id}/", {
            'combo_form-current_step': '0',
            f'question_{self.email.id}': 'new@example.com',
        })
        self.assertRedirects(response, f"/customforms/success/{self.form.id}/")
        for contact, email in ((self.own, 'new@example.com'),
                               (self.guardian, 'guardian@example.com'),
                               (self.emergency, 'emergency@example.com')):
            contact.refresh_from_db()
            self.assertEqual(contact.e_mail, email)


class AnonymousFormLinkedFieldTest(TestCase):
    """
    Anonymous forms can't contain linked fields, since there's no user whose
    records the answers could be stored in.
    """

    def setUp(self):
        self.admin, _ = ESPUser.objects.get_or_create(username='anonlink_admin')
        self.admin.set_password('password')
        self.admin.save()
        self.admin.makeRole('Administrator')
        self.client.login(username='anonlink_admin', password='password')

    def tearDown(self):
        for form in Form.objects.all():
            DynamicModelHandler(form).purgeDynModel()

    def form_data(self, field_types, **extra):
        data = {
            'title': 'Anonymous Form', 'desc': '', 'perms': '',
            'link_type': '-1', 'link_id': -1,
            'success_url': '/formsuccess.html', 'success_message': 'Thank you!',
            'anonymous': True,
            'pages': [{
                'parent_id': -1, 'seq': 0,
                'sections': [{
                    'data': {'question_text': '', 'help_text': '', 'seq': 0, 'parent_id': -1},
                    'fields': [
                        {'data': {'field_type': ftype, 'question_text': ftype,
                                  'seq': seq, 'required': False, 'parent_id': -1,
                                  'attrs': {}, 'help_text': ''}}
                        for seq, ftype in enumerate(field_types)
                    ],
                }],
            }],
        }
        data.update(extra)
        return data

    def post(self, url, data):
        return self.client.post(url, json.dumps(data), content_type='application/json',
                                HTTP_X_REQUESTED_WITH='XMLHttpRequest')

    def test_cannot_create_with_linked_fields(self):
        response = self.post("/customforms/submit/", self.form_data(['textField', 'ContactInfo_e_mail']))
        self.assertEqual(response.status_code, 400)
        self.assertIn('linked', json.loads(response.content)['message'])
        self.assertFalse(Form.objects.filter(title='Anonymous Form').exists())

    def test_can_create_without_linked_fields(self):
        response = self.post("/customforms/submit/", self.form_data(['textField']))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(Form.objects.get(title='Anonymous Form').anonymous)

    def test_cannot_add_linked_fields_to_existing_form(self):
        self.post("/customforms/submit/", self.form_data(['textField']))
        form = Form.objects.get(title='Anonymous Form')
        response = self.post("/customforms/modify/",
                             self.form_data(['ContactInfo_e_mail'], form_id=form.id))
        self.assertEqual(response.status_code, 400)
        self.assertIn('linked', json.loads(response.content)['message'])
        self.assertFalse(Field.objects.filter(form=form, field_type='ContactInfo_e_mail').exists())
