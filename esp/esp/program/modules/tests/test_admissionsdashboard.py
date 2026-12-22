import json
from unittest.mock import patch

from esp.application.models import StudentProgramApp, StudentClassApp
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
        admitted_app.admit()
        waitlisted_app.waitlist()

        self.login_as('admin')
        apps = self.get_apps('manage')
        self.assertEqual(
            apps[admitted_app.id]['decision_status'],
            f'Admitted: {self.teacher_class.title}\nWaitlisted: {self.other_class.title}',
        )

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
