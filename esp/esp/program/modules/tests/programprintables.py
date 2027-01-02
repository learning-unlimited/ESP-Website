__author__    = "Individual contributors (see AUTHORS file)"
__date__      = "$DATE$"
__rev__       = "$REV$"
__license__   = "AGPL v.3"
__copyright__ = """
This file is part of the ESP Web Site
Copyright (c) 2012 by the individual contributors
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
from django.test.client import RequestFactory
from unittest.mock import patch

from esp.program.tests import ProgramFrameworkTest
from esp.program.models  import ClassSubject
from ..handlers.programprintables import *
from ..handlers.programprintables import _parse_int, _parse_id_list

class ProgramPrintablesModuleTest(ProgramFrameworkTest):
    def setUp(self, *args, **kwargs):
        from esp.program.models import Program
        from esp.program.modules.base import ProgramModule, ProgramModuleObj

        # Set up the program -- we want to be sure of these parameters
        kwargs.update({'num_students': 3,})
        super().setUp(*args, **kwargs)

        self.add_student_profiles()
        self.schedule_randomly()
        self.classreg_students()

        # Get and remember the instance of this module
        m = ProgramModule.objects.get(handler='ProgramPrintables', module_type='manage')
        self.moduleobj = ProgramModuleObj.getFromProgModule(self.program, m)

        self.factory = RequestFactory()

        self.all_classes_csv_url = f'/manage/{self.program.getUrlBase()}/all_classes_spreadsheet'

    def _login_admin(self):
        """
        Login admin user
        """
        self.assertTrue(self.client.login(username=self.admins[0].username, password='password'), "Failed to log in admin user.")

    def get_response(self, view_name, user_type, list_name, allow_redirect=False):
        #   Log in an administrator
        self._login_admin()

        self.assertTrue(self.client.login(username=self.admins[0].username, password='password'), "Failed to log in admin user.")

        #   Select users to fetch
        response = self.client.get(f'/manage/{self.program.getUrlBase()}/{view_name}')
        self.assertEqual(response.status_code, 200)
        post_data = {
            'recipient_type': user_type,
            'base_list': list_name,
            'use_checklist': 0,
        }
        response = self.client.post(f'/manage/{self.program.getUrlBase()}/{view_name}', post_data)
        if allow_redirect:
            self.assertEqual(response.status_code, 302)
        else:
            self.assertEqual(response.status_code, 200)
        return response

    def get_userlist_views(self):
        #   Hard-code some views that can be tested using simple teacher/student lists.
        #   Exclude those tested by specialized functions below.
        teacher_views = ['teacherlist', 'teachersbytime', 'teacherschedules']
        student_views = ['studentsbyname', 'emergencycontacts', 'flatstudentschedules', 'studentchecklist', 'student_tickets']
        result = []
        for v in teacher_views:
            result.append((v, 'teachers', 'class_approved'))
        for v in student_views:
            result.append((v, 'students', 'enrolled'))
        return result

    def testAllViewsWithUserList(self):
        #   Specify which basic list of users to use for each printables view.
        view_pairs = self.get_userlist_views()

        #   Test each view in sequence with the appropriate list of users.
        #   Doesn't check correctness; please add separate test functions for that.
        for (view_name, user_type, list_name) in view_pairs:
            self.get_response(view_name, user_type, list_name)

    def testClassRosters(self):
        #   Check that all classes show up on the rosters.
        response = self.get_response('classrosters', 'teachers', 'class_approved')
        self.assertContains(response, '<div class="classtitle">', count=len(self.program.classes()))

    def testSchedules(self):
        response = self.get_response('studentschedules/log', 'students', 'enrolled')
        #   Check that our view returns successfully (or redirects to job status for batch PDF)
        response = self.get_response('studentschedules', 'students', 'enrolled', allow_redirect=True)
        self.assertEqual(response.status_code, 302)
        from esp.program.models import PrintableJob
        job = PrintableJob.objects.filter(program=self.program, job_type='student schedules').first()
        self.assertIsNotNone(job)
        self.assertEqual(response['Location'], f'/manage/{self.program.getUrlBase()}/printable_job_status/{job.id}/')
        #   Check that the actual Latex->PDF schedule generation code runs without error
        students = getattr(self, 'students', [])
        if students:
            from django.test.client import RequestFactory
            req = RequestFactory().get('/')
            req.user = self.admins[0]
            req.session = {}
            pdf_resp = ProgramPrintables.get_student_schedules(req, students, self.program, 'pdf', False)
            self.assertEqual(pdf_resp.status_code, 200)
            self.assertTrue(pdf_resp['Content-Type'].startswith('application/pdf'))

    def test_student_schedule_sort_by_first_class(self):
        students = sorted(self.students)
        StudentRegistration.objects.filter(
            user__in=students, section__parent_class__parent_program=self.program
        ).delete()
        early, late = list(self.program.sections().order_by('id')[:2])
        slots = list(self.program.getTimeSlots().order_by('start'))
        early.meeting_times.set([slots[0]])
        late.meeting_times.set([slots[-1]])
        for section in (early, late):
            section.status = ClassStatus.ACCEPTED
            section.save()
        late.preregister_student(students[0], prereg_verb='Enrolled', fast_force_create=True)
        early.preregister_student(students[2], prereg_verb='Enrolled', fast_force_create=True)

        req = self.factory.get('/', {'sort_by': 'first_class'})
        req.user = self.admins[0]
        req.session = {}
        handler = 'esp.program.modules.handlers.programprintables'
        for file_type, renderer, context_index in (
            ('html', 'render_to_response', 2),
            ('pdf', 'render_to_latex', 1),
        ):
            with self.subTest(file_type=file_type):
                with patch(handler + '.' + renderer, return_value=HttpResponse()) as render:
                    ProgramPrintables.get_student_schedules(req, students, self.program, file_type)
                    order = render.call_args.args[context_index]['students']
                    self.assertEqual(order, [students[2], students[0], students[1]])

        # Students in the same section are ordered by name, and empty schedules remain last.
        early.preregister_student(students[0], prereg_verb='Enrolled', fast_force_create=True)
        with patch(handler + '.render_to_response', return_value=HttpResponse()) as render:
            ProgramPrintables.get_student_schedules(req, list(reversed(students)), self.program, 'html')
            self.assertEqual(render.call_args.args[2]['students'], [students[0], students[2], students[1]])

        req.GET = {}
        with patch(handler + '.render_to_response', return_value=HttpResponse()) as render:
            ProgramPrintables.get_student_schedules(req, students, self.program, 'html')
            self.assertEqual(render.call_args.args[2]['students'], students)

    def test_student_schedule_sort_groups_by_section(self):
        students = sorted(self.students)
        StudentRegistration.objects.filter(
            user__in=students, section__parent_class__parent_program=self.program
        ).delete()
        first, second = [cls.get_sections()[0] for cls in self.program.classes().order_by('id')[:2]]
        slot = self.program.getTimeSlots().order_by('start')[0]
        # Titles are in the opposite order to IDs, to check that titles take priority.
        for section, title in ((first, 'B class'), (second, 'A class')):
            section.parent_class.title = title
            section.parent_class.save()
            section.meeting_times.set([slot])
            section.status = ClassStatus.ACCEPTED
            section.save()
        for student, section in zip(students, (first, second, first)):
            section.preregister_student(student, prereg_verb='Enrolled', fast_force_create=True)

        req = self.factory.get('/', {'sort_by': 'first_class'})
        req.user = self.admins[0]
        req.session = {}
        with patch('esp.program.modules.handlers.programprintables.render_to_response',
                   return_value=HttpResponse()) as render:
            ProgramPrintables.get_student_schedules(req, students, self.program, 'html')
        self.assertEqual(render.call_args.args[2]['students'], [students[1], students[0], students[2]])

    def test_student_schedule_pdf_job_keeps_sort_option(self):
        handler = 'esp.program.modules.handlers.programprintables.'
        # The job must not close the test transaction's connection.
        with patch('django.db.close_old_connections'), patch(handler + 'printable_job_executor.submit') as submit:
            self.get_response('studentschedules?sort_by=first_class', 'students', 'enrolled', allow_redirect=True)
        submit.assert_called_once()
        # Run the submitted job to check that the option reaches the schedule generator.
        run_job, *args = submit.call_args.args
        with patch(handler + 'ProgramPrintables.get_student_schedules', return_value=HttpResponse()) as generate:
            run_job(*args)
        generate.assert_called_once()
        self.assertEqual(generate.call_args.args[0].GET.get('sort_by'), 'first_class')

    def test_active_schedule_jobs_are_separate_by_sort_order(self):
        with patch('esp.program.modules.handlers.programprintables.printable_job_executor.submit') as submit:
            by_name = self.get_response('studentschedules', 'students', 'enrolled', allow_redirect=True)
            by_time = self.get_response('studentschedules?sort_by=first_class', 'students', 'enrolled',
                                        allow_redirect=True)
            repeated = self.get_response('studentschedules?sort_by=first_class', 'students', 'enrolled',
                                         allow_redirect=True)
        self.assertNotEqual(by_name['Location'], by_time['Location'])
        self.assertEqual(by_time['Location'], repeated['Location'])
        self.assertEqual(submit.call_count, 2)

    def testCatalogHandlesUnicode(self):
        self._login_admin()

        cls = self.program.classes()[0]
        cls.class_info = 'Description with unicode: caf\u00e9, pi\u00f1ata, and \u03c0!'
        cls.save()

        tex_request = self.factory.get(
            '/learn/%s/catalog/tex' % self.program.getUrlBase(),
            {'sort_name_list': 'timeblock'},
        )
        tex_request.user = self.admins[0]
        tex_request.session = self.client.session
        tex_response = self.moduleobj.coursecatalog(tex_request, None, None, None, self.moduleobj, 'tex', self.program)
        self.assertEqual(tex_response.status_code, 200)

        tex_content = tex_response.content.decode('utf-8')
        self.assertIn('caf\u00e9', tex_content)
        self.assertIn('pi\u00f1ata', tex_content)
        self.assertIn('\u03c0', tex_content)

        pdf_request = self.factory.get(
            '/learn/%s/catalog/pdf' % self.program.getUrlBase(),
            {'sort_name_list': 'timeblock'},
        )
        pdf_request.user = self.admins[0]
        pdf_request.session = self.client.session
        pdf_response = self.moduleobj.coursecatalog(pdf_request, None, None, None, self.moduleobj, 'pdf', self.program)
        self.assertEqual(pdf_response.status_code, 200)
        self.assertTrue(pdf_response['Content-Type'].startswith('application/pdf'))

    def test_all_classes_spreadsheet_loads(self):
        """
        User must be admin to access the spreadsheet via GET method and that the field selection template
        and form is used.
        """
        self._login_admin()
        response = self.client.get(self.all_classes_csv_url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'program/modules/programprintables/all_classes_select_fields.html')

    def test_all_classes_spreadsheet_invalid_post(self):
        """
        User must be admin to POST to all_classes_spreadsheet. Responses mimetype must be text/csv
        """
        self._login_admin()

        #Test empty form
        response = self.client.post(self.all_classes_csv_url)
        self.assertEqual(response.status_code, 200)
        self.assertFormError(response.context['form'], 'subject_fields', 'This field is required.')

        #Test invalid fieldname
        response = self.client.post(self.all_classes_csv_url, {'subject_fields':['invalid_field']})
        self.assertFormError(
            response.context['form'],
            'subject_fields',
            'Select a valid choice. invalid_field is not one of the available choices.',
        )

    def test_all_classes_spreadsheet_valid_post(self):
        """
        User must be admin to POST to all_classes_spreadsheet. Responses mimetype must be text/csv
        """
        self._login_admin()
        exclude_fields = ['session_count']
        #select all valid fields
        post_data = {'subject_fields':[field.name for field in ClassSubject._meta.fields if field.name not in exclude_fields]}

        response = self.client.post(self.all_classes_csv_url, post_data)
        self.assertEqual(response.status_code, 200)

        self.assertEqual(
            response.get('Content-Disposition'),
            "attachment; filename=all_classes.csv"
        )

    def test_parse_helpers(self):
        """Malformed integers and ID tokens are skipped rather than raising (#6017)."""
        self.assertEqual(_parse_int('7'), 7)
        self.assertEqual(_parse_int('abc', 3), 3)
        self.assertIsNone(_parse_int(None))
        self.assertEqual(_parse_id_list('1, 2,,abc,'), [1, 2])
        self.assertEqual(_parse_id_list(''), [])

    def test_catalog_invalid_sort_and_grade_params(self):
        """catalog() falls back to default sorts and program grades on bad input (#6017)."""
        self._login_admin()
        url = f'/manage/{self.program.getUrlBase()}/catalog'

        response = self.client.get(url, {'first_sort': 'invalid', 'second_sort': '', 'third_sort': 'bogus',
                                         'grade_min': 'abc', 'grade_max': ''})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['sort_name_list'], '')
        self.assertEqual(response.context['grade_min_orig'], self.program.grade_min)
        self.assertEqual(response.context['grade_max_orig'], self.program.grade_max)

        response = self.client.get(url, {'first_sort': 'title', 'grade_min': str(self.program.grade_min + 1)})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['sort_name_list'], 'title')
        self.assertEqual(response.context['grade_min_orig'], self.program.grade_min + 1)

    def test_coursecatalog_invalid_grade_params(self):
        """coursecatalog() ignores non-integer grade filters (#6017)."""
        self._login_admin()
        response = self.client.get(f'/manage/{self.program.getUrlBase()}/coursecatalog/tex',
                                   {'mingrade': 'abc', 'maxgrade': '', 'sort_name_list': 'timeblock'})
        self.assertEqual(response.status_code, 200)

    def test_class_lists_skip_invalid_ids_and_grades(self):
        """classflagdetails(), classesbyFOO() and sectionsbyFOO() drop malformed IDs and grades (#6017)."""
        self._login_admin()
        base = self.program.getUrlBase()
        cls = self.program.classes()[0]
        sec = cls.get_sections()[0]
        clsids = f'{cls.id}, abc,,'

        response = self.client.get(f'/manage/{base}/classflagdetails', {'clsids': clsids, 'all': ''})
        self.assertEqual(response.status_code, 200)
        self.assertEqual([c.id for c in response.context['classes']], [cls.id])

        response = self.client.get(f'/manage/{base}/classesbyid',
                                   {'clsids': clsids, 'grade_min': 'x', 'grade_max': '', 'all': ''})
        self.assertEqual(response.status_code, 200)
        self.assertEqual([c.id for c in response.context['classes']], [cls.id])

        response = self.client.get(f'/manage/{base}/classesbyroom',
                                   {'secids': f'{sec.id},x,', 'clsids': clsids, 'grade_min': 'x', 'all': ''})
        self.assertEqual(response.status_code, 200)
        self.assertEqual([s.id for s in response.context['sections']], [sec.id])


