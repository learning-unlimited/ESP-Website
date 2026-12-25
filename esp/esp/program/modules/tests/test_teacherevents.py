__author__    = "Individual contributors (see AUTHORS file)"
__date__      = "$DATE$"
__rev__       = "$REV$"
__license__   = "AGPL v.3"
__copyright__ = """
This file is part of the ESP Web Site
Copyright (c) 2024 by the individual contributors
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

import datetime
import re
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.models import Group
from django.core import mail
from django.db import connection
from django.test.utils import CaptureQueriesContext
from unittest.mock import patch
from django.utils import timezone

from esp.cal.models import Event, EventType, install as install_cal
from esp.program.models import Program
from esp.program.modules.base import ProgramModule, ProgramModuleObj
from esp.program.modules.forms.teacherreg import TeacherEventSignupForm
from esp.program.modules.handlers.teachereventsmodule import TeacherEventsModule
from esp.program.tests import ProgramFrameworkTest
from esp.users.models import UserAvailability


class TeacherEventsModuleTest(ProgramFrameworkTest):
    """Module methods (isStep/getTimes/teachers/isCompleted/...) and the
    form-based event_signup GET/POST view."""

    def setUp(self, *args, **kwargs):
        kwargs.update({
            'num_timeslots': 3,
            'timeslot_length': 50,
            'timeslot_gap': 10,
            'num_teachers': 2,
            'classes_per_teacher': 1,
            'sections_per_class': 1,
        })
        super().setUp(*args, **kwargs)

        pm = ProgramModule.objects.get(handler='TeacherEventsModule', module_type='teach')
        self.module = ProgramModuleObj.getFromProgModule(self.program, pm)
        self.module.user = self.teachers[0]

        self.training_type = EventType.objects.create(
            description='Teacher Training',
            is_teacher_type=True,
        )

        self.interview_type = EventType.objects.create(
            description='Teacher Interview',
            is_teacher_type=True,
        )

        self.teacher_group, _ = Group.objects.get_or_create(name='Teacher')

        start = datetime.datetime.now() + datetime.timedelta(days=7)
        end   = start + datetime.timedelta(hours=1)
        self.training_event = Event.objects.create(
            program=self.program,
            event_type=self.training_type,
            start=start,
            end=end,
            short_description='Training slot 1',
            description='Training slot 1',
        )

        self.interview_event = Event.objects.create(
            program=self.program,
            event_type=self.interview_type,
            start=start + datetime.timedelta(hours=2),
            end=start + datetime.timedelta(hours=3),
            short_description='Interview slot 1',
            description='Interview slot 1',
        )

        self.teacher  = self.teachers[0]
        self.teacher2 = self.teachers[1]

    def tearDown(self):
        UserAvailability.objects.filter(event__program=self.program).delete()
        Event.objects.filter(program=self.program,
                              event_type__is_teacher_type=True).delete()
        EventType.objects.filter(is_teacher_type=True).delete()
        super().tearDown()

    def test_isStep_true_when_events_exist(self):
        self.assertTrue(self.module.isStep())

    def test_isStep_false_when_no_events(self):
        Event.objects.filter(program=self.program,
                              event_type__is_teacher_type=True).delete()
        self.assertFalse(self.module.isStep())

    def test_getTimes_returns_correct_events(self):
        training_times  = self.module.getTimes(self.training_type)
        interview_times = self.module.getTimes(self.interview_type)
        self.assertIn(self.training_event, training_times)
        self.assertNotIn(self.interview_event, training_times)
        self.assertIn(self.interview_event, interview_times)
        self.assertNotIn(self.training_event, interview_times)

    def test_getTimes_empty_when_no_events_of_type(self):
        other_type = EventType.objects.create(
            description='Other Type',
            is_teacher_type=True,
        )
        self.assertFalse(self.module.getTimes(other_type).exists())
        other_type.delete()

    def test_teachers_returns_signed_up_teacher(self):
        UserAvailability.objects.create(
            user=self.teacher,
            event=self.training_event,
            role=self.teacher_group,
        )
        teachers_map = self.module.teachers()
        signed_up = teachers_map.get(self.training_type.description)
        self.assertIsNotNone(signed_up)
        self.assertIn(self.teacher, signed_up)

    def test_teachers_excludes_unsigned_teacher(self):
        teachers_map = self.module.teachers()
        for qs in teachers_map.values():
            self.assertNotIn(self.teacher, qs)

    def test_teacherDesc_contains_event_type_description(self):
        desc = self.module.teacherDesc()
        self.assertIn(self.training_type.description, desc)
        self.assertIn(self.interview_type.description, desc)

    def test_entriesByTeacher_empty_before_signup(self):
        entries = self.module.entriesByTeacher(self.teacher)
        for qs in entries.values():
            self.assertFalse(qs.exists())

    def test_entriesByTeacher_populated_after_signup(self):
        UserAvailability.objects.create(
            user=self.teacher,
            event=self.training_event,
            role=self.teacher_group,
        )
        entries = self.module.entriesByTeacher(self.teacher)
        self.assertTrue(entries[self.training_type.description].exists())

    def test_isCompleted_false_before_any_signup(self):
        self.assertFalse(self.module.isCompleted(self.teacher))

    def test_isCompleted_false_when_only_partial_signup(self):
        UserAvailability.objects.create(
            user=self.teacher,
            event=self.training_event,
            role=self.teacher_group,
        )
        self.assertFalse(self.module.isCompleted(self.teacher))

    def test_isCompleted_true_when_all_signed_up(self):
        UserAvailability.objects.create(
            user=self.teacher,
            event=self.training_event,
            role=self.teacher_group,
        )
        UserAvailability.objects.create(
            user=self.teacher,
            event=self.interview_event,
            role=self.teacher_group,
        )
        self.assertTrue(self.module.isCompleted(self.teacher))

    def test_isCompleted_true_when_no_events_exist(self):
        Event.objects.filter(program=self.program,
                              event_type__is_teacher_type=True).delete()
        self.assertTrue(self.module.isCompleted(self.teacher))

    def test_event_signup_get_renders_for_eligible_teacher(self):
        self.assertTrue(
            self.client.login(username=self.teacher.username, password='password'),
            "Couldn't log in as teacher %s" % self.teacher.username,
        )
        response = self.client.get(self.module.get_full_path())
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response,
            'program/modules/teachereventsmodule/event_signup.html',
        )
        self.assertIn(
            ('event_type_%d' % self.training_type.id).encode(),
            response.content,
        )
        self.assertIn(
            ('event_type_%d' % self.interview_type.id).encode(),
            response.content,
        )

    def test_event_signup_get_blocked_for_anonymous_user(self):
        self.client.logout()
        response = self.client.get(self.module.get_full_path())
        self.assertEqual(response.status_code, 302)
        self.assertIn('next=', response['Location'])

    def test_event_signup_get_blocked_for_student(self):
        student = self.students[0]
        self.assertTrue(
            self.client.login(username=student.username, password='password'),
            "Couldn't log in as student %s" % student.username,
        )
        response = self.client.get(self.module.get_full_path())
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'errors/program/notateacher.html')

    def test_event_signup_post_creates_useravailability(self):
        self.assertTrue(
            self.client.login(username=self.teacher.username, password='password'),
            "Couldn't log in as teacher %s" % self.teacher.username,
        )
        post_data = {
            'event_type_%d' % self.training_type.id:  self.training_event.id,
            'event_type_%d' % self.interview_type.id: self.interview_event.id,
        }
        response = self.client.post(self.module.get_full_path(), data=post_data)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            UserAvailability.objects.filter(
                user=self.teacher, event=self.training_event,
            ).exists(),
            "Expected UserAvailability for training event after POST",
        )
        self.assertTrue(
            UserAvailability.objects.filter(
                user=self.teacher, event=self.interview_event,
            ).exists(),
            "Expected UserAvailability for interview event after POST",
        )

    def test_event_signup_post_replaces_previous_selection(self):
        start2 = datetime.datetime.now() + datetime.timedelta(days=8)
        training_event_2 = Event.objects.create(
            program=self.program,
            event_type=self.training_type,
            start=start2,
            end=start2 + datetime.timedelta(hours=1),
            short_description='Training slot 2',
            description='Training slot 2',
        )
        self.assertTrue(
            self.client.login(username=self.teacher.username, password='password'),
        )
        self.client.post(self.module.get_full_path(), data={
            'event_type_%d' % self.training_type.id:  self.training_event.id,
            'event_type_%d' % self.interview_type.id: '',
        })
        self.assertTrue(
            UserAvailability.objects.filter(
                user=self.teacher, event=self.training_event,
            ).exists()
        )
        self.client.post(self.module.get_full_path(), data={
            'event_type_%d' % self.training_type.id:  training_event_2.id,
            'event_type_%d' % self.interview_type.id: '',
        })
        self.assertFalse(
            UserAvailability.objects.filter(
                user=self.teacher, event=self.training_event,
            ).exists(),
            "Old training signup should have been removed on re-signup",
        )
        self.assertTrue(
            UserAvailability.objects.filter(
                user=self.teacher, event=training_event_2,
            ).exists(),
            "New training signup should exist after re-signup",
        )
        training_event_2.delete()

    def test_event_signup_post_with_no_selection_clears_entries(self):
        UserAvailability.objects.create(
            user=self.teacher,
            event=self.training_event,
            role=self.teacher_group,
        )
        self.assertTrue(
            self.client.login(username=self.teacher.username, password='password'),
        )
        post_data = {
            'event_type_%d' % self.training_type.id:  '',
            'event_type_%d' % self.interview_type.id: '',
        }
        response = self.client.post(self.module.get_full_path(), data=post_data)
        self.assertEqual(response.status_code, 302)
        self.assertFalse(
            UserAvailability.objects.filter(
                user=self.teacher,
                event__event_type__in=[self.training_type, self.interview_type],
            ).exists(),
            "All event availabilities should be cleared after submitting empty form",
        )

    def test_event_signup_get_prepopulates_existing_selection(self):
        UserAvailability.objects.create(
            user=self.teacher,
            event=self.training_event,
            role=self.teacher_group,
        )
        self.assertTrue(
            self.client.login(username=self.teacher.username, password='password'),
        )
        response = self.client.get(self.module.get_full_path())
        self.assertEqual(response.status_code, 200)
        self.assertIn(
            str(self.training_event.id).encode(),
            response.content,
            "Expected pre-populated training event id in GET response",
        )

    def test_event_signup_post_preserves_other_program_availability(self):
        """Submitting or clearing event_signup in one program must not delete availability in another."""
        other_program = Program.objects.create(
            name='Other Teacher Events Program',
            url='OtherTeacherEvents/Test1',
            grade_min=7,
            grade_max=12,
        )
        start = datetime.datetime.now() + datetime.timedelta(days=10)
        other_training = Event.objects.create(
            program=other_program,
            event_type=self.training_type,
            start=start,
            end=start + datetime.timedelta(hours=1),
            short_description='Other training slot',
            description='Other training slot',
        )
        other_interview = Event.objects.create(
            program=other_program,
            event_type=self.interview_type,
            start=start + datetime.timedelta(hours=2),
            end=start + datetime.timedelta(hours=3),
            short_description='Other interview slot',
            description='Other interview slot',
        )
        UserAvailability.objects.create(
            user=self.teacher,
            event=other_training,
            role=self.teacher_group,
        )
        UserAvailability.objects.create(
            user=self.teacher,
            event=other_interview,
            role=self.teacher_group,
        )
        pm = ProgramModule.objects.get(handler='TeacherEventsModule', module_type='teach')
        other_module = TeacherEventsModule.objects.create(
            program=other_program,
            module=pm,
            seq=pm.seq,
        )
        self.assertTrue(other_module.isCompleted(self.teacher))

        self.assertTrue(
            self.client.login(username=self.teacher.username, password='password'),
        )
        # 1. Signing up in self.program must not delete other_program availability
        response = self.client.post(self.module.get_full_path(), data={
            'event_type_%d' % self.training_type.id: self.training_event.id,
            'event_type_%d' % self.interview_type.id: self.interview_event.id,
        })
        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            UserAvailability.objects.filter(user=self.teacher, event=self.training_event).exists()
        )
        self.assertTrue(
            UserAvailability.objects.filter(user=self.teacher, event=other_training).exists(),
            "Other program training signup should be preserved on signup",
        )
        self.assertTrue(
            UserAvailability.objects.filter(user=self.teacher, event=other_interview).exists(),
            "Other program interview signup should be preserved on signup",
        )
        self.assertTrue(other_module.isCompleted(self.teacher))

        # 2. Clearing selections in self.program must not delete other_program availability
        clear_response = self.client.post(self.module.get_full_path(), data={
            'event_type_%d' % self.training_type.id: '',
            'event_type_%d' % self.interview_type.id: '',
        })
        self.assertEqual(clear_response.status_code, 302)
        self.assertFalse(
            UserAvailability.objects.filter(
                user=self.teacher, event__program=self.program,
                event__event_type__in=[self.training_type, self.interview_type],
            ).exists()
        )
        self.assertTrue(
            UserAvailability.objects.filter(user=self.teacher, event=other_training).exists(),
            "Other program training signup should be preserved when clearing current program",
        )
        self.assertTrue(
            UserAvailability.objects.filter(user=self.teacher, event=other_interview).exists(),
            "Other program interview signup should be preserved when clearing current program",
        )
        self.assertTrue(other_module.isCompleted(self.teacher))

        # Clean up records not removed by tearDown (which only deletes self.program events)
        UserAvailability.objects.filter(event__program=other_program).delete()
        Event.objects.filter(program=other_program).delete()
        other_module.delete()
        other_program.delete()

    def test_event_signup_errors_are_shown(self):
        """A rejected selection (here, an interview slot another teacher took)
        is reported on the page, outside the hidden form."""
        UserAvailability.objects.create(user=self.teacher2, event=self.interview_event, role=self.teacher_group)
        self.assertTrue(self.client.login(username=self.teacher.username, password='password'))
        response = self.client.post(self.module.get_full_path(), data={
            'event_type_%d' % self.interview_type.id: self.interview_event.id,
        })
        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        alert = re.search(r'<div class="alert alert-danger" role="alert" id="signup-errors">(.*?)</div>', content, re.S)
        self.assertIsNotNone(alert, "Expected a visible error message")
        self.assertIn('That teacher interview time is no longer available', alert.group(1))
        self.assertFalse(UserAvailability.objects.filter(user=self.teacher, event=self.interview_event).exists())

    # Instant sign-up and cancellation from the calendar's details pop-up (event_action)

    def _act(self, event, action, user=None):
        user = user or self.teacher
        self.assertTrue(self.client.login(username=user.username, password='password'))
        return self.client.post('/teach/%s/event_action' % self.program.getUrlBase(),
                                {'event_id': event.id, 'action': action})

    def _future_event(self, event_type, days, description):
        start = datetime.datetime.now() + datetime.timedelta(days=days)
        return Event.objects.create(program=self.program, event_type=event_type, start=start,
                                    end=start + datetime.timedelta(hours=1),
                                    short_description=description, description=description)

    def test_event_action_signs_up(self):
        response = self._act(self.training_event, 'signup')
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()['ok'])
        self.assertTrue(UserAvailability.objects.filter(user=self.teacher, event=self.training_event).exists())

    def test_event_action_replaces_upcoming_signup_of_same_type_only(self):
        past_training = self._sign_up_for_past_training()
        training_2 = self._future_event(self.training_type, 8, 'Training slot 2')
        self._act(self.training_event, 'signup')
        self._act(training_2, 'signup')
        signed_up = set(UserAvailability.objects.filter(user=self.teacher).values_list('event', flat=True))
        self.assertIn(training_2.id, signed_up)
        self.assertNotIn(self.training_event.id, signed_up)
        self.assertIn(past_training.id, signed_up)
        self.assertIn(self.interview_event.id, signed_up)

    def test_event_action_refuses_taken_interview(self):
        UserAvailability.objects.create(user=self.teacher2, event=self.interview_event, role=self.teacher_group)
        response = self._act(self.interview_event, 'signup')
        self.assertEqual(response.status_code, 409)
        self.assertFalse(response.json()['ok'])
        self.assertFalse(UserAvailability.objects.filter(user=self.teacher, event=self.interview_event).exists())

    def test_event_action_cancels(self):
        UserAvailability.objects.create(user=self.teacher, event=self.training_event, role=self.teacher_group)
        response = self._act(self.training_event, 'cancel')
        self.assertEqual(response.status_code, 200)
        self.assertFalse(UserAvailability.objects.filter(user=self.teacher, event=self.training_event).exists())

    def test_event_action_cannot_change_past_signup(self):
        past_training = self._sign_up_for_past_training()
        response = self._act(past_training, 'cancel')
        self.assertEqual(response.status_code, 400)
        self.assertTrue(UserAvailability.objects.filter(user=self.teacher, event=past_training).exists())

    def test_event_action_rejects_bad_requests(self):
        self.assertTrue(self.client.login(username=self.teacher.username, password='password'))
        url = '/teach/%s/event_action' % self.program.getUrlBase()
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(self.client.post(url, {'event_id': 'x', 'action': 'signup'}).status_code, 404)
        self.assertEqual(self.client.post(url, {'event_id': self.training_event.id, 'action': 'x'}).status_code, 400)

    # Confirmations

    def _teacher_emails(self):
        return [m for m in mail.outbox if self.teacher.email in ' '.join(m.to)]

    def test_event_action_emails_teacher(self):
        mail.outbox = []
        self._act(self.training_event, 'signup')
        self._act(self.training_event, 'cancel')
        subjects = [m.subject for m in self._teacher_emails()]
        self.assertEqual(len(subjects), 2)
        self.assertIn('Signed up for Teacher Training: Training slot 1', subjects[0])
        self.assertIn('Cancelled Teacher Training: Training slot 1', subjects[1])
        self.assertIn('https://%s/teach/%s/event_signup' % (settings.DEFAULT_HOST, self.program.getUrlBase()),
                      self._teacher_emails()[0].body)

    def test_multi_line_description_is_one_line_in_subjects(self):
        self.program.director_email = 'director@learningu.org'
        self.program.save()
        Event.objects.filter(pk=self.interview_event.pk).update(description='Interview slot 1\r\nBring a laptop')
        mail.outbox = []
        response = self._act(self.interview_event, 'signup')
        self.assertEqual(response.status_code, 200)
        subjects = [m.subject for m in mail.outbox]
        self.assertEqual(len(subjects), 2, subjects)
        for subject in subjects:
            self.assertTrue(subject.endswith(': Interview slot 1 Bring a laptop'), subject)
        self.assertIn('Interview slot 1\r\nBring a laptop', mail.outbox[0].body)

    def test_multi_line_event_type_name_is_one_line_in_subject(self):
        EventType.objects.filter(pk=self.training_type.pk).update(description='Teacher\nTraining')
        mail.outbox = []
        response = self._act(self.training_event, 'signup')
        self.assertEqual(response.status_code, 200)
        subjects = [m.subject for m in self._teacher_emails()]
        self.assertEqual(len(subjects), 1, subjects)
        self.assertIn('Signed up for Teacher Training: Training slot 1', subjects[0])

    def test_email_shows_end_date_of_multi_day_event(self):
        start = datetime.datetime(2030, 12, 24, 18, 0)
        Event.objects.filter(pk=self.training_event.pk).update(start=start, end=start + timedelta(days=2, hours=1))
        Event.objects.filter(pk=self.interview_event.pk).update(start=start, end=start + timedelta(minutes=30))
        mail.outbox = []
        self._act(self.training_event, 'signup')
        self._act(self.interview_event, 'signup')
        bodies = [m.body for m in self._teacher_emails()]
        self.assertIn('Tuesday, December 24, 2030, 6:00 PM to Thursday, December 26, 2030, 7:00 PM', bodies[0])
        self.assertIn('Tuesday, December 24, 2030, 6:00 PM to 6:30 PM', bodies[1])

    def test_event_signup_form_confirms_changes_only(self):
        self.assertTrue(self.client.login(username=self.teacher.username, password='password'))
        data = {'event_type_%d' % self.training_type.id: self.training_event.id,
                'event_type_%d' % self.interview_type.id: self.interview_event.id}
        mail.outbox = []
        response = self.client.post(self.module.get_full_path(), data=data, follow=True)
        self.assertContains(response, 'Your teacher event sign-ups have been saved.')
        self.assertEqual(len(self._teacher_emails()), 2)
        director_emails = [m for m in mail.outbox if m not in self._teacher_emails()]

        # Saving the same choices again changes nothing, so nobody is emailed again
        mail.outbox = []
        self.client.post(self.module.get_full_path(), data=data)
        self.assertEqual(mail.outbox, [])
        self.assertLessEqual(len(director_emails), 1)

    def test_resaving_form_with_past_signup_sends_no_email(self):
        past_training = self._sign_up_for_past_training()
        mail.outbox = []
        self.client.post(self.module.get_full_path(), data={
            'event_type_%d' % self.training_type.id: past_training.id,
            'event_type_%d' % self.interview_type.id: self.interview_event.id,
        })
        self.assertEqual(mail.outbox, [])

    def test_switching_between_events_at_same_time_is_confirmed(self):
        """Events compare equal by start time, so sign-ups must be compared by event ID."""
        same_time = Event.objects.create(
            program=self.program, event_type=self.training_type,
            start=self.training_event.start, end=self.training_event.end,
            short_description='Training slot 1b', description='Training slot 1b')
        self.assertTrue(self.client.login(username=self.teacher.username, password='password'))
        field = 'event_type_%d' % self.training_type.id
        self.client.post(self.module.get_full_path(), data={field: self.training_event.id})
        mail.outbox = []
        self.client.post(self.module.get_full_path(), data={field: same_time.id})
        subjects = sorted(m.subject for m in self._teacher_emails())
        self.assertEqual(len(subjects), 2)
        self.assertIn('Cancelled Teacher Training: Training slot 1', subjects[0])
        self.assertIn('Signed up for Teacher Training: Training slot 1b', subjects[1])

    def test_event_action_confirms_replaced_signup(self):
        training_2 = self._future_event(self.training_type, 8, 'Training slot 2')
        self._act(self.training_event, 'signup')
        mail.outbox = []
        self._act(training_2, 'signup')
        subjects = sorted(m.subject for m in self._teacher_emails())
        self.assertEqual(len(subjects), 2)
        self.assertIn('Cancelled Teacher Training: Training slot 1', subjects[0])
        self.assertIn('Signed up for Teacher Training: Training slot 2', subjects[1])

    # Overlapping requests

    def test_event_signup_rechecks_interview_slot_when_saving(self):
        """If another teacher takes the interview slot after the form was validated,
        saving refuses it instead of double-booking the slot."""
        UserAvailability.objects.create(user=self.teacher2, event=self.interview_event, role=self.teacher_group)
        self.assertTrue(self.client.login(username=self.teacher.username, password='password'))
        with patch.object(TeacherEventSignupForm, '_slot_is_available', return_value=True):
            response = self.client.post(self.module.get_full_path(), data={
                'event_type_%d' % self.interview_type.id: self.interview_event.id,
            })
        self.assertContains(response, 'That time is taken; please select a different one.')
        self.assertFalse(UserAvailability.objects.filter(user=self.teacher, event=self.interview_event).exists())

    def test_event_action_locks_teacher_and_event(self):
        with CaptureQueriesContext(connection) as queries:
            self._act(self.interview_event, 'signup')
        locks = [q['sql'] for q in queries.captured_queries if 'FOR UPDATE' in q['sql']]
        self.assertTrue(any('users_espuser' in q or 'auth_user' in q for q in locks), locks)
        self.assertTrue(any('cal_event' in q for q in locks), locks)

    def test_event_signup_locks_chosen_training(self):
        """A chosen training is locked too, so it can't be deleted before its sign-up is saved."""
        self.assertTrue(self.client.login(username=self.teacher.username, password='password'))
        with CaptureQueriesContext(connection) as queries:
            self.client.post(self.module.get_full_path(), data={
                'event_type_%d' % self.training_type.id: self.training_event.id,
            })
        locks = [q['sql'] for q in queries.captured_queries if 'FOR UPDATE' in q['sql']]
        self.assertTrue(any('cal_event' in q for q in locks), locks)
        self.assertTrue(UserAvailability.objects.filter(user=self.teacher, event=self.training_event).exists())

    def _clock_passes_event_start_while_locking(self, event, at_lock=1):
        """Patch the handler's clock to read just before the event starts until the
        at_lock-th row lock is taken, and just after it from then on (as if that lock
        had been waited on)."""
        from django.db.models.query import QuerySet
        clock = {'now': event.start - datetime.timedelta(minutes=1), 'locks': 0}
        original = QuerySet.select_for_update

        def lock(qs, *args, **kwargs):
            clock['locks'] += 1
            if clock['locks'] >= at_lock:
                clock['now'] = event.start + datetime.timedelta(minutes=1)
            return original(qs, *args, **kwargs)
        return [patch('esp.program.modules.handlers.teachereventsmodule.timezone.now', lambda: clock['now']),
                patch.object(QuerySet, 'select_for_update', lock)]

    def test_event_action_rechecks_start_after_locking(self):
        UserAvailability.objects.create(user=self.teacher, event=self.training_event, role=self.teacher_group)
        self.assertTrue(self.client.login(username=self.teacher.username, password='password'))
        patches = self._clock_passes_event_start_while_locking(self.training_event)
        with patches[0], patches[1]:
            response = self._act(self.training_event, 'cancel')
        self.assertEqual(response.status_code, 400)
        self.assertTrue(UserAvailability.objects.filter(user=self.teacher, event=self.training_event).exists())

    def test_event_signup_keeps_signup_that_starts_while_saving(self):
        UserAvailability.objects.create(user=self.teacher, event=self.training_event, role=self.teacher_group)
        self.assertTrue(self.client.login(username=self.teacher.username, password='password'))
        patches = self._clock_passes_event_start_while_locking(self.training_event)
        with patches[0], patches[1]:
            self.client.post(self.module.get_full_path(), data={
                'event_type_%d' % self.training_type.id: '',
                'event_type_%d' % self.interview_type.id: '',
            })
        self.assertTrue(UserAvailability.objects.filter(user=self.teacher, event=self.training_event).exists())

    def test_event_signup_keeps_signup_that_starts_while_waiting_on_interview_lock(self):
        UserAvailability.objects.create(user=self.teacher, event=self.training_event, role=self.teacher_group)
        self.assertTrue(self.client.login(username=self.teacher.username, password='password'))
        patches = self._clock_passes_event_start_while_locking(self.training_event, at_lock=2)
        with patches[0], patches[1]:
            self.client.post(self.module.get_full_path(), data={
                'event_type_%d' % self.training_type.id: '',
                'event_type_%d' % self.interview_type.id: self.interview_event.id,
            })
        self.assertTrue(UserAvailability.objects.filter(user=self.teacher, event=self.training_event).exists())
        self.assertTrue(UserAvailability.objects.filter(user=self.teacher, event=self.interview_event).exists())

    def test_event_action_uses_event_as_locked(self):
        """If the event is moved into the past while the request waits for its lock,
        the sign-up can no longer be cancelled."""
        from django.db.models.query import QuerySet
        UserAvailability.objects.create(user=self.teacher, event=self.training_event, role=self.teacher_group)
        original = QuerySet.select_for_update
        moved_start = datetime.datetime.now() - datetime.timedelta(hours=1)

        def lock(qs, *args, **kwargs):
            if qs.model is Event:
                Event.objects.filter(pk=self.training_event.pk).update(
                    start=moved_start, end=moved_start + datetime.timedelta(hours=1))
            return original(qs, *args, **kwargs)
        with patch.object(QuerySet, 'select_for_update', lock):
            response = self._act(self.training_event, 'cancel')
        self.assertEqual(response.status_code, 400)
        self.assertTrue(UserAvailability.objects.filter(user=self.teacher, event=self.training_event).exists())

    def _while_locking_teacher(self, change):
        """Patch row locks so change() runs while the teacher's row is being locked,
        as if another request had changed things while this one waited for the lock."""
        from django.db.models.query import QuerySet
        original = QuerySet.select_for_update

        def lock(qs, *args, **kwargs):
            if qs.model.__name__ == 'ESPUser':
                change()
            return original(qs, *args, **kwargs)
        return patch.object(QuerySet, 'select_for_update', lock)

    def test_event_signup_confirms_event_as_edited_while_saving(self):
        self.assertTrue(self.client.login(username=self.teacher.username, password='password'))
        mail.outbox = []
        for event in (self.training_event, self.interview_event):
            with self.subTest(event=event.short_description):
                rename = lambda: Event.objects.filter(pk=event.pk).update(description='Moved ' + event.description)
                with self._while_locking_teacher(rename):
                    self.client.post(self.module.get_full_path(), data={
                        'event_type_%d' % event.event_type.id: event.id,
                    })
                subjects = [m.subject for m in self._teacher_emails() if 'Signed up for' in m.subject]
                self.assertIn('Moved ' + event.description, subjects[-1])

    def test_event_signup_refuses_event_deleted_while_saving(self):
        self.assertTrue(self.client.login(username=self.teacher.username, password='password'))
        with self._while_locking_teacher(lambda: Event.objects.filter(pk=self.training_event.pk).delete()):
            response = self.client.post(self.module.get_full_path(), data={
                'event_type_%d' % self.training_type.id: self.training_event.id,
            })
        self.assertContains(response, 'That time is no longer offered; please select a different one.')
        self.assertFalse(UserAvailability.objects.filter(user=self.teacher).exists())

    def test_event_action_handles_event_deleted_while_waiting(self):
        with self._while_locking_teacher(lambda: Event.objects.filter(pk=self.training_event.pk).delete()):
            response = self._act(self.training_event, 'signup')
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()['message'], 'That event could not be found.')
        self.assertFalse(UserAvailability.objects.filter(user=self.teacher).exists())

    def _make_not_a_teacher_event(self, event):
        other_type = EventType.objects.create(description='Student Orientation', is_teacher_type=False)
        return lambda: Event.objects.filter(pk=event.pk).update(event_type=other_type)

    def test_event_action_refuses_event_changed_while_waiting(self):
        with self._while_locking_teacher(self._make_not_a_teacher_event(self.training_event)):
            response = self._act(self.training_event, 'signup')
        self.assertEqual(response.status_code, 404)
        self.assertFalse(UserAvailability.objects.filter(user=self.teacher).exists())

    def test_event_signup_refuses_event_changed_while_saving(self):
        self.assertTrue(self.client.login(username=self.teacher.username, password='password'))
        with self._while_locking_teacher(self._make_not_a_teacher_event(self.training_event)):
            response = self.client.post(self.module.get_full_path(), data={
                'event_type_%d' % self.training_type.id: self.training_event.id,
            })
        self.assertContains(response, 'That time is no longer offered; please select a different one.')
        self.assertFalse(UserAvailability.objects.filter(user=self.teacher).exists())

    def test_event_signup_refuses_event_type_no_longer_for_teachers(self):
        """An admin unticking "is teacher type" while the save waits makes its events unavailable."""
        self.assertTrue(self.client.login(username=self.teacher.username, password='password'))
        untick = lambda: EventType.objects.filter(pk=self.training_type.pk).update(is_teacher_type=False)
        with self._while_locking_teacher(untick):
            response = self.client.post(self.module.get_full_path(), data={
                'event_type_%d' % self.training_type.id: self.training_event.id,
            })
        self.assertContains(response, 'That time is no longer offered; please select a different one.')
        self.assertFalse(UserAvailability.objects.filter(user=self.teacher).exists())

    def _while_locking_events(self, change):
        """Patch row locks so change() runs while the events are being locked."""
        from django.db.models.query import QuerySet
        original = QuerySet.select_for_update

        def lock(qs, *args, **kwargs):
            if qs.model is Event:
                change()
            return original(qs, *args, **kwargs)
        return patch.object(QuerySet, 'select_for_update', lock)

    def _move(self, event, start):
        return lambda: Event.objects.filter(pk=event.pk).update(start=start, end=start + timedelta(hours=1))

    def test_unselected_signup_moved_into_past_while_saving_is_kept_quietly(self):
        UserAvailability.objects.create(user=self.teacher, event=self.training_event, role=self.teacher_group)
        self.assertTrue(self.client.login(username=self.teacher.username, password='password'))
        mail.outbox = []
        with self._while_locking_events(self._move(self.training_event, datetime.datetime.now() - timedelta(days=1))):
            self.client.post(self.module.get_full_path(), data={
                'event_type_%d' % self.training_type.id: '',
            })
        self.assertTrue(UserAvailability.objects.filter(user=self.teacher, event=self.training_event).exists())
        self.assertFalse([m for m in self._teacher_emails() if 'Cancelled' in m.subject])

    def test_unselected_signup_moved_into_future_while_saving_is_cancelled_by_email(self):
        UserAvailability.objects.create(user=self.teacher, event=self.training_event, role=self.teacher_group)
        Event.objects.filter(pk=self.training_event.pk).update(
            start=datetime.datetime.now() - timedelta(days=1), end=datetime.datetime.now() - timedelta(hours=23))
        self.assertTrue(self.client.login(username=self.teacher.username, password='password'))
        mail.outbox = []
        with self._while_locking_events(self._move(self.training_event, datetime.datetime.now() + timedelta(days=1))):
            self.client.post(self.module.get_full_path(), data={
                'event_type_%d' % self.training_type.id: '',
            })
        self.assertFalse(UserAvailability.objects.filter(user=self.teacher, event=self.training_event).exists())
        self.assertEqual(len([m for m in self._teacher_emails() if 'Cancelled' in m.subject]), 1)

    def test_unselected_signup_moved_to_another_program_while_saving_is_left_alone(self):
        UserAvailability.objects.create(user=self.teacher, event=self.training_event, role=self.teacher_group)
        other_program = Program.objects.create(grade_min=7, grade_max=12)
        self.assertTrue(self.client.login(username=self.teacher.username, password='password'))
        mail.outbox = []
        move = lambda: Event.objects.filter(pk=self.training_event.pk).update(program=other_program)
        with self._while_locking_events(move):
            self.client.post(self.module.get_full_path(), data={
                'event_type_%d' % self.training_type.id: '',
            })
        self.assertTrue(UserAvailability.objects.filter(user=self.teacher, event=self.training_event).exists())
        self.assertFalse([m for m in self._teacher_emails() if 'Cancelled' in m.subject])

    def test_event_action_deletes_and_emails_the_same_replaced_signups(self):
        """If the replaced sign-up's event is moved into the past just before the deletion runs, the
        sign-up is either deleted with a cancellation email or kept without one, never a mix."""
        from django.db.models.query import QuerySet
        other = self._future_event(self.training_type, 3, 'Training slot 2')
        UserAvailability.objects.create(user=self.teacher, event=other, role=self.teacher_group)
        original = QuerySet.delete
        move = self._move(other, datetime.datetime.now() - timedelta(days=1))

        def delete(qs, *args, **kwargs):
            if qs.model is UserAvailability:
                move()
            return original(qs, *args, **kwargs)
        mail.outbox = []
        with patch.object(QuerySet, 'delete', delete):
            response = self._act(self.training_event, 'signup')
        self.assertEqual(response.status_code, 200)
        kept = UserAvailability.objects.filter(user=self.teacher, event=other).exists()
        emailed = bool([m for m in self._teacher_emails() if 'Cancelled' in m.subject])
        self.assertNotEqual(kept, emailed)

    def test_event_action_replaces_signup_moved_into_its_type_while_waiting(self):
        """A sign-up whose event an admin changes to the new event's type while the request waits is replaced too."""
        other = self._future_event(self.interview_type, 4, 'Interview slot 9')
        UserAvailability.objects.create(user=self.teacher, event=other, role=self.teacher_group)
        mail.outbox = []
        retype = lambda: Event.objects.filter(pk=other.pk).update(event_type=self.training_type)
        with self._while_locking_events(retype):
            response = self._act(self.training_event, 'signup')
        self.assertEqual(response.status_code, 200)
        self.assertFalse(UserAvailability.objects.filter(user=self.teacher, event=other).exists())
        self.assertEqual(len([m for m in self._teacher_emails() if 'Cancelled' in m.subject]), 1)

    # A teacher who already went to a training (now in the past) changes their interview.

    def _sign_up_for_past_training(self):
        start = datetime.datetime.now() - datetime.timedelta(days=2)
        past_training = Event.objects.create(
            program=self.program,
            event_type=self.training_type,
            start=start,
            end=start + datetime.timedelta(hours=1),
            short_description='Past training',
            description='Past training',
        )
        for event in (past_training, self.interview_event):
            UserAvailability.objects.create(user=self.teacher, event=event, role=self.teacher_group)
        self.assertTrue(self.module.isCompleted(self.teacher))
        self.assertTrue(
            self.client.login(username=self.teacher.username, password='password'),
        )
        return past_training

    def _new_interview_slot(self):
        start = datetime.datetime.now() + datetime.timedelta(days=9)
        return Event.objects.create(
            program=self.program,
            event_type=self.interview_type,
            start=start,
            end=start + datetime.timedelta(hours=1),
            short_description='Interview slot 2',
            description='Interview slot 2',
        )

    def _submitted_values(self, content):
        """The values a browser submits for each event type's select: the last
        option marked selected (browsers keep the last one), or '' if none is."""
        values = {}
        for name, options in re.findall(r'<select name="(event_type_\d+)"[^>]*>(.*?)</select>', content, re.S):
            selected = re.findall(r'<option value="([^"]*)"[^>]*\bselected\b', options)
            values[name] = selected[-1] if selected else ''
        return values

    def test_event_signup_form_offers_past_training_signup(self):
        """The form must be able to carry the teacher's existing past training
        sign-up, or saving it drops that sign-up."""
        past_training = self._sign_up_for_past_training()
        content = self.client.get(self.module.get_full_path()).content.decode()
        field = 'event_type_%d' % self.training_type.id
        self.assertEqual(self._submitted_values(content).get(field), str(past_training.id))

    def test_changing_interview_keeps_past_training_signup(self):
        """Resubmitting the form as a browser would, with only the interview
        changed, keeps the past training sign-up and the step completed."""
        past_training = self._sign_up_for_past_training()
        new_interview = self._new_interview_slot()
        content = self.client.get(self.module.get_full_path()).content.decode()
        post_data = self._submitted_values(content)
        post_data['event_type_%d' % self.interview_type.id] = new_interview.id

        response = self.client.post(self.module.get_full_path(), data=post_data)

        self.assertEqual(response.status_code, 302)
        self.assertTrue(UserAvailability.objects.filter(user=self.teacher, event=new_interview).exists())
        self.assertTrue(
            UserAvailability.objects.filter(user=self.teacher, event=past_training).exists(),
            "The past training sign-up should be kept when only the interview changes",
        )
        self.assertTrue(self.module.isCompleted(self.teacher))

    def test_resubmitting_past_training_signup_is_accepted(self):
        """Posting the existing past training sign-up back (as the calendar's
        hidden form would, if it carried it) is saved rather than rejected."""
        past_training = self._sign_up_for_past_training()
        new_interview = self._new_interview_slot()

        response = self.client.post(self.module.get_full_path(), data={
            'event_type_%d' % self.training_type.id: past_training.id,
            'event_type_%d' % self.interview_type.id: new_interview.id,
        })

        self.assertEqual(response.status_code, 302)
        self.assertTrue(UserAvailability.objects.filter(user=self.teacher, event=past_training).exists())
        self.assertTrue(UserAvailability.objects.filter(user=self.teacher, event=new_interview).exists())

    def test_past_signup_cancelled_while_saving_is_not_recreated(self):
        """A started event is only offered as the teacher's own sign-up; if that
        sign-up is cancelled while the form is saved, it isn't put back."""
        past_training = self._sign_up_for_past_training()
        cancel = lambda: UserAvailability.objects.filter(user=self.teacher, event=past_training).delete()
        with self._while_locking_teacher(cancel):
            response = self.client.post(self.module.get_full_path(), data={
                'event_type_%d' % self.training_type.id: past_training.id,
                'event_type_%d' % self.interview_type.id: self.interview_event.id,
            })
        self.assertContains(response, 'That time is no longer offered; please select a different one.')
        self.assertFalse(UserAvailability.objects.filter(user=self.teacher, event=past_training).exists())


    def test_signup_that_starts_while_form_is_built_and_is_cancelled_is_not_recreated(self):
        """An event that starts while the form builds its choices is offered only as
        the teacher's own sign-up, so it isn't put back if that sign-up is cancelled."""
        UserAvailability.objects.create(user=self.teacher, event=self.training_event, role=self.teacher_group)
        self.assertTrue(self.client.login(username=self.teacher.username, password='password'))
        cancel = lambda: UserAvailability.objects.filter(user=self.teacher, event=self.training_event).delete()
        with patch.object(TeacherEventSignupForm, '_slot_too_late', return_value=True), self._while_locking_teacher(cancel):
            response = self.client.post(self.module.get_full_path(), data={
                'event_type_%d' % self.training_type.id: self.training_event.id,
            })
        self.assertContains(response, 'That time is no longer offered; please select a different one.')
        self.assertFalse(UserAvailability.objects.filter(user=self.teacher, event=self.training_event).exists())

    def test_clearing_started_signup_says_it_was_kept(self):
        """Leaving a started sign-up's type blank keeps the sign-up, and the teacher is told so."""
        past_training = self._sign_up_for_past_training()
        kept = 'Your sign-up for %s: Past training had already started, so it was kept.' % self.training_type.description
        response = self.client.post(self.module.get_full_path(), data={
            'event_type_%d' % self.interview_type.id: self.interview_event.id,
        }, follow=True)
        self.assertContains(response, kept)
        self.assertTrue(UserAvailability.objects.filter(user=self.teacher, event=past_training).exists())

        # Resaving with the started sign-up still chosen says nothing about it
        response = self.client.post(self.module.get_full_path(), data={
            'event_type_%d' % self.training_type.id: past_training.id,
            'event_type_%d' % self.interview_type.id: self.interview_event.id,
        }, follow=True)
        self.assertNotContains(response, kept)

    def test_keeping_own_interview_that_another_teacher_shares_saves(self):
        """An interview the teacher already holds can be kept even if someone else
        also holds it (as after an event type is changed to an interview)."""
        for user in (self.teacher, self.teacher2):
            UserAvailability.objects.create(user=user, event=self.interview_event, role=self.teacher_group)
        self.assertTrue(self.client.login(username=self.teacher.username, password='password'))
        response = self.client.post(self.module.get_full_path(), data={
            'event_type_%d' % self.training_type.id: self.training_event.id,
            'event_type_%d' % self.interview_type.id: self.interview_event.id,
        })
        self.assertEqual(response.status_code, 302)
        self.assertTrue(UserAvailability.objects.filter(user=self.teacher, event=self.training_event).exists())
        self.assertTrue(UserAvailability.objects.filter(user=self.teacher, event=self.interview_event).exists())

