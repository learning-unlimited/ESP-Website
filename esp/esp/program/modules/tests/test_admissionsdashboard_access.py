import json
from unittest.mock import patch

from esp.application.models import StudentProgramApp, StudentClassApp
from esp.program.modules.tests.support.mixins import ModuleHandlerTestMixin
from esp.program.tests import ProgramFrameworkTest
from esp.tests.factories import make_class, make_program
from esp.users.models import Permission


class AdmissionsDashboardAccessTest(ModuleHandlerTestMixin, ProgramFrameworkTest):
    """Which applications teachers and program admins can view and update."""

    def setUp(self, *args, **kwargs):
        super().setUp(*args, **kwargs)
        self.teacher_class = self.teachers[0].getTaughtClassesFromProgram(self.program)[0]
        self.own_app = self.create_class_app(self.students[0], self.teacher_class)
        self.unapproved_apps = [
            self.create_class_app(self.students[1], self.teacher_class, StudentProgramApp.UNREVIEWED),
            self.create_class_app(self.students[2], self.teacher_class, StudentProgramApp.REJECTED),
        ]
        self.other_class_app = self.create_class_app(
            self.students[3], self.teachers[1].getTaughtClassesFromProgram(self.program)[0])
        self.other_program_app = self.create_class_app(
            self.students[0], make_class(make_program(program_type='OtherProgram'), self.teachers[1]))

    def create_class_app(self, student, subject, admin_status=StudentProgramApp.APPROVED):
        program_app = StudentProgramApp.objects.create(
            user=student,
            program=subject.parent_program,
            admin_status=admin_status,
        )
        return StudentClassApp.objects.create(app=program_app, subject=subject, student_preference=1)

    def login_as_program_admin(self):
        """Log in as an admin of self.program only."""
        user = self.login_as('teacher')
        Permission.objects.create(user=user, program=self.program, permission_type='Administer')

    def get_app_ids(self, tl):
        response = self.client.get(self.get_module_url(tl, 'apps/'))
        self.assertEqual(response.status_code, 200)
        return {item['id'] for item in response.json()['apps']}

    def post_changes(self, tl, changes):
        response = self.client.post(self.get_module_url(tl, 'update_apps'), {'changes': json.dumps(changes)})
        self.assertEqual(response.status_code, 200)
        return response.json()['updated']

    def test_teacher_lists_only_approved_own_apps(self):
        self.login_as('teacher')
        for tl in ('teach', 'manage'):
            with self.subTest(tl=tl):
                self.assertEqual(self.get_app_ids(tl), {self.own_app.id})

    def test_admin_lists_all_program_apps(self):
        self.login_as_program_admin()
        approved_ids = {self.own_app.id, self.other_class_app.id}
        self.assertEqual(self.get_app_ids('teach'), approved_ids)
        self.assertEqual(self.get_app_ids('manage'), approved_ids | {app.id for app in self.unapproved_apps})

    def test_teacher_updates_only_approved_own_apps(self):
        hidden_apps = self.unapproved_apps + [self.other_class_app, self.other_program_app]
        self.login_as('teacher')
        for tl in ('teach', 'manage'):
            with self.subTest(tl=tl):
                updated = self.post_changes(
                    tl, {app.id: {'teacher_comment': 'Reviewed'} for app in [self.own_app] + hidden_apps})
                self.assertEqual(updated, [str(self.own_app.id)])
                self.own_app.refresh_from_db()
                self.assertEqual(self.own_app.teacher_comment, 'Reviewed')
                for app in hidden_apps:
                    app.refresh_from_db()
                    self.assertEqual(app.teacher_comment, '')

    def test_admin_updates_only_own_program(self):
        change = {'admin_comment': 'Reviewed', 'decision_action': 'admit'}
        unreviewed_app = self.unapproved_apps[0]
        self.login_as_program_admin()
        updated = self.post_changes('manage', {unreviewed_app.id: change, self.other_program_app.id: change})
        self.assertEqual(updated, [str(unreviewed_app.id)])

        unreviewed_app = StudentClassApp.objects.get(id=unreviewed_app.id)
        self.assertEqual(unreviewed_app.app.admin_comment, 'Reviewed')
        self.assertEqual(unreviewed_app.admission_status, StudentClassApp.ADMITTED)
        other_program_app = StudentClassApp.objects.get(id=self.other_program_app.id)
        self.assertEqual(other_program_app.app.admin_comment, '')
        self.assertEqual(other_program_app.admission_status, StudentClassApp.UNASSIGNED)

    def test_update_skips_invalid_ids(self):
        change = {'teacher_comment': 'Reviewed'}
        self.login_as('teacher')
        updated = self.post_changes('teach', {'999999': change, 'abc': change, self.own_app.id: change})
        self.assertEqual(updated, [str(self.own_app.id)])

    # The base models have no teacher view; only the Formstack proxies do.
    @patch.object(StudentClassApp, 'get_teacher_view', create=True, return_value='Teacher view')
    def test_app_view(self, mock_view):
        def check(tl, visible, hidden):
            for app in visible:
                with self.subTest(tl=tl, visible=app.id):
                    self.assertContains(self.client.get(self.get_module_url(tl, f'app/{app.id}')), 'Teacher view')
            for app in hidden:
                with self.subTest(tl=tl, hidden=app.id):
                    response = self.client.get(self.get_module_url(tl, f'app/{app.id}'))
                    self.assertEqual(response.status_code, 302)

        self.login_as('teacher')
        for tl in ('teach', 'manage'):
            check(tl, [self.own_app], self.unapproved_apps + [self.other_class_app, self.other_program_app])

        self.login_as_program_admin()
        for tl in ('teach', 'manage'):
            check(tl, [self.own_app, self.other_class_app] + self.unapproved_apps, [self.other_program_app])
