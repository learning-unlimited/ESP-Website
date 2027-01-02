from datetime import datetime, timedelta
import json
import random
from unittest.mock import patch

from esp.cal.models import Event, EventType
from esp.program.class_status import ClassStatus
from esp.program.models import ClassCategories, ClassSection, RegistrationType, StudentRegistration
from esp.program.modules.base import ProgramModule, ProgramModuleObj
from esp.program.tests import ProgramFrameworkTest
from esp.tests.factories import make_class, make_program
from esp.users.models import ESPUser, Record, RecordType

class UnenrollModuleTest(ProgramFrameworkTest):
    def setUp(self, *args, **kwargs):
        kwargs.update({
            'num_timeslots': 3, 'timeslot_length': 50, 'timeslot_gap': 10,
            'num_students': 30
        })
        super().setUp(*args, **kwargs)

        self.add_student_profiles()
        self.schedule_randomly()
        self.classreg_students()

        # mark some of the students as checked in
        for student in random.sample(self.students, 10):
            rt = RecordType.objects.get(name='attended')
            Record.objects.create(
                event=rt, program=self.program, user=student)

        self.timeslots = self.program.getTimeSlots()

        pm = ProgramModule.objects.get(handler='UnenrollModule')
        self.module = ProgramModuleObj.getFromProgModule(self.program, pm)

        self.admin, created = ESPUser.objects.get_or_create(username='admin')
        self.admin.set_password('password')
        self.admin.makeAdmin()

    def test_page(self):
        self.client.login(username='admin', password='password')
        r = self.client.get('/onsite/' + self.program.url + '/unenroll_students')
        self.assertContains(r, "Select Students to Unenroll")
        for timeslot in self.program.getTimeSlotList():
            self.assertContains(r, timeslot.short_description)

    def test_json_view(self):
        self.client.login(username='admin', password='password')
        response = self.client.get('/onsite/' + self.program.url + '/unenroll_status')
        data = json.loads(str(response.content, encoding='UTF-8'))

        self.assertGreaterEqual(len(data['student_timeslots']), 20)
        self.assertGreater(len(data['section_timeslots']), 0)
        self.assertGreater(len(data['enrollments']), 0)

        for student_id, ts_id in data['student_timeslots'].items():
            self.assertTrue(self.timeslots.filter(id=ts_id).exists())
            self.assertTrue(StudentRegistration.valid_objects().filter(
                user=student_id, section__meeting_times=ts_id).exists())
            self.assertFalse(Record.objects.filter(
                event__name='attended', program=self.program,
                user=student_id).exists())

        for section_id, ts_id in data['section_timeslots'].items():
            self.assertTrue(self.timeslots.filter(id=ts_id).exists())
            sec = ClassSection.objects.get(id=section_id)
            self.assertTrue(sec.meeting_times.filter(id=ts_id).exists())
            self.assertTrue(StudentRegistration.valid_objects().filter(
                section=section_id).exists())

        for sr_id, (user_id, section_id) in data['enrollments'].items():
            sr = StudentRegistration.objects.get(id=sr_id)
            self.assertEqual(sr.user_id, user_id)
            self.assertEqual(sr.section_id, section_id)
            self.assertIn(str(user_id), data['student_timeslots'])
            self.assertIn(str(section_id), data['section_timeslots'])

    def test_submit(self):
        self.client.login(username='admin', password='password')
        response = self.client.get('/onsite/' + self.program.url + '/unenroll_status')
        data = json.loads(str(response.content, encoding='UTF-8'))
        enrollment_ids = list(data['enrollments'].keys())

        r = self.client.post('/onsite/' + self.program.url + '/unenroll_students', {'selected_enrollments': ','.join(enrollment_ids)})
        self.assertContains(r, 'Expired %d student registrations' % len(enrollment_ids))
        self.assertContains(r, ','.join(enrollment_ids))

        enrollments = StudentRegistration.objects.filter(id__in=enrollment_ids)
        self.assertFalse(enrollments.filter(StudentRegistration.is_valid_qobject()).exists())

        enrollments.update(end_date=None)

    def test_empty_selection(self):
        """Verify that submitting an empty selection returns HTTP 200 with an error and does not mutate registrations."""
        self.client.login(username='admin', password='password')
        regs_before = list(StudentRegistration.objects.all().values(
            'id', 'end_date', 'relationship_id', 'section_id', 'user_id'
        ))
        self.assertGreater(len(regs_before), 0)

        r = self.client.post(
            '/onsite/' + self.program.url + '/unenroll_students',
            {'selected_enrollments': ''}
        )
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Select Students to Unenroll")
        self.assertContains(r, "No enrollments selected.")

        regs_after = list(StudentRegistration.objects.all().values(
            'id', 'end_date', 'relationship_id', 'section_id', 'user_id'
        ))
        self.assertEqual(regs_before, regs_after)

    def test_missing_selection_field(self):
        """Verify that omitting the selected_enrollments field returns HTTP 200 with an error and preserves registrations."""
        self.client.login(username='admin', password='password')
        regs_before = list(StudentRegistration.objects.all().values(
            'id', 'end_date', 'relationship_id', 'section_id', 'user_id'
        ))
        self.assertGreater(len(regs_before), 0)

        r = self.client.post(
            '/onsite/' + self.program.url + '/unenroll_students',
            {}
        )
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Select Students to Unenroll")
        self.assertContains(r, "No enrollments selected.")

        regs_after = list(StudentRegistration.objects.all().values(
            'id', 'end_date', 'relationship_id', 'section_id', 'user_id'
        ))
        self.assertEqual(regs_before, regs_after)

    def test_whitespace_only_selection(self):
        """Verify that whitespace-only selected_enrollments is treated as empty without altering registrations."""
        self.client.login(username='admin', password='password')
        regs_before = list(StudentRegistration.objects.all().values(
            'id', 'end_date', 'relationship_id', 'section_id', 'user_id'
        ))
        self.assertGreater(len(regs_before), 0)

        r = self.client.post(
            '/onsite/' + self.program.url + '/unenroll_students',
            {'selected_enrollments': '   '}
        )
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Select Students to Unenroll")
        self.assertContains(r, "No enrollments selected.")

        regs_after = list(StudentRegistration.objects.all().values(
            'id', 'end_date', 'relationship_id', 'section_id', 'user_id'
        ))
        self.assertEqual(regs_before, regs_after)

    def test_valid_submission_after_empty_selection(self):
        """Verify that valid unenrollment can be submitted successfully following an empty selection attempt."""
        self.client.login(username='admin', password='password')
        r_empty = self.client.post(
            '/onsite/' + self.program.url + '/unenroll_students',
            {'selected_enrollments': ''}
        )
        self.assertEqual(r_empty.status_code, 200)
        self.assertContains(r_empty, "No enrollments selected.")

        response = self.client.get('/onsite/' + self.program.url + '/unenroll_status')
        data = json.loads(str(response.content, encoding='UTF-8'))
        enrollment_ids = list(data['enrollments'].keys())

        r_valid = self.client.post(
            '/onsite/' + self.program.url + '/unenroll_students',
            {'selected_enrollments': ','.join(enrollment_ids)}
        )
        self.assertContains(r_valid, 'Expired %d student registrations' % len(enrollment_ids))
        self.assertContains(r_valid, ','.join(enrollment_ids))

        enrollments = StudentRegistration.objects.filter(id__in=enrollment_ids)
        self.assertFalse(enrollments.filter(StudentRegistration.is_valid_qobject()).exists())
        enrollments.update(end_date=None)

    def test_undo_empty_selection(self):
        """Verify that submitting undo with an empty selection returns HTTP 200 with an error and leaves registrations unchanged."""
        self.client.login(username='admin', password='password')
        regs_before = list(StudentRegistration.objects.all().values(
            'id', 'end_date', 'relationship_id', 'section_id', 'user_id'
        ))
        self.assertGreater(len(regs_before), 0)

        r = self.client.post(
            '/onsite/' + self.program.url + '/unenroll_students',
            {'selected_enrollments': '', 'undo': ''}
        )
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Select Students to Unenroll")
        self.assertContains(r, "No enrollments selected.")

        regs_after = list(StudentRegistration.objects.all().values(
            'id', 'end_date', 'relationship_id', 'section_id', 'user_id'
        ))
        self.assertEqual(regs_before, regs_after)

    def test_comma_only_selection(self):
        """Verify that comma/whitespace-only selected_enrollments is treated as empty without altering registrations."""
        self.client.login(username='admin', password='password')
        regs_before = list(StudentRegistration.objects.all().values(
            'id', 'end_date', 'relationship_id', 'section_id', 'user_id'
        ))

        for raw in (',', ',,, ', ' , , '):
            r = self.client.post(
                '/onsite/' + self.program.url + '/unenroll_students',
                {'selected_enrollments': raw}
            )
            self.assertEqual(r.status_code, 200)
            self.assertContains(r, "Select Students to Unenroll")
            self.assertContains(r, "No enrollments selected.")

        regs_after = list(StudentRegistration.objects.all().values(
            'id', 'end_date', 'relationship_id', 'section_id', 'user_id'
        ))
        self.assertEqual(regs_before, regs_after)

    def test_trailing_comma_and_whitespace_sanitized(self):
        """Verify that trailing commas, empty tokens, and whitespace around valid IDs succeed for unenroll and undo."""
        self.client.login(username='admin', password='password')
        response = self.client.get('/onsite/' + self.program.url + '/unenroll_status')
        data = json.loads(str(response.content, encoding='UTF-8'))
        enrollment_ids = list(data['enrollments'].keys())[:2]
        self.assertEqual(len(enrollment_ids), 2)

        payload = f' , {enrollment_ids[0]} , {enrollment_ids[1]}, '
        r = self.client.post(
            '/onsite/' + self.program.url + '/unenroll_students',
            {'selected_enrollments': payload}
        )
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Expired 2 student registrations')
        self.assertContains(r, f'value="{",".join(enrollment_ids)}"')

        enrollments = StudentRegistration.objects.filter(id__in=enrollment_ids)
        self.assertFalse(enrollments.filter(StudentRegistration.is_valid_qobject()).exists())

        r_undo = self.client.post(
            '/onsite/' + self.program.url + '/unenroll_students',
            {'selected_enrollments': payload, 'undo': ''}
        )
        self.assertEqual(r_undo.status_code, 200)
        self.assertContains(r_undo, 'Unexpired 2 student registrations')
        self.assertEqual(
            enrollments.filter(StudentRegistration.is_valid_qobject()).count(),
            2
        )

    def test_malformed_and_out_of_range_selection(self):
        """Verify that non-integer or out-of-range IDs return a validation error without mutating registrations."""
        self.client.login(username='admin', password='password')
        response = self.client.get('/onsite/' + self.program.url + '/unenroll_status')
        data = json.loads(str(response.content, encoding='UTF-8'))
        valid_id = next(iter(data['enrollments'].keys()))

        regs_before = list(StudentRegistration.objects.all().values(
            'id', 'end_date', 'relationship_id', 'section_id', 'user_id'
        ))

        bad_inputs = [
            'abc',
            f'{valid_id},abc',
            f'{valid_id}, 1.5',
            '-1',
            '0',
            '1_0',
            '99999999999999999999',
            '9' * 5000,
        ]
        for bad in bad_inputs:
            for extra in ({}, {'undo': ''}):
                r = self.client.post(
                    '/onsite/' + self.program.url + '/unenroll_students',
                    {'selected_enrollments': bad, **extra}
                )
                self.assertEqual(r.status_code, 200)
                self.assertContains(r, "Select Students to Unenroll")
                self.assertContains(r, "Invalid enrollment selection.")

        regs_after = list(StudentRegistration.objects.all().values(
            'id', 'end_date', 'relationship_id', 'section_id', 'user_id'
        ))
        self.assertEqual(regs_before, regs_after)

    def test_unenroll_and_undo_scoped_to_program(self):
        """Verify that unenroll_students cannot expire or unexpire registrations from another program."""
        other_program = make_program(
            program_type='OtherProgram',
            instance_name='2223_Fall',
            instance_label='Fall 2223',
            start_time=datetime(2223, 7, 7, 7, 5),
            admins=[self.admin],
            categories=self.categories,
        )
        other_cls = make_class(
            other_program,
            self.teachers[0],
            title='Other Program Class',
            accept=True,
        )
        other_section = other_cls.get_sections().first()
        enrolled_rt = RegistrationType.objects.get(name='Enrolled')
        other_reg = StudentRegistration.objects.create(
            user=self.students[0],
            section=other_section,
            relationship=enrolled_rt,
        )

        own_reg = StudentRegistration.valid_objects().filter(
            section__parent_class__parent_program=self.program,
            relationship=enrolled_rt,
        ).first()
        self.assertIsNotNone(own_reg)

        self.client.login(username='admin', password='password')

        # Foreign-only ID should expire 0 registrations and leave other_reg active
        r_foreign = self.client.post(
            '/onsite/' + self.program.url + '/unenroll_students',
            {'selected_enrollments': str(other_reg.id)}
        )
        self.assertEqual(r_foreign.status_code, 200)
        self.assertContains(r_foreign, 'Expired 0 student registrations')
        self.assertContains(r_foreign, 'value=""')
        other_reg.refresh_from_db()
        self.assertIsNone(other_reg.end_date)

        # Mixed own + foreign IDs should only expire own_reg
        r_mixed = self.client.post(
            '/onsite/' + self.program.url + '/unenroll_students',
            {'selected_enrollments': f'{own_reg.id},{other_reg.id}'}
        )
        self.assertEqual(r_mixed.status_code, 200)
        self.assertContains(r_mixed, 'Expired 1 student registrations')
        self.assertContains(r_mixed, f'value="{own_reg.id}"')
        own_reg.refresh_from_db()
        other_reg.refresh_from_db()
        self.assertIsNotNone(own_reg.end_date)
        self.assertIsNone(other_reg.end_date)

        # Undo with mixed own + foreign IDs should only unexpire own_reg
        frozen_end = datetime(2223, 1, 1, 12, 0)
        StudentRegistration.objects.filter(id=other_reg.id).update(end_date=frozen_end)
        r_undo = self.client.post(
            '/onsite/' + self.program.url + '/unenroll_students',
            {'selected_enrollments': f'{own_reg.id},{other_reg.id}', 'undo': ''}
        )
        self.assertEqual(r_undo.status_code, 200)
        self.assertContains(r_undo, 'Unexpired 1 student registrations')
        own_reg.refresh_from_db()
        other_reg.refresh_from_db()
        self.assertIsNone(own_reg.end_date)
        self.assertEqual(other_reg.end_date, frozen_end)

    def _create_timed_section(self, program, start, title, category=None, status=ClassStatus.ACCEPTED):
        cls = make_class(program, self.teachers[0], title=title, accept=(status == ClassStatus.ACCEPTED))
        if category is not None:
            cls.category = category
        cls.status = status
        cls.save()
        section = cls.get_sections().first()
        section.status = status
        section.save()
        event_type = EventType.get_from_desc('Class Time Block')
        slot = Event.objects.create(
            name=title,
            short_description=title,
            description=title,
            start=start,
            end=start + timedelta(minutes=50),
            event_type=event_type,
            program=program,
        )
        section.meeting_times.add(slot)
        return section

    def test_auto_unenroll_expires_only_upcoming_and_calls_signals_and_mailman(self):
        """Unchecked-in student in a >60m past section loses upcoming (not past) registrations."""
        now = datetime.now()
        enrolled_rt = RegistrationType.objects.get(name='Enrolled')
        StudentRegistration.objects.all().delete()

        past_section = self._create_timed_section(self.program, now - timedelta(minutes=90), 'Past Class')
        upcoming_section = self._create_timed_section(self.program, now + timedelta(minutes=30), 'Upcoming Class')
        recent_section = self._create_timed_section(self.program, now - timedelta(minutes=30), 'Recent Class')
        lunch_cat = ClassCategories.objects.create(category='LunchCat2893', symbol='L', is_lunch=True)
        lunch_section = self._create_timed_section(
            self.program, now + timedelta(minutes=45), 'Lunch Block', category=lunch_cat)
        cancelled_section = self._create_timed_section(
            self.program, now + timedelta(minutes=50), 'Cancelled Block', status=ClassStatus.CANCELLED)

        noshow = self.students[0]
        checked_in = self.students[1]
        recent_student = self.students[2]
        attended_rt = RecordType.objects.get(name='attended')
        Record.objects.filter(program=self.program, event=attended_rt).delete()
        Record.objects.create(event=attended_rt, program=self.program, user=checked_in)

        noshow_past = StudentRegistration.objects.create(user=noshow, section=past_section, relationship=enrolled_rt)
        noshow_upcoming = StudentRegistration.objects.create(user=noshow, section=upcoming_section, relationship=enrolled_rt)
        noshow_lunch = StudentRegistration.objects.create(user=noshow, section=lunch_section, relationship=enrolled_rt)
        noshow_cancelled = StudentRegistration.objects.create(user=noshow, section=cancelled_section, relationship=enrolled_rt)
        checked_upcoming = StudentRegistration.objects.create(user=checked_in, section=upcoming_section, relationship=enrolled_rt)
        StudentRegistration.objects.create(user=checked_in, section=past_section, relationship=enrolled_rt)
        StudentRegistration.objects.create(user=recent_student, section=recent_section, relationship=enrolled_rt)
        recent_upcoming = StudentRegistration.objects.create(user=recent_student, section=upcoming_section, relationship=enrolled_rt)

        # Foreign program registration must never be touched
        other_program = make_program(
            program_type='OtherAuto',
            instance_name='2224_Spring',
            instance_label='Spring 2224',
            start_time=now + timedelta(minutes=30),
            admins=[self.admin],
            categories=self.categories,
        )
        other_section = self._create_timed_section(other_program, now + timedelta(minutes=30), 'Foreign Class')
        other_reg = StudentRegistration.objects.create(user=noshow, section=other_section, relationship=enrolled_rt)

        self.client.login(username='admin', password='password')
        url = '/onsite/' + self.program.url + '/auto_unenroll'
        with patch('esp.program.modules.handlers.unenrollmodule.signals.post_save.send') as mock_signal, \
                patch('esp.mailman.remove_list_member') as mock_mailman:
            r1 = self.client.post(url)
            self.assertEqual(r1.status_code, 200)
            data1 = json.loads(r1.content)
            self.assertEqual(data1['status'], 'ok')
            self.assertEqual(data1['unenrolled_registrations'], 1)
            self.assertEqual(data1['unenrolled_students'], 1)
            self.assertIn('timestamp', data1)
            sr_signal_calls = [
                c for c in mock_signal.call_args_list
                if c.kwargs.get('sender') is StudentRegistration
            ]
            self.assertEqual(len(sr_signal_calls), 1)
            self.assertEqual(sr_signal_calls[0].kwargs['instance'].id, noshow_upcoming.id)
            self.assertGreaterEqual(mock_mailman.call_count, 2)

            # Idempotent second tick
            r2 = self.client.post(url)
            self.assertEqual(r2.status_code, 200)
            data2 = json.loads(r2.content)
            self.assertEqual(data2['unenrolled_registrations'], 0)
            self.assertEqual(data2['unenrolled_students'], 0)

        noshow_past.refresh_from_db()
        noshow_upcoming.refresh_from_db()
        noshow_lunch.refresh_from_db()
        noshow_cancelled.refresh_from_db()
        checked_upcoming.refresh_from_db()
        recent_upcoming.refresh_from_db()
        other_reg.refresh_from_db()

        self.assertIsNone(noshow_past.end_date)
        self.assertIsNotNone(noshow_upcoming.end_date)
        self.assertIsNone(noshow_lunch.end_date)
        self.assertIsNone(noshow_cancelled.end_date)
        self.assertIsNone(checked_upcoming.end_date)
        self.assertIsNone(recent_upcoming.end_date)
        self.assertIsNone(other_reg.end_date)

    def test_auto_unenroll_method_and_permissions_and_ui(self):
        """auto_unenroll rejects GET with 405 and non-admins; select.html renders Autopilot controls."""
        url = '/onsite/' + self.program.url + '/auto_unenroll'
        self.client.login(username='admin', password='password')
        self.assertEqual(self.client.get(url).status_code, 405)

        page = self.client.get('/onsite/' + self.program.url + '/unenroll_students')
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, 'Auto-Unenroll (Autopilot)')
        self.assertContains(page, 'id="autopilot-interval"')
        self.assertContains(page, 'id="autopilot-duration"')
        self.assertContains(page, 'id="autopilot-start"')
        self.assertContains(page, 'id="autopilot-stop"')
        self.assertContains(page, 'csrfmiddlewaretoken')

        self.client.logout()
        self.client.login(username=self.students[0].username, password='password')
        resp = self.client.post(url)
        self.assertTemplateUsed(resp, 'errors/program/notanadmin.html')
        self.assertNotEqual(resp.get('Content-Type'), 'application/json')