class TestAllClassesSelectionForm(ProgramFrameworkTest):

    def test_empty_field_selection(self):
        """Ensure that at least one selection is required"""
        form = AllClassesSelectionForm(program=self.program)
        self.assertFalse(form.is_valid())

    def test_invalid_field_selection(self):
        """Ensure that form does not accept invalid field names"""
        params = {'subject_fields':['an_invalid_field_name']}
        form = AllClassesSelectionForm(self.program, params)
        self.assertFalse(form.is_valid())

    def test_class_subject_fields_accepted(self):
        """Ensure that field names of ClassSubject are accepted (excluding intentionally excluded fields)"""
        params = {'subject_fields': [field.name for field in ClassSubject._meta.fields
                                     if field.name not in AllClassesFieldConverter.exclude_fields]}
        form = AllClassesSelectionForm(self.program, params)
        self.assertTrue(form.is_valid())

class TestAllClassesFieldConverter(ProgramFrameworkTest):

    def setUp(self, *args, **kwargs):
        super().setUp(*args, **kwargs)
        self.class_subjects = ClassSubject.objects.all()
        self.class_subject_fieldnames = [field.name for field in ClassSubject._meta.fields]
        self.converter = AllClassesFieldConverter(self.program)

    def test_fieldvalue_fakefield(self):
        """
        An invalid field should raise a ValueError
        """
        class_subject = self.class_subjects[0]
        self.assertRaises(ValueError, self.converter.fieldvalue, *[class_subject, 'fake_field'])

    def test_class_subject_fields_accepted(self):
        """
        Verifies that the fields on a class subject instance are formatted
        by the converter.
        """
        class_subject = self.class_subjects[0]
        for fieldname in self.class_subject_fieldnames:
            self.assertEqual(self.converter.fieldvalue(class_subject, fieldname), \
                             getattr(class_subject, fieldname))

    def test_class_subject_teachers_format(self):
        class_subject = self.class_subjects[0]

        teacher_names = [t.name() for t in class_subject.get_teachers()]
        formatted_teachers = [t.strip() for t in self.converter. \
                              fieldvalue(class_subject, 'teachers').split(',')]
        self.assertEqual(set(formatted_teachers), set(teacher_names))

    def test_class_times_format(self):
        class_subject = self.class_subjects[0]
        formatted_times = self.converter.fieldvalue(class_subject, 'times')

        for t in class_subject.friendly_times():
            self.assertIn(t, formatted_times)

    def test_class_rooms_format(self):
        class_subject = self.class_subjects[0]
        formatted_rooms = self.converter.fieldvalue(class_subject, 'rooms')

        for t in class_subject.prettyrooms():
            self.assertIn(t, formatted_rooms)
