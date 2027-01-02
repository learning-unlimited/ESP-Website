"""
Behavioral tests for LotteryStudentRegModule
(esp/program/modules/handlers/lotterystudentregmodule.py).

LotteryStudentRegTest (studentregmodules.py) already covers students() and
isCompleted(). This file adds tests for the HTTP-layer views: timeslots_json()
and viewlotteryprefs().

Refs: #3780, #3773
"""

import json

from esp.program.models import StudentRegistration, RegistrationType
from esp.program.modules.tests.support import ModuleHandlerTestMixin
from esp.program.tests import ProgramFrameworkTest


class LotteryTimeslotsJsonTest(ModuleHandlerTestMixin, ProgramFrameworkTest):
    """Tests for timeslots_json() — the JSON endpoint serving the lottery UI."""

    def _url(self):
        return self.get_module_url('learn', 'timeslots_json')

    def test_timeslots_json_returns_200(self):
        """timeslots_json() is publicly accessible and returns 200."""
        # no_auth decorator — no login required
        response = self.client.get(self._url())
        self.assertEqual(response.status_code, 200)

    def test_timeslots_json_content_type(self):
        """Response is JSON."""
        response = self.client.get(self._url())
        self.assertIn('application/json', response.get('Content-Type', ''))

    def test_timeslots_json_returns_list_of_id_name_pairs(self):
        """Response body is a JSON array of [id, short_description] pairs."""
        response = self.client.get(self._url())
        data = json.loads(response.content)
        self.assertIsInstance(data, list)
        for item in data:
            self.assertEqual(len(item), 2, 'Each timeslot entry should be [id, short_description]')
            self.assertIsInstance(item[0], int)
            self.assertIsInstance(item[1], str)

    def test_timeslots_json_matches_program_timeslots(self):
        """Returned timeslot IDs match the program's getTimeSlotList()."""
        response = self.client.get(self._url())
        data = json.loads(response.content)
        returned_ids = [item[0] for item in data]
        # Sort timeslots by start time, then extract IDs
        timeslots = sorted(self.program.getTimeSlotList(), key=lambda ts: ts.start)
        expected_ids = [ts.id for ts in timeslots]
        self.assertEqual(returned_ids, expected_ids)


class LotteryViewPrefsTest(ModuleHandlerTestMixin, ProgramFrameworkTest):
    """Tests for viewlotteryprefs() — shows a student's priority/interested SRs."""

    def setUp(self):
        super().setUp()
        self.add_user_profiles()
        self.schedule_randomly()
        self.student = self.students[0]
        self.priority_rt, _ = RegistrationType.objects.get_or_create(
            name='Priority/1', defaults={'category': 'student'}
        )

    def _url(self):
        return self.get_module_url('learn', 'viewlotteryprefs')

    def test_unauthenticated_redirects(self):
        """Unauthenticated GET redirects to login (302)."""
        self.client.logout()
        response = self.client.get(self._url())
        self.assertEqual(response.status_code, 302)

    def test_student_with_priority_sees_registration(self):
        """Student with a Priority/1 SR sees it in viewlotteryprefs context."""
        section = self.program.sections().filter(
            meeting_times__isnull=False
        ).first()
        if section is None:
            self.skipTest('No scheduled section available')

        StudentRegistration.objects.create(
            user=self.student,
            section=section,
            relationship=self.priority_rt,
        )
        self.client.login(username=self.student.username, password='password')
        response = self.client.get(self._url())
        self.assertEqual(response.status_code, 200)
        self.assertFalse(
            response.context.get('pempty', True),
            'pempty should be False when student has Priority/1 registrations'
        )


