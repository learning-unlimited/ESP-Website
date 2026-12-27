from datetime import timedelta

from esp.cal.models import Event
from esp.program.models import RegistrationType, StudentRegistration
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
        self.url = f'/learn/{self.program.getUrlBase()}/classchangerequest'

    def _login(self, user):
        self.assertTrue(self.client.login(username=user.username, password='password'))

    def _get_form(self, user):
        self._login(user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        return response.context['form']

    def test_choices_display_scheduled_blocks_and_times(self):
        for user in (self.student, self.admins[0]):
            with self.subTest(user=user.username):
                form = self._get_form(user)
                choices = dict(form.fields['timeslot_1'].choices)
                for section, details in (
                    (self.single, '1 block; Sun 7:05am--7:55am'),
                    (self.multi, '2 blocks; Sun 7:05am--8:55am'),
                ):
                    code = section.emailcode()
                    self.assertEqual(choices[code], f'{code}: {section.title()} ({details})')
                self.assertEqual(choices['0'], "I'm happy with my current enrollment.")
                self.assertNotIn(self.multi.emailcode(), dict(form.fields['timeslot_2'].choices))

    def test_section_listed_under_earliest_block(self):
        # Created and assigned last, so an unsorted query returns it last
        first = self.program.getTimeSlots()[0]
        earliest = Event.objects.create(
            program=self.program,
            event_type=self.event_type,
            start=first.start - timedelta(hours=1),
            end=first.end - timedelta(hours=1),
        )
        self.multi.meeting_times.add(earliest)

        fields = self._get_form(self.student).fields

        code = self.multi.emailcode()
        self.assertEqual([name for name, field in fields.items() if code in dict(field.choices)], ['timeslot_1'])
        self.assertIn('(3 blocks; ', dict(fields['timeslot_1'].choices)[code])

    def test_existing_request_is_still_selected(self):
        relationship, _ = RegistrationType.objects.get_or_create(name='Request', category='student')
        StudentRegistration.objects.create(user=self.student, section=self.multi, relationship=relationship)

        form = self._get_form(self.student)

        self.assertEqual(form.fields['timeslot_1'].initial, self.multi.emailcode())

    def test_request_submission_still_uses_section_code(self):
        self._login(self.student)

        response = self.client.post(self.url, {
            'timeslot_1': self.multi.emailcode(),
            'timeslot_2': '0',
        })

        self.assertRedirects(response, self.url + '/?success', fetch_redirect_response=False)
        self.assertTrue(StudentRegistration.valid_objects().filter(
            user=self.student, section=self.multi, relationship__name='Request').exists())
