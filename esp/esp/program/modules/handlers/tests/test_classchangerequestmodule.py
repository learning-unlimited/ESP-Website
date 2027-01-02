from types import SimpleNamespace
from unittest.mock import patch

from django.test import RequestFactory

from esp.program.models import RegistrationType, StudentRegistration
from esp.program.modules.handlers.classchangerequestmodule import ClassChangeRequestModule
from esp.program.tests import ProgramFrameworkTest


class ClassChangeRequestTests(ProgramFrameworkTest):
    def setUp(self):
        super().setUp(
            num_timeslots=2,
            num_teachers=1,
            classes_per_teacher=2,
            num_students=1,
        )
        self.add_user_profiles()
        self.student = self.students[0]
        self.single, self.multi = self.program.sections().order_by('id')
        timeslots = list(self.program.getTimeSlots())
        self.single.assign_meeting_times(timeslots[:1])
        self.multi.assign_meeting_times(timeslots)
        self.factory = RequestFactory()
        self.module = SimpleNamespace(baseDir=lambda: '')
        self.view = ClassChangeRequestModule.classchangerequest.method

    def _call(self, request, user):
        request.user = user
        return self.view(self.module, request, None, None, None, None, None, self.program)

    def _get_form(self, user):
        request = self.factory.get('/learn/classchangerequest')
        with patch('esp.program.modules.handlers.classchangerequestmodule.render_to_response') as render:
            self._call(request, user)
        return render.call_args.args[2]['form']

    def test_choices_display_scheduled_blocks_and_times(self):
        for user in (self.student, self.admins[0]):
            with self.subTest(user=user.username):
                form = self._get_form(user)
                choices = dict(form.fields['timeslot_1'].choices)
                for section, blocks in ((self.single, '1 block'), (self.multi, '2 blocks')):
                    code = section.emailcode()
                    times = ', '.join(section.friendly_times())
                    self.assertEqual(choices[code], f'{code}: {section.title()} ({blocks}; {times})')
                self.assertEqual(choices['0'], "I'm happy with my current enrollment.")
                self.assertNotIn(self.multi.emailcode(), dict(form.fields['timeslot_2'].choices))

    def test_existing_request_is_still_selected(self):
        relationship, _ = RegistrationType.objects.get_or_create(name='Request', category='student')
        StudentRegistration.objects.create(user=self.student, section=self.multi, relationship=relationship)

        form = self._get_form(self.student)

        self.assertEqual(form.fields['timeslot_1'].initial, self.multi.emailcode())

    def test_request_submission_still_uses_section_code(self):
        request = self.factory.post('/learn/classchangerequest', {
            'timeslot_1': self.multi.emailcode(),
            'timeslot_2': '0',
        })

        response = self._call(request, self.student)

        self.assertEqual(response.status_code, 302)
        self.assertTrue(StudentRegistration.valid_objects().filter(
            user=self.student, section=self.multi, relationship__name='Request').exists())