class LotterySubmitModeConsistencyTest(ModuleHandlerTestMixin, ProgramFrameworkTest):
    """Ensure lotterystudentreg() and lsr_submit() agree on plain vs HSSP lottery mode."""

    def setUp(self):
        super().setUp(num_students=1, num_teachers=3, classes_per_teacher=2)
        self.add_student_profiles()
        self.schedule_randomly()
        self.student = self.students[0]
        self.client.login(username=self.student.username, password='password')

    def _page_url(self):
        return self.get_module_url('learn', 'lotterystudentreg')

    def _submit_url(self):
        return self.get_module_url('learn', 'lsr_submit')

    def test_plain_lottery_saves_with_default_priority_limit(self):
        """With use_priority=False and priority_limit>1, plain page and plain submit both run."""
        scrmi = self.program.studentclassregmoduleinfo
        scrmi.use_priority = False
        scrmi.priority_limit = 3
        scrmi.save()
        self.assertFalse(self.program.useHSSPLottery())

        page_resp = self.client.get(self._page_url())
        self.assertEqual(page_resp.status_code, 200)
        self.assertTemplateUsed(
            page_resp,
            'program/modules/lotterystudentregmodule/student_reg_splash.html',
        )

        sections = list(
            self.program.sections().filter(meeting_times__isnull=False).distinct()[:2]
        )
        self.assertGreaterEqual(len(sections), 2)
        sec_flag, sec_interest = sections[0], sections[1]

        submit_resp = self.client.post(
            self._submit_url(),
            {'json_data': json.dumps({f'flag_{sec_flag.id}': True, str(sec_interest.id): True})},
        )
        self.assertEqual(submit_resp.status_code, 200)
        self.assertEqual(json.loads(submit_resp.content), [])
        self.assertTrue(
            StudentRegistration.valid_objects().filter(
                user=self.student, section=sec_flag, relationship__name='Priority/1',
            ).exists()
        )
        self.assertTrue(
            StudentRegistration.valid_objects().filter(
                user=self.student, section=sec_interest, relationship__name='Interested',
            ).exists()
        )

        # Verify lottery_preferences JSON endpoint returns plain-lottery fields for reloading
        prefs_resp = self.client.get(self.get_module_url('json', 'lottery_preferences'))
        self.assertEqual(prefs_resp.status_code, 200)
        prefs_by_id = {entry['id']: entry for entry in json.loads(prefs_resp.content)['sections']}
        self.assertTrue(prefs_by_id[sec_flag.id]['lottery_priority'])
        self.assertFalse(prefs_by_id[sec_flag.id]['lottery_interested'])
        self.assertTrue(prefs_by_id[sec_interest.id]['lottery_interested'])
        self.assertFalse(prefs_by_id[sec_interest.id]['lottery_priority'])

    def test_hssp_lottery_saves_when_use_priority_and_priority_limit_gt_1(self):
        """With use_priority=True and priority_limit>1, HSSP page and HSSP submit both run."""
        scrmi = self.program.studentclassregmoduleinfo
        scrmi.use_priority = True
        scrmi.priority_limit = 3
        scrmi.save()
        self.assertTrue(self.program.useHSSPLottery())

        page_resp = self.client.get(self._page_url())
        self.assertEqual(page_resp.status_code, 200)
        self.assertTemplateUsed(
            page_resp,
            'program/modules/lotterystudentregmodule/student_reg_hssp.html',
        )

        section = self.program.sections().filter(meeting_times__isnull=False).first()
        self.assertIsNotNone(section)
        block = section.firstBlockEvent()

        submit_resp = self.client.post(
            self._submit_url(),
            {'json_data': json.dumps({str(section.id): [2, block.id]})},
        )
        self.assertEqual(submit_resp.status_code, 200)
        self.assertEqual(json.loads(submit_resp.content), [])
        self.assertTrue(
            StudentRegistration.valid_objects().filter(
                user=self.student, section=section, relationship__name='Priority/2',
            ).exists()
        )

        # Verify lottery_preferences JSON endpoint returns HSSP format without legacy fields
        prefs_resp = self.client.get(self.get_module_url('json', 'lottery_preferences'))
        self.assertEqual(prefs_resp.status_code, 200)
        prefs_by_id = {entry['id']: entry for entry in json.loads(prefs_resp.content)['sections']}
        self.assertTrue(prefs_by_id[section.id].get('Priority/2'))
        self.assertNotIn('lottery_priority', prefs_by_id[section.id])
        self.assertNotIn('lottery_interested', prefs_by_id[section.id])

    def test_use_priority_true_with_priority_limit_1_uses_plain_lottery(self):
        """With use_priority=True and priority_limit=1, plain page and plain submit both run."""
        scrmi = self.program.studentclassregmoduleinfo
        scrmi.use_priority = True
        scrmi.priority_limit = 1
        scrmi.save()
        self.assertFalse(self.program.useHSSPLottery())

        page_resp = self.client.get(self._page_url())
        self.assertEqual(page_resp.status_code, 200)
        self.assertTemplateUsed(
            page_resp,
            'program/modules/lotterystudentregmodule/student_reg_splash.html',
        )

        section = self.program.sections().filter(meeting_times__isnull=False).first()
        self.assertIsNotNone(section)

        submit_resp = self.client.post(
            self._submit_url(),
            {'json_data': json.dumps({f'flag_{section.id}': True})},
        )
        self.assertEqual(submit_resp.status_code, 200)
        self.assertEqual(json.loads(submit_resp.content), [])
        self.assertTrue(
            StudentRegistration.valid_objects().filter(
                user=self.student, section=section, relationship__name='Priority/1',
            ).exists()
        )