class TeacherEventsCalendarDataTest(ProgramFrameworkTest):
    """The calendar_data JSON endpoint used by the calendar-based signup UI."""

    def setUp(self):
        super().setUp()
        install_cal()  # Ensure Teacher Interview/Training event types exist

        # Get or create the ProgramModule backing record
        self.module_model, _ = ProgramModule.objects.get_or_create(
            handler='TeacherEventsModule',
            defaults={
                'link_title': 'Teacher Events',
                'admin_title': 'Teacher Events Admin',
                'module_type': 'teach',
                'seq': 20
            }
        )
        # Create the concrete module instance attached to this program
        self.te_module = TeacherEventsModule.objects.create(
            program=self.program,
            module=self.module_model,
            seq=20
        )

        self.teacher = self.teachers[0]
        self.event_types = EventType.teacher_event_types()

    def _url(self):
        return '/teach/%s/calendar_data' % self.program.getUrlBase()

    def test_calendar_data_anonymous_gets_401(self):
        """Anonymous users should receive a 401 JSON error (not an HTML redirect)."""
        self.client.logout()
        response = self.client.get(self._url())
        self.assertEqual(response.status_code, 401)
        data = response.json()
        self.assertIn('error', data)

    def test_calendar_data_student_gets_403(self):
        """Non-teacher authenticated users should receive a 403 JSON error."""
        self.client.login(username=self.students[0].username, password='password')
        response = self.client.get(self._url())
        self.assertEqual(response.status_code, 403)
        data = response.json()
        self.assertIn('error', data)

    def test_calendar_data_content(self):
        """Test the JSON structure and event status flags."""
        self.client.login(username=self.teacher.username, password='password')

        now = timezone.now()

        # 1. Past training event
        past_event = Event.objects.create(
            name='Past Training',
            start=now - timedelta(days=1),
            end=now - timedelta(hours=23),
            short_description='Past',
            description='Past Training',
            event_type=self.event_types['training'],
            program=self.program
        )

        # 2. Future available interview slot
        future_event = Event.objects.create(
            name='Future Interview',
            start=now + timedelta(days=1),
            end=now + timedelta(days=1, hours=1),
            short_description='Future',
            description='Future Interview',
            event_type=self.event_types['interview'],
            program=self.program
        )

        # 3. Full interview slot (taken by another teacher)
        other_teacher = self.teachers[1]
        full_event = Event.objects.create(
            name='Full Interview',
            start=now + timedelta(days=2),
            end=now + timedelta(days=2, hours=1),
            short_description='Full',
            description='Full Interview',
            event_type=self.event_types['interview'],
            program=self.program
        )
        UserAvailability.objects.create(
            user=other_teacher,
            event=full_event,
            role=self.te_module.availability_role()
        )

        response = self.client.get(self._url())
        self.assertEqual(response.status_code, 200)

        data = response.json()
        self.assertIsInstance(data, list)

        # Map by id for easy lookup
        items_by_id = {item['id']: item for item in data}

        self.assertIn(past_event.id, items_by_id)
        self.assertIn(future_event.id, items_by_id)
        self.assertIn(full_event.id, items_by_id)

        self.assertEqual(items_by_id[past_event.id]['extendedProps']['status'], 'past')
        self.assertEqual(items_by_id[future_event.id]['extendedProps']['status'], 'available')
        self.assertEqual(items_by_id[full_event.id]['extendedProps']['status'], 'full')

        # Check required keys are present in each event
        for item in data:
            self.assertIn('id', item)
            self.assertIn('title', item)
            self.assertIn('start', item)
            self.assertIn('end', item)
            self.assertIn('color', item)
            self.assertIn('extendedProps', item)
            self.assertIn('event_type_id', item['extendedProps'])

    def test_calendar_data_is_mine(self):
        """Events the current teacher has signed up for should be marked 'mine'."""
        self.client.login(username=self.teacher.username, password='password')

        now = timezone.now()
        my_event = Event.objects.create(
            name='My Training',
            start=now + timedelta(days=3),
            end=now + timedelta(days=3, hours=1),
            short_description='Mine',
            description='My Training',
            event_type=self.event_types['training'],
            program=self.program
        )
        UserAvailability.objects.create(
            user=self.teacher,
            event=my_event,
            role=self.te_module.availability_role()
        )

        response = self.client.get(self._url())
        self.assertEqual(response.status_code, 200)
        data = response.json()

        my_item = next((item for item in data if item['id'] == my_event.id), None)
        self.assertIsNotNone(my_item, 'Event signed up for by teacher not found in response')
        self.assertEqual(my_item['extendedProps']['status'], 'mine')
        self.assertEqual(my_item['color'], '#28a745')

    def test_calendar_data_empty(self):
        """When no teacher events exist, the response should be an empty list."""
        Event.objects.filter(
            program=self.program,
            event_type__is_teacher_type=True
        ).delete()
        self.client.login(username=self.teacher.username, password='password')
        response = self.client.get(self._url())
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data, [])

    def _custom_event(self, description, days):
        event_type = EventType.objects.create(description=description, is_teacher_type=True)
        now = timezone.now()
        event = Event.objects.create(
            name=description,
            start=now + timedelta(days=days),
            end=now + timedelta(days=days, hours=1),
            short_description=description,
            description='Session 1',
            event_type=event_type,
            program=self.program,
        )
        return event_type, event

    def test_calendar_data_includes_other_teacher_event_types(self):
        """Teacher event types beyond interviews and trainings are shown, titled with their type."""
        self.client.login(username=self.teacher.username, password='password')
        orientation_type, orientation = self._custom_event('Teacher Orientation', 4)

        items_by_id = {item['id']: item for item in self.client.get(self._url()).json()}

        self.assertIn(orientation.id, items_by_id)
        self.assertEqual(items_by_id[orientation.id]['title'], 'Teacher Orientation: Session 1')
        self.assertEqual(items_by_id[orientation.id]['extendedProps']['event_type_id'], orientation_type.id)
        self.assertEqual(items_by_id[orientation.id]['extendedProps']['status'], 'available')

    def test_calendar_data_treats_interview_like_types_as_single_signup(self):
        """Any interview type is single-occupancy in the calendar, as in the sign-up form."""
        self.client.login(username=self.teacher.username, password='password')
        interview_type, follow_up = self._custom_event('Follow-up Interview', 5)
        UserAvailability.objects.create(user=self.teachers[1], event=follow_up,
                                        role=self.te_module.availability_role())

        item = next(i for i in self.client.get(self._url()).json() if i['id'] == follow_up.id)

        self.assertTrue(interview_type.is_interview())
        self.assertEqual(item['extendedProps']['category'], 'interview')
        self.assertEqual(item['extendedProps']['status'], 'full')
