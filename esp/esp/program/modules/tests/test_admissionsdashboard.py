import json
from unittest.mock import patch

from django.db import connection
from django.test.utils import CaptureQueriesContext

from esp.application.models import FormstackStudentProgramApp, StudentProgramApp, StudentClassApp
from esp.program.modules.tests.support.mixins import ModuleHandlerTestMixin
from esp.program.tests import ProgramFrameworkTest


class AdmissionsDashboardTest(ModuleHandlerTestMixin, ProgramFrameworkTest):
    """Tests for the AdmissionsDashboard handler."""

    def setUp(self, *args, **kwargs):
        super().setUp(*args, **kwargs)

        self.teacher = self.teachers[0]
        self.teacher_class = self.teacher.getTaughtClassesFromProgram(self.program)[0]
        self.other_class = self.teachers[1].getTaughtClassesFromProgram(self.program)[0]

    def create_class_app(self, student, subject, admin_status=StudentProgramApp.APPROVED):
        program_app = StudentProgramApp.objects.create(
            user=student,
            program=self.program,
            admin_status=admin_status,
        )
        return StudentClassApp.objects.create(app=program_app, subject=subject, student_preference=1)

    def get_apps(self, tl, extra=''):
        response = self.client.get(self.get_module_url(tl, f'apps/{extra}'))
        self.assertEqual(response.status_code, 200)
        return {item['id']: item for item in response.json()['apps']}

    def post_changes(self, tl, changes):
        response = self.client.post(self.get_module_url(tl, 'update_apps'), {'changes': json.dumps(changes)})
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_admissions_page_lists_classes_by_role(self):
        """Teachers can pick from their own classes; admins from all classes."""
        self.login_as('teacher')
        response = self.client.get(self.get_module_url('teach', 'admissions'))
        self.assertEqual(response.status_code, 200)
        self.assertCountEqual(response.context['classes'], self.teacher.getTaughtClassesFromProgram(self.program))

        self.login_as('admin')
        response = self.client.get(self.get_module_url('manage', 'admissions'))
        self.assertEqual(response.status_code, 200)
        self.assertCountEqual(response.context['classes'], self.program.classes())

    def test_students_are_denied(self):
        """Students cannot list or update applications."""
        class_app = self.create_class_app(self.students[0], self.teacher_class)
        self.login_as('student')

        response = self.client.get(self.get_module_url('teach', 'apps'))
        self.assertTemplateUsed(response, 'errors/program/notateacher.html')

        response = self.client.post(
            self.get_module_url('teach', 'update_apps'),
            {'changes': json.dumps({class_app.id: {'teacher_comment': 'Let me in'}})},
        )
        self.assertTemplateUsed(response, 'errors/program/notateacher.html')
        class_app.refresh_from_db()
        self.assertEqual(class_app.teacher_comment, '')

    def test_teacher_apps_only_show_approved_own_classes(self):
        """Teachers see approved applications for their own classes only."""
        approved_app = self.create_class_app(self.students[0], self.teacher_class)
        self.create_class_app(self.students[1], self.teacher_class, StudentProgramApp.UNREVIEWED)
        self.create_class_app(self.students[2], self.teacher_class, StudentProgramApp.REJECTED)
        self.create_class_app(self.students[3], self.other_class)

        self.login_as('teacher')
        apps = self.get_apps('teach')
        self.assertEqual(set(apps), {approved_app.id})
        self.assertNotIn('admin_status', apps[approved_app.id])
        self.assertNotIn('admin_comment', apps[approved_app.id])
        self.assertNotIn('decision_status', apps[approved_app.id])

    def test_admin_manage_apps_include_all_statuses(self):
        """Admins see applications of every status in manage mode only."""
        statuses = [StudentProgramApp.UNREVIEWED, StudentProgramApp.APPROVED, StudentProgramApp.REJECTED]
        class_apps = [
            self.create_class_app(student, self.teacher_class, status)
            for student, status in zip(self.students, statuses)
        ]

        self.login_as('admin')
        apps = self.get_apps('manage')
        self.assertEqual(
            {app_id: app['admin_status'] for app_id, app in apps.items()},
            {class_app.id: status for class_app, status in zip(class_apps, statuses)},
        )
        self.assertEqual(set(self.get_apps('teach')), {class_apps[1].id})

    def test_apps_filters_by_class(self):
        """A class id in the URL limits the results to that class."""
        class_app = self.create_class_app(self.students[0], self.teacher_class)
        self.create_class_app(self.students[1], self.other_class)

        self.login_as('admin')
        self.assertEqual(set(self.get_apps('manage', self.teacher_class.id)), {class_app.id})
        self.assertEqual(self.get_apps('manage', 'abc'), {})

    def test_admin_manage_apps_show_admitted_and_waitlisted_classes(self):
        """Manage mode displays admitted and waitlisted class decisions."""
        admitted_app = self.create_class_app(self.students[0], self.teacher_class)
        waitlisted_app = StudentClassApp.objects.create(
            app=admitted_app.app,
            subject=self.other_class,
            student_preference=2,
        )
        second_waitlisted_app = StudentClassApp.objects.create(
            app=admitted_app.app,
            subject=self.teacher.getTaughtClassesFromProgram(self.program)[1],
            student_preference=3,
        )
        admitted_app.admit()
        waitlisted_app.waitlist()
        second_waitlisted_app.waitlist()

        self.login_as('admin')
        apps = self.get_apps('manage')
        expected = (f'Admitted: {self.teacher_class.title}\nWaitlisted: {self.other_class.title}\n'
                    f'Waitlisted: {second_waitlisted_app.subject.title}')
        for class_app in (admitted_app, waitlisted_app, second_waitlisted_app):
            self.assertEqual(apps[class_app.id]['decision_status'], expected)

        # Decisions belonging to the same application remain visible even
        # when the other class choices are excluded from the listing.
        filtered_apps = self.get_apps('manage', self.other_class.id)
        self.assertEqual(filtered_apps, {waitlisted_app.id: apps[waitlisted_app.id]})

    def test_filtered_apps_ignore_invalid_decisions_on_unlisted_applications(self):
        listed_app = self.create_class_app(self.students[0], self.teacher_class)
        unlisted_app = self.create_class_app(self.students[1], self.other_class)
        StudentClassApp.objects.filter(pk=unlisted_app.pk).update(admission_status=StudentClassApp.ADMITTED)
        StudentClassApp.objects.create(
            app=unlisted_app.app,
            subject=self.teacher.getTaughtClassesFromProgram(self.program)[1],
            student_preference=2,
            admission_status=StudentClassApp.ADMITTED,
        )

        self.login_as('admin')
        apps = self.get_apps('manage', self.teacher_class.id)
        self.assertEqual(set(apps), {listed_app.id})
        self.assertEqual(apps[listed_app.id]['decision_status'], '')
        # Keep the existing assertion for inconsistent decisions on an app
        # that is actually included in the listing.
        with self.assertRaises(AssertionError):
            self.get_apps('manage', self.other_class.id)

    def test_formstack_apps_response_fields_are_preserved(self):
        student = self.students[0]
        student.first_name = 'Ada'
        student.last_name = ''
        student.save(update_fields=['first_name', 'last_name'])
        program_app = FormstackStudentProgramApp.objects.create(
            user=student, program=self.program, admin_status=StudentProgramApp.APPROVED,
            admin_comment='Approved by admin',
        )
        class_app = StudentClassApp.objects.create(
            app=program_app, subject=self.teacher_class, student_preference=1,
            teacher_rating=StudentClassApp.GREEN, teacher_ranking=2, teacher_comment='Reviewed',
        )
        expected = {
            'id': class_app.id,
            'user': {'id': student.id, 'name': student.name()},
            'subject': {'id': self.teacher_class.id, 'title': self.teacher_class.title},
            'teacher_rating': StudentClassApp.GREEN,
            'teacher_ranking': 2,
            'teacher_comment': 'Reviewed',
            'student_preference': 1,
        }
        self.login_as('teacher')
        self.assertEqual(self.get_apps('teach'), {class_app.id: expected})

        self.login_as('admin')
        expected.update(admin_status=StudentProgramApp.APPROVED,
                        admin_comment='Approved by admin', decision_status='')
        self.assertEqual(self.get_apps('manage'), {class_app.id: expected})

    def test_apps_query_count_does_not_grow_with_application_count(self):
        def add_application(student):
            class_app = self.create_class_app(student, self.teacher_class)
            StudentClassApp.objects.create(
                app=class_app.app, subject=self.other_class, student_preference=2,
                admission_status=StudentClassApp.WAITLIST,
            )

        def measure(role, tl):
            self.login_as(role)
            self.get_apps(tl)  # Warm up session, permissions and module caches.
            with CaptureQueriesContext(connection) as queries:
                apps = self.get_apps(tl)
            tables = (StudentClassApp._meta.db_table, StudentProgramApp._meta.db_table)
            app_queries = sum(any(table in query['sql'] for table in tables)
                              for query in queries.captured_queries)
            return len(apps), len(queries), app_queries

        add_application(self.students[0])
        cases = [('teacher', 'teach', 1, 1), ('admin', 'manage', 2, 2)]
        small = {}
        for role, tl, rows_per_app, _ in cases:
            count, total_queries, app_queries = measure(role, tl)
            self.assertEqual(count, rows_per_app)
            small[role] = (total_queries, app_queries)

        for student in self.students[1:]:
            add_application(student)

        for role, tl, rows_per_app, query_budget in cases:
            with self.subTest(role=role):
                count, total_queries, app_queries = measure(role, tl)
                self.assertEqual(count, len(self.students) * rows_per_app)
                self.assertLessEqual(total_queries, small[role][0] + 2)
                self.assertLessEqual(app_queries, small[role][1])
                self.assertLessEqual(app_queries, query_budget)

    def test_update_apps_skips_unauthorized_class_applications(self):
        """Teachers can only update applications to their own classes."""
        own_app = self.create_class_app(self.students[0], self.teacher_class)
        unauthorized_app = self.create_class_app(self.students[1], self.other_class)
        change = {
            'teacher_rating': StudentClassApp.GREEN,
            'teacher_ranking': 1,
            'teacher_comment': 'Reviewed by teacher',
        }

        self.login_as('teacher')
        result = self.post_changes(
            'teach',
            {own_app.id: change, unauthorized_app.id: change},
        )
        self.assertEqual(result, {'success': 1, 'updated': [str(own_app.id)]})

        own_app.refresh_from_db()
        self.assertEqual(own_app.teacher_rating, StudentClassApp.GREEN)
        self.assertEqual(own_app.teacher_ranking, 1)
        self.assertEqual(own_app.teacher_comment, 'Reviewed by teacher')
        unauthorized_app.refresh_from_db()
        self.assertIsNone(unauthorized_app.teacher_rating)
        self.assertIsNone(unauthorized_app.teacher_ranking)
        self.assertEqual(unauthorized_app.teacher_comment, '')

    def test_update_apps_ignores_admin_fields_from_teachers(self):
        """Teachers cannot change the admin review or the admission decision."""
        class_app = self.create_class_app(self.students[0], self.teacher_class)

        self.login_as('teacher')
        for tl in ('teach', 'manage'):
            with self.subTest(tl=tl):
                self.post_changes(tl, {class_app.id: {
                    'admin_status': StudentProgramApp.REJECTED,
                    'admin_comment': 'Not an admin',
                    'decision_action': 'admit',
                }})
                class_app = StudentClassApp.objects.get(id=class_app.id)
                self.assertEqual(class_app.app.admin_status, StudentProgramApp.APPROVED)
                self.assertEqual(class_app.app.admin_comment, '')
                self.assertEqual(class_app.admission_status, StudentClassApp.UNASSIGNED)

    def test_update_apps_applies_admin_changes(self):
        """Admins can review applications and make admission decisions."""
        class_app = self.create_class_app(self.students[0], self.teacher_class, StudentProgramApp.UNREVIEWED)

        self.login_as('admin')
        for action, admission_status in [
            ('admit', StudentClassApp.ADMITTED),
            ('unadmit', StudentClassApp.UNASSIGNED),
            ('waitlist', StudentClassApp.WAITLIST),
        ]:
            with self.subTest(action=action):
                self.post_changes('manage', {class_app.id: {
                    'admin_status': StudentProgramApp.APPROVED,
                    'admin_comment': action,
                    'decision_action': action,
                }})
                class_app = StudentClassApp.objects.get(id=class_app.id)
                self.assertEqual(class_app.app.admin_status, StudentProgramApp.APPROVED)
                self.assertEqual(class_app.app.admin_comment, action)
                self.assertEqual(class_app.admission_status, admission_status)

    def test_update_apps_rejects_missing_or_invalid_data(self):
        """Missing or malformed changes are reported as errors."""
        self.login_as('teacher')
        url = self.get_module_url('teach', 'update_apps')
        self.assertEqual(self.client.post(url).json(), {'success': 0, 'error': 'Missing changes data'})
        self.assertEqual(
            self.client.post(url, {'changes': '{'}).json(),
            {'success': 0, 'error': 'Invalid JSON data'},
        )

    def test_update_apps_skips_unknown_ids(self):
        """Unknown ids don't block the remaining updates."""
        class_app = self.create_class_app(self.students[0], self.teacher_class)
        change = {'teacher_comment': 'Reviewed'}

        self.login_as('teacher')
        result = self.post_changes(
            'teach',
            {'999999': change, class_app.id: change},
        )
        self.assertEqual(result['updated'], [str(class_app.id)])

    # The base models have no teacher view; only the Formstack proxies do.
    @patch.object(StudentClassApp, 'get_teacher_view', create=True, return_value='Teacher view')
    def test_app_view_permissions(self, mock_view):
        """An application is shown only to those who may review it."""
        own_app = self.create_class_app(self.students[1], self.teacher_class)
        other_app = self.create_class_app(self.students[3], self.other_class)
        core_url = self.get_module_url('teach', 'teacherreg')

        self.login_as('teacher')
        self.assertContains(self.client.get(self.get_module_url('teach', f'app/{own_app.id}')), 'Teacher view')
        for extra in (other_app.id, 999999, 'abc'):
            with self.subTest(extra=extra):
                self.assertRedirects(
                    self.client.get(self.get_module_url('teach', f'app/{extra}')), core_url, fetch_redirect_response=False)

        self.login_as('admin')
        self.assertContains(self.client.get(self.get_module_url('teach', f'app/{other_app.id}')), 'Teacher view')
