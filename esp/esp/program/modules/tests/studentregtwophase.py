"""
Tests for the StudentRegTwoPhase module, specifically the confirmation
button and minimum class requirement features.
"""

import json
import random
from datetime import datetime, timedelta

from django.core import mail
from django.db import connection
from django.test.utils import CaptureQueriesContext

from esp.cal.models import Event
from esp.program.class_status import ClassStatus
from esp.program.models import (
    ClassCategories,
    ClassSection,
    ClassSubject,
    RegistrationProfile,
    RegistrationType,
    StudentRegistration,
    StudentSubjectInterest,
)
from esp.program.modules.base import ProgramModule, ProgramModuleObj
from esp.program.tests import ProgramFrameworkTest
from esp.tagdict.models import Tag
from esp.users.models import ContactInfo, ESPUser, Permission, Record, RecordType, StudentInfo


class StudentRegTwoPhaseBaseTest(ProgramFrameworkTest):
    """
    Shared fixture for TwoPhase tests.

    Subclasses can override customize_program() to alter the freshly created
    program (e.g. to simulate a misconfiguration) before it is scheduled.
    """

    def setUp(self, *args, **kwargs):
        # Set up the program with enough timeslots, teachers, rooms, and classes
        kwargs.update({
            'num_timeslots': 3, 'timeslot_length': 50, 'timeslot_gap': 10,
            'num_teachers': 6, 'classes_per_teacher': 1, 'sections_per_class': 1,
            'num_rooms': 6,
        })
        super().setUp(*args, **kwargs)

        self.customize_program()

        self.schedule_randomly()

        # Set required tags for TwoPhase module
        Tag.objects.get_or_create(
            key='num_stars', value='3',
            content_type=self.program_content_type,
            object_id=self.program.id
        )

        # Make all modules non-required so we don't hit required page redirects
        for pmo in self.program.getModules():
            pmo.__class__ = ProgramModuleObj
            pmo.required = False
            pmo.save()

        # Ensure the twophase_reg_done RecordType exists
        RecordType.objects.get_or_create(name='twophase_reg_done')

        # Ensure Priority registration types exist for save_priorities tests
        RegistrationType.objects.get_or_create(name='Priority/1', category='student')
        RegistrationType.objects.get_or_create(name='Priority/2', category='student')
        RegistrationType.objects.get_or_create(name='Priority/3', category='student')

    def customize_program(self):
        """Hook for subclasses; called right after the program is created."""
        pass

    @property
    def program_content_type(self):
        from django.contrib.contenttypes.models import ContentType
        return ContentType.objects.get_for_model(self.program)

    def _star_classes(self, student, num_classes):
        """Helper: star a number of classes for a student."""
        classes = list(self.program.classes())[:num_classes]
        starred = []
        for cls in classes:
            interest, created = StudentSubjectInterest.objects.get_or_create(
                user=student,
                subject=cls,
            )
            starred.append(cls)
        return starred

    def _set_priorities(self, student, section):
        """Helper: set Priority/1 registration for a student on a section."""
        reg_type, _ = RegistrationType.objects.get_or_create(
            name='Priority/1', category='student')
        StudentRegistration.valid_objects().filter(
            user=student, section=section, relationship=reg_type).delete()
        StudentRegistration.objects.create(
            user=student, section=section, relationship=reg_type)


class StudentRegTwoPhaseTest(StudentRegTwoPhaseBaseTest):
    # ---------------------------------------------------------------
    # Test: Main registration page loads
    # ---------------------------------------------------------------
    def test_main_page_loads(self):
        """The TwoPhase registration page should load for a logged-in student."""
        student = random.choice(self.students)
        self.assertTrue(
            self.client.login(username=student.username, password='password'),
            "Couldn't log in as student %s" % student.username)

        response = self.client.get(
            '/learn/%s/studentreg2phase' % self.program.getUrlBase())
        self.assertEqual(response.status_code, 200)

    def test_forced_page_shows_registration_checklist(self):
        """When required modules are forced, studentreg serves the TwoPhase
        page in place of the main page, so it shows the checklist (#1167)."""
        twophase = ProgramModuleObj.objects.get(
            program=self.program, module__handler='StudentRegTwoPhase')
        twophase.required = True
        twophase.save()
        scrmi = self.program.studentclassregmoduleinfo
        scrmi.force_show_required_modules = True
        scrmi.save()
        student = random.choice(self.students)
        self.assertTrue(
            self.client.login(username=student.username, password='password'))

        response = self.client.get(
            '/learn/%s/studentreg' % self.program.getUrlBase())
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Star all classes you are interested in taking')
        self.assertContains(response, 'reg-checklist-col')
        self.assertContains(response, 'Steps for Registration')
        # The later steps stay locked until the lottery step is done
        self.assertNotContains(response, 'class="vModuleLink"')

    # ---------------------------------------------------------------
    # Test: GET on confirm_registration redirects (must be POST)
    # ---------------------------------------------------------------
    def test_confirm_get_redirects(self):
        """GET to confirm_registration should redirect (only POST allowed)."""
        student = random.choice(self.students)
        self.assertTrue(
            self.client.login(username=student.username, password='password'))

        response = self.client.get(
            '/learn/%s/confirm_registration' % self.program.getUrlBase())
        self.assertEqual(response.status_code, 302)

    # ---------------------------------------------------------------
    # Test: Successful confirmation creates Record and sends email
    # ---------------------------------------------------------------
    def test_confirm_success(self):
        """POST to confirm_registration should create a Record and send email."""
        student = random.choice(self.students)
        self.assertTrue(
            self.client.login(username=student.username, password='password'))

        # Star some classes
        self._star_classes(student, 3)

        # Clear mail outbox
        mail.outbox = []

        # Confirm
        response = self.client.post(
            '/learn/%s/confirm_registration' % self.program.getUrlBase())
        self.assertEqual(response.status_code, 200)

        # Check Record was created
        rt = RecordType.objects.get(name='twophase_reg_done')
        self.assertTrue(
            Record.objects.filter(
                user=student, event=rt, program=self.program).exists(),
            "twophase_reg_done Record was not created")

        # Check email was sent
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('Lottery Preferences Confirmation', mail.outbox[0].subject)

    # ---------------------------------------------------------------
    # Test: Confirmation page shows starred classes
    # ---------------------------------------------------------------
    def test_confirm_shows_starred_classes(self):
        """Confirmation page should display the student's starred classes."""
        student = random.choice(self.students)
        self.assertTrue(
            self.client.login(username=student.username, password='password'))

        starred = self._star_classes(student, 2)

        response = self.client.post(
            '/learn/%s/confirm_registration' % self.program.getUrlBase())
        self.assertEqual(response.status_code, 200)

        for cls in starred:
            self.assertContains(response, cls.title)

    # ---------------------------------------------------------------
    # Test: Re-confirmation doesn't create duplicate Records
    # ---------------------------------------------------------------
    def test_reconfirm_no_duplicate(self):
        """Confirming twice should not create duplicate Records."""
        student = random.choice(self.students)
        self.assertTrue(
            self.client.login(username=student.username, password='password'))

        self._star_classes(student, 3)

        # Confirm twice
        self.client.post(
            '/learn/%s/confirm_registration' % self.program.getUrlBase())
        self.client.post(
            '/learn/%s/confirm_registration' % self.program.getUrlBase())

        rt = RecordType.objects.get(name='twophase_reg_done')
        count = Record.objects.filter(
            user=student, event=rt, program=self.program).count()
        self.assertEqual(count, 1, "Expected 1 Record, got %d" % count)

    # ---------------------------------------------------------------
    # Test: Main page shows confirmed status after confirmation
    # ---------------------------------------------------------------
    def test_main_page_shows_confirmed(self):
        """After confirmation, the main page should show confirmed status."""
        student = random.choice(self.students)
        self.assertTrue(
            self.client.login(username=student.username, password='password'))

        self._star_classes(student, 3)

        # Confirm
        self.client.post(
            '/learn/%s/confirm_registration' % self.program.getUrlBase())

        # Go back to main page
        response = self.client.get(
            '/learn/%s/studentreg2phase' % self.program.getUrlBase())
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Your preferences are submitted.')
        self.assertContains(response, 'Email me an updated summary')

    # ---------------------------------------------------------------

    # save_priorities: unapproved classes must be skipped
    # ---------------------------------------------------------------
    LOGGER_NAME = 'esp.program.modules.handlers.studentregtwophase'

    def _ensure_student_profile(self, student):
        """Give student grade/YOG so getGrade() is within program class range."""
        thisyear = ESPUser.program_schoolyear(self.program)
        prof = RegistrationProfile.getLastForProgram(student, self.program)
        prof.program = self.program
        if not prof.contact_user:
            prof.contact_user = ContactInfo.objects.create(
                user=student,
                first_name=student.first_name,
                last_name=student.last_name,
                e_mail=student.email,
            )
        if not prof.student_info:
            prof.student_info = StudentInfo.objects.create(
                user=student,
                graduation_year=ESPUser.YOGFromGrade(10, thisyear),
                dob=datetime(thisyear - 15, 1, 1),
            )
        prof.save()

    def _find_class_and_section_for_timeslot(self, timeslot):
        """Return (ClassSubject, ClassSection) with a meeting in ``timeslot``."""
        for cls in self.program.classes():
            for sec in cls.get_sections():
                times = list(sec.meeting_times.all())
                if not times:
                    continue
                if times[0].start == timeslot.start:
                    return cls, sec
        return None, None

    def _first_timeslot_with_scheduled_section(self):
        """Return (timeslot, cls, sec) for the first timeslot containing a section."""
        for timeslot in self.timeslots:
            cls, sec = self._find_class_and_section_for_timeslot(timeslot)
            if cls is not None and sec is not None:
                return timeslot, cls, sec
        self.fail('Expected at least one timeslot with a scheduled class/section')

    def _save_priorities_post(self, student, timeslot, class_id):
        self._ensure_student_profile(student)
        self.assertTrue(
            self.client.login(username=student.username, password='password'),
        )
        payload = {str(timeslot.id): {'1': str(class_id)}}
        return self.client.post(
            '/learn/%s/save_priorities' % self.program.getUrlBase(),
            {'json_data': json.dumps(payload)},
        )

    def test_save_priorities_approved_class_creates_priority_registration(self):
        """When section and class are approved, save_priorities records Priority/1."""
        self.schedule_randomly()
        timeslot, cls, sec = self._first_timeslot_with_scheduled_section()
        student = self.students[0]

        RegistrationType.objects.get_or_create(name='Priority/1', category='student')
        StudentRegistration.objects.filter(
            user=student,
            relationship__name='Priority/1',
            section__parent_class__parent_program=self.program,
        ).delete()

        self.assertGreater(sec.status, 0)
        self.assertGreater(sec.parent_class.status, 0)

        response = self._save_priorities_post(student, timeslot, cls.id)
        self.assertEqual(response.status_code, 302)

        self.assertTrue(
            StudentRegistration.valid_objects().filter(
                user=student,
                relationship__name='Priority/1',
                section__parent_class=cls,
            ).exists(),
            'Expected Priority/1 registration for approved class',
        )

    def test_save_priorities_unapproved_class_skipped_and_warns(self):
        """Unapproved section/class must not get a priority registration; log warning."""
        self.schedule_randomly()
        timeslot, cls, sec = self._first_timeslot_with_scheduled_section()
        student = self.students[1]

        RegistrationType.objects.get_or_create(name='Priority/1', category='student')
        StudentRegistration.objects.filter(
            user=student,
            relationship__name='Priority/1',
            section__parent_class__parent_program=self.program,
        ).delete()

        # Force unapproved (same condition as handler: status must be > 0)
        ClassSubject.objects.filter(id=cls.id).update(status=ClassStatus.UNREVIEWED)
        ClassSection.objects.filter(id=sec.id).update(status=ClassStatus.UNREVIEWED)
        cls.refresh_from_db()
        sec.refresh_from_db()

        self._ensure_student_profile(student)
        self.assertTrue(
            self.client.login(username=student.username, password='password'),
        )
        payload = {str(timeslot.id): {'1': str(cls.id)}}

        with self.assertLogs(self.LOGGER_NAME, level='WARNING') as log_ctx:
            response = self.client.post(
                '/learn/%s/save_priorities' % self.program.getUrlBase(),
                {'json_data': json.dumps(payload)},
            )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            any('was not approved' in entry for entry in log_ctx.output),
            'Expected warning log for unapproved class',
        )
        self.assertFalse(
            StudentRegistration.valid_objects().filter(
                user=student,
                relationship__name='Priority/1',
                section__parent_class=cls,
            ).exists(),
            'Must not create Priority/1 registration for unapproved class',
        )

    def _add_section_in_same_timeblock(self, cls, sec, status=None):
        """Add a second section of ``cls`` meeting at the same times as ``sec``."""
        extra = cls.add_section(status=status)
        extra.assign_meeting_times(list(sec.meeting_times.all()))
        return extra

    def _priority_sections(self, student, cls):
        return list(StudentRegistration.valid_objects().filter(
            user=student,
            relationship__name='Priority/1',
            section__parent_class=cls,
        ).values_list('section_id', flat=True))

    def test_save_priorities_class_with_two_sections_in_timeblock(self):
        """A class with 2+ sections in the timeblock still gets its priority saved."""
        timeslot, cls, sec = self._first_timeslot_with_scheduled_section()
        extra = self._add_section_in_same_timeblock(cls, sec)
        student = self.students[0]

        response = self._save_priorities_post(student, timeslot, cls.id)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self._priority_sections(student, cls), [min(sec.id, extra.id)])

    def test_save_priorities_prefers_approved_section(self):
        """If the lowest-id section isn't approved, the approved one is used."""
        timeslot, cls, sec = self._first_timeslot_with_scheduled_section()
        extra = self._add_section_in_same_timeblock(cls, sec)
        ClassSection.objects.filter(id=sec.id).update(status=ClassStatus.UNREVIEWED)
        student = self.students[0]

        self._save_priorities_post(student, timeslot, cls.id)
        self.assertEqual(self._priority_sections(student, cls), [extra.id])

    def test_save_priorities_two_sections_resave_keeps_single_registration(self):
        """Saving the same choice again doesn't duplicate or move the registration."""
        timeslot, cls, sec = self._first_timeslot_with_scheduled_section()
        self._add_section_in_same_timeblock(cls, sec)
        student = self.students[0]

        self._save_priorities_post(student, timeslot, cls.id)
        first = self._priority_sections(student, cls)
        self._save_priorities_post(student, timeslot, cls.id)
        self.assertEqual(self._priority_sections(student, cls), first)
        self.assertEqual(len(first), 1)

    def test_save_priorities_class_not_in_timeblock_is_skipped(self):
        """A class with no section starting in the timeblock is still skipped and logged."""
        timeslot, cls, sec = self._first_timeslot_with_scheduled_section()
        other_slot = next(t for t in self.timeslots if t.start != timeslot.start)
        student = self.students[0]

        with self.assertLogs(self.LOGGER_NAME, level='WARNING'):
            self._save_priorities_post(student, other_slot, cls.id)
        self.assertEqual(self._priority_sections(student, cls), [])

    def test_save_priorities_moves_expired_priority_off_unapproved_section(self):
        """Re-picking a class doesn't revive a priority on a now-unapproved section."""
        timeslot, cls, sec = self._first_timeslot_with_scheduled_section()
        extra = self._add_section_in_same_timeblock(cls, sec)
        first, second = sorted([sec, extra], key=lambda s: s.id)
        student = self.students[0]

        self._save_priorities_post(student, timeslot, cls.id)
        self.assertEqual(self._priority_sections(student, cls), [first.id])
        self._save_priorities_post(student, timeslot, '')
        self.assertEqual(self._priority_sections(student, cls), [])

        ClassSection.objects.filter(id=first.id).update(status=ClassStatus.UNREVIEWED)
        self._save_priorities_post(student, timeslot, cls.id)
        self.assertEqual(self._priority_sections(student, cls), [second.id])

    # Tests: Minimum class requirement (twophase_min_classes tag)
    # ---------------------------------------------------------------
    def test_min_classes_rejects(self):
        """With min_classes set, confirmation should be rejected if too few classes starred."""
        # Use update_or_create to ensure the value is set correctly
        Tag.objects.update_or_create(
            key='twophase_min_classes',
            content_type=self.program_content_type,
            object_id=self.program.id,
            defaults={'value': '5'}
        )

        student = random.choice(self.students)
        self.assertTrue(
            self.client.login(username=student.username, password='password'))

        self._star_classes(student, 2)

        response = self.client.post(
            '/learn/%s/confirm_registration' % self.program.getUrlBase())
        self.assertEqual(response.status_code, 302,
                         "Expected redirect when below min_classes")

        # Check error message was set in the session
        from django.contrib.messages import get_messages
        messages = list(get_messages(response.wsgi_request))
        self.assertEqual(len(messages), 1)
        self.assertIn('must star at least 5 classes', str(messages[0]))

        rt = RecordType.objects.get(name='twophase_reg_done')
        self.assertFalse(
            Record.objects.filter(
                user=student, event=rt, program=self.program).exists(),
            "Record should not be created when below min_classes")

    def test_min_classes_passes(self):
        """With min_classes set, confirmation should succeed when enough classes starred."""
        Tag.objects.update_or_create(
            key='twophase_min_classes',
            content_type=self.program_content_type,
            object_id=self.program.id,
            defaults={'value': '2'}
        )

        student = random.choice(self.students)
        self.assertTrue(
            self.client.login(username=student.username, password='password'))

        self._star_classes(student, 3)

        response = self.client.post(
            '/learn/%s/confirm_registration' % self.program.getUrlBase())
        self.assertEqual(response.status_code, 200)

        rt = RecordType.objects.get(name='twophase_reg_done')
        self.assertTrue(
            Record.objects.filter(
                user=student, event=rt, program=self.program).exists(),
            "Record should be created when at/above min_classes")

    def test_no_min_classes_no_restriction(self):
        """Without twophase_min_classes tag, any number of classes should work."""
        Tag.objects.filter(key='twophase_min_classes').delete()

        student = random.choice(self.students)
        self.assertTrue(
            self.client.login(username=student.username, password='password'))

        self._star_classes(student, 1)

        response = self.client.post(
            '/learn/%s/confirm_registration' % self.program.getUrlBase())
        self.assertEqual(response.status_code, 200)

        rt = RecordType.objects.get(name='twophase_reg_done')
        self.assertTrue(
            Record.objects.filter(
                user=student, event=rt, program=self.program).exists())

    def test_min_classes_zero_no_restriction(self):
        """twophase_min_classes=0 should behave like no restriction."""
        Tag.objects.update_or_create(
            key='twophase_min_classes',
            content_type=self.program_content_type,
            object_id=self.program.id,
            defaults={'value': '0'}
        )

        student = random.choice(self.students)
        self.assertTrue(
            self.client.login(username=student.username, password='password'))

        self._star_classes(student, 1)

        response = self.client.post(
            '/learn/%s/confirm_registration' % self.program.getUrlBase())
        self.assertEqual(response.status_code, 200)

    def test_main_page_shows_min_classes(self):
        """When min_classes is set, the main page should show the requirement."""
        Tag.objects.update_or_create(
            key='twophase_min_classes',
            content_type=self.program_content_type,
            object_id=self.program.id,
            defaults={'value': '3'}
        )

        student = random.choice(self.students)
        self.assertTrue(
            self.client.login(username=student.username, password='password'))

        response = self.client.get(
            '/learn/%s/studentreg2phase' % self.program.getUrlBase())
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'You must star at least 3 classes')

    # ---------------------------------------------------------------
    # Tests: Mark classes page and AJAX endpoints
    # ---------------------------------------------------------------
    def test_mark_classes_page_loads(self):
        """The mark_classes page should load for a logged-in student."""
        student = random.choice(self.students)
        self.assertTrue(
            self.client.login(username=student.username, password='password'))

        response = self.client.get(
            '/learn/%s/mark_classes' % self.program.getUrlBase())
        self.assertEqual(response.status_code, 200)

    def test_mark_classes_interested_saves(self):
        """POST to mark_classes_interested should save student interests."""
        import json as json_module
        student = random.choice(self.students)
        self.assertTrue(
            self.client.login(username=student.username, password='password'))

        grade = student.getGrade(self.program)
        classes = list(self.program.classes().filter(
            status__gte=0,
            grade_min__lte=grade,
            grade_max__gte=grade
        ))[:2]
        class_ids = [c.id for c in classes]

        response = self.client.post(
            '/learn/%s/mark_classes_interested' % self.program.getUrlBase(),
            {'json_data': json_module.dumps({
                'interested': class_ids,
                'not_interested': []
            })},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'saved': True, 'refused': []})

        for cls in classes:
            self.assertTrue(
                StudentSubjectInterest.objects.filter(
                    user=student, subject=cls).exists(),
                "SSI should be created for class %s" % cls.id)

    def test_mark_classes_interested_removes(self):
        """POST to mark_classes_interested should remove interests."""
        import json as json_module
        student = random.choice(self.students)
        self.assertTrue(
            self.client.login(username=student.username, password='password'))

        starred = self._star_classes(student, 2)

        class_ids = [c.id for c in starred]
        response = self.client.post(
            '/learn/%s/mark_classes_interested' % self.program.getUrlBase(),
            {'json_data': json_module.dumps({
                'interested': [],
                'not_interested': class_ids
            })},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'saved': True, 'refused': []})

        for cls in starred:
            ssi = StudentSubjectInterest.objects.filter(
                user=student, subject=cls).first()
            self.assertIsNotNone(ssi.end_date,
                                 "SSI should have end_date set")

    def test_mark_classes_interested_bad_json(self):
        """Bad JSON to mark_classes_interested should return 400."""
        student = random.choice(self.students)
        self.assertTrue(
            self.client.login(username=student.username, password='password'))

        response = self.client.post(
            '/learn/%s/mark_classes_interested' % self.program.getUrlBase(),
            {'json_data': 'not valid json'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 400)

    def test_mark_classes_interested_missing_data(self):
        """Missing json_data in mark_classes_interested should return 400."""
        student = random.choice(self.students)
        self.assertTrue(
            self.client.login(username=student.username, password='password'))

        response = self.client.post(
            '/learn/%s/mark_classes_interested' % self.program.getUrlBase(),
            {},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 400)

    # ---------------------------------------------------------------
    # Tests: Module helper methods (isCompleted, students, studentDesc)
    # ---------------------------------------------------------------
    def test_is_completed_false_before_confirm(self):
        """isCompleted should return False before confirmation."""
        from esp.program.modules.handlers.studentregtwophase import StudentRegTwoPhase

        student = random.choice(self.students)
        module = StudentRegTwoPhase()
        module.program = self.program
        module.user = student

        self.assertFalse(module.isCompleted())

    def test_is_completed_true_after_confirm(self):
        """isCompleted should return True after confirmation."""
        from esp.program.modules.handlers.studentregtwophase import StudentRegTwoPhase

        student = random.choice(self.students)
        self.assertTrue(
            self.client.login(username=student.username, password='password'))

        self._star_classes(student, 2)
        self.client.post(
            '/learn/%s/confirm_registration' % self.program.getUrlBase())

        module = StudentRegTwoPhase()
        module.program = self.program
        module.user = student

        self.assertTrue(module.isCompleted())

    def test_students_method(self):
        """students() method should return correct student sets."""
        from esp.program.modules.handlers.studentregtwophase import StudentRegTwoPhase

        student1 = self.students[0]
        student2 = self.students[1]

        self._star_classes(student1, 2)

        section = list(self.program.sections())[0]
        self._set_priorities(student2, section)

        module = StudentRegTwoPhase()
        module.program = self.program

        students_dict = module.students()

        self.assertIn(student1, students_dict['twophase_star_students'])
        self.assertIn(student2, students_dict['twophase_priority_students'])

    def test_student_desc_method(self):
        """studentDesc() method should return correct descriptions."""
        from esp.program.modules.handlers.studentregtwophase import StudentRegTwoPhase

        module = StudentRegTwoPhase()
        desc = module.studentDesc()

        self.assertIn('twophase_star_students', desc)
        self.assertIn('twophase_priority_students', desc)
        self.assertIn('starred', desc['twophase_star_students'])

    def test_students_method_qobject(self):
        """students() method with QObject=True should return Q objects."""
        from esp.program.modules.handlers.studentregtwophase import StudentRegTwoPhase
        from django.db.models import Q

        student1 = self.students[0]
        self._star_classes(student1, 2)

        module = StudentRegTwoPhase()
        module.program = self.program

        q_dict = module.students(QObject=True)

        self.assertIn('twophase_star_students', q_dict)
        self.assertIn('twophase_priority_students', q_dict)
        self.assertIsInstance(q_dict['twophase_star_students'], Q)
        self.assertIsInstance(q_dict['twophase_priority_students'], Q)

    # ---------------------------------------------------------------
    # Tests: View classes (public catalog) and rank classes pages
    # ---------------------------------------------------------------
    def test_view_classes_page_loads(self):
        """The view_classes page should load without authentication."""
        response = self.client.get(
            '/learn/%s/view_classes' % self.program.getUrlBase())
        self.assertEqual(response.status_code, 200)

    def test_view_classes_shows_categories(self):
        """The view_classes page should include category filter options."""
        response = self.client.get(
            '/learn/%s/view_classes' % self.program.getUrlBase())
        self.assertEqual(response.status_code, 200)
        # Category choices should be in context
        self.assertIn('category_choices', response.context)

    def test_rank_classes_page_loads(self):
        """The rank_classes page should load for a logged-in student."""
        student = random.choice(self.students)
        self.assertTrue(
            self.client.login(username=student.username, password='password'))

        timeslot = self.program.getTimeSlots()[0]
        response = self.client.get(
            '/learn/%s/rank_classes/%s' % (self.program.getUrlBase(), timeslot.id))
        self.assertEqual(response.status_code, 200)

    def test_rank_classes_invalid_timeslot(self):
        """rank_classes with invalid timeslot should return 404."""
        student = random.choice(self.students)
        self.assertTrue(
            self.client.login(username=student.username, password='password'))

        response = self.client.get(
            '/learn/%s/rank_classes/99999' % self.program.getUrlBase())
        self.assertEqual(response.status_code, 404)

    # ---------------------------------------------------------------
    # Tests: Save priorities AJAX endpoint
    # ---------------------------------------------------------------
    def test_save_priorities_bad_json(self):
        """Bad JSON to save_priorities should return 400."""
        student = random.choice(self.students)
        self.assertTrue(
            self.client.login(username=student.username, password='password'))

        response = self.client.post(
            '/learn/%s/save_priorities' % self.program.getUrlBase(),
            {'json_data': 'not valid json'})
        self.assertEqual(response.status_code, 400)

    def test_save_priorities_missing_data(self):
        """Missing json_data in save_priorities should return 400."""
        student = random.choice(self.students)
        self.assertTrue(
            self.client.login(username=student.username, password='password'))

        response = self.client.post(
            '/learn/%s/save_priorities' % self.program.getUrlBase(),
            {})
        self.assertEqual(response.status_code, 400)

    def test_save_priorities_bad_format(self):
        """Mis-formatted json_data in save_priorities should return 400."""
        import json as json_module
        student = random.choice(self.students)
        self.assertTrue(
            self.client.login(username=student.username, password='password'))

        # Multiple timeslot keys (should be exactly one)
        response = self.client.post(
            '/learn/%s/save_priorities' % self.program.getUrlBase(),
            {'json_data': json_module.dumps({'1': {}, '2': {}})})
        self.assertEqual(response.status_code, 400)

    # ---------------------------------------------------------------
    # Tests: Module properties
    # ---------------------------------------------------------------
    def test_module_properties(self):
        """module_properties() should return expected values."""
        from esp.program.modules.handlers.studentregtwophase import StudentRegTwoPhase

        props = StudentRegTwoPhase.module_properties()

        self.assertEqual(props['module_type'], 'learn')
        self.assertEqual(props['link_title'], 'Two-Phase Student Registration')
        self.assertTrue(props['required'])

    # ---------------------------------------------------------------
    # Helpers for tests that need a deterministic schedule
    # ---------------------------------------------------------------
    def _url(self, view):
        return '/learn/%s/%s' % (self.program.getUrlBase(), view)

    def _login_with_profile(self, student):
        self._ensure_student_profile(student)
        self.assertTrue(
            self.client.login(username=student.username, password='password'))

    def _place(self, sec, timeslot):
        """Schedule ``sec`` in exactly ``timeslot``."""
        sec.meeting_times.set([timeslot])

    def _priority(self, student, sec, index=1):
        rel = RegistrationType.objects.get(
            name='Priority/%d' % index, category='student')
        return StudentRegistration.objects.create(
            user=student, section=sec, relationship=rel)

    def _valid_priorities(self, student, index=1):
        return StudentRegistration.valid_objects().filter(
            user=student,
            relationship__name='Priority/%d' % index,
            section__parent_class__parent_program=self.program)

    def _post_priorities(self, timeslot, choices):
        return self.client.post(
            self._url('save_priorities'),
            {'json_data': json.dumps({str(timeslot.id): choices})})

    def _schedule_row(self, response, timeslot):
        for row in response.context['timeslots']:
            if row[0].id == timeslot.id:
                return row
        self.fail('Timeslot %s missing from main page schedule' % timeslot.id)

    # ---------------------------------------------------------------
    # Tests: Main page schedule summary
    # ---------------------------------------------------------------
    def test_main_page_shows_priorities_per_timeslot(self):
        """Priority choices appear under the timeslot their section starts in."""
        scrmi = self.program.studentclassregmoduleinfo
        scrmi.priority_limit = 2
        scrmi.save()
        ts0, ts1 = self.timeslots[0], self.timeslots[1]
        sec, other, unscheduled = list(self.program.sections())[:3]
        self._place(sec, ts0)
        self._place(other, ts0)
        unscheduled.meeting_times.clear()

        student = self.students[0]
        self._priority(student, sec, 1)
        self._priority(student, other, 2)
        # A choice on an unscheduled section must be ignored, not crash.
        self._priority(student, unscheduled, 1)

        self._login_with_profile(student)
        response = self.client.get(self._url('studentreg2phase'))
        self.assertEqual(response.status_code, 200)

        titles = [title for _, title in self._schedule_row(response, ts0)[1]]
        self.assertEqual(
            titles, [sec.parent_class.title, other.parent_class.title])
        titles = [title for _, title in self._schedule_row(response, ts1)[1]]
        self.assertEqual(titles, ['', ''])

    def test_main_page_counts_stars_per_timeslot(self):
        """Star counts are per starting timeslot; unscheduled classes are skipped."""
        ts0, ts1 = self.timeslots[0], self.timeslots[1]
        sec_a, sec_b, unscheduled = list(self.program.sections())[:3]
        self._place(sec_a, ts0)
        self._place(sec_b, ts0)
        unscheduled.meeting_times.clear()

        student = self.students[0]
        for sec in (sec_a, sec_b, unscheduled):
            StudentSubjectInterest.objects.create(
                user=student, subject=sec.parent_class)

        self._login_with_profile(student)
        response = self.client.get(self._url('studentreg2phase'))
        self.assertEqual(response.status_code, 200)

        row = self._schedule_row(response, ts0)
        self.assertEqual(row[3], 2)
        # num_stars is 3, so 2 stars is two thirds of the bar
        self.assertAlmostEqual(row[4], 200.0 / 3)
        self.assertEqual(self._schedule_row(response, ts1)[3], 0)

    def test_main_page_groups_noncontiguous_timeslots_into_blocks(self):
        """A large gap between timeslots starts a new block."""
        last = self.timeslots[2]
        Event.objects.filter(pk=last.pk).update(
            start=last.start + timedelta(hours=3),
            end=last.end + timedelta(hours=3))

        self._login_with_profile(self.students[0])
        response = self.client.get(self._url('studentreg2phase'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [row[2] for row in response.context['timeslots']], [1, 1, 2])

    # ---------------------------------------------------------------
    # Tests: Catalog views and the lunch category
    # ---------------------------------------------------------------
    def test_catalog_views_hide_lunch_category(self):
        """view_classes and mark_classes omit lunch from the filters but expose its id."""
        lunch = ClassCategories.get_lunch()
        if lunch is None:
            lunch = ClassCategories.objects.create(
                category='Lunch', symbol='L', is_lunch=True)
        self.program.class_categories.add(lunch)

        self._login_with_profile(self.students[0])
        for view in ('view_classes', 'mark_classes'):
            response = self.client.get(self._url(view))
            self.assertEqual(response.status_code, 200)
            ids = [cat_id for col in response.context['category_choices']
                   for cat_id, _ in col]
            self.assertNotIn(lunch.id, ids, view)
            self.assertIn(self.categories[0].id, ids, view)
            self.assertEqual(response.context['lunch_category_id'], lunch.id)

    def test_catalog_without_lunch_category(self):
        """With no lunch category configured, lunch_category_id is -1."""
        ClassCategories.objects.filter(is_lunch=True).update(is_lunch=False)
        response = self.client.get(self._url('view_classes'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['lunch_category_id'], -1)

    # ---------------------------------------------------------------
    # Tests: mark_classes_interested validation and edge cases
    # ---------------------------------------------------------------
    def test_mark_classes_interested_rejects_non_list_fields(self):
        """Valid JSON without both lists returns 400 and stars nothing."""
        student = self.students[0]
        self._login_with_profile(student)
        cls = self.program.classes()[0]
        for payload in ({'interested': cls.id, 'not_interested': []},
                        {'interested': [cls.id]}):
            response = self.client.post(
                self._url('mark_classes_interested'),
                {'json_data': json.dumps(payload)},
                HTTP_X_REQUESTED_WITH='XMLHttpRequest')
            self.assertEqual(response.status_code, 400, payload)
        self.assertFalse(
            StudentSubjectInterest.objects.filter(user=student).exists())

    def test_mark_classes_interested_rejects_top_level_array(self):
        """A JSON array instead of an object returns 400."""
        self._login_with_profile(self.students[0])
        response = self.client.post(
            self._url('mark_classes_interested'),
            {'json_data': json.dumps([1, 2])},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.content, b'JSON data mis-formatted.')

    def test_mark_classes_interested_rejects_non_numeric_ids(self):
        """A non-numeric class id in either list returns 400 and stars nothing."""
        student = self.students[0]
        self._login_with_profile(student)
        cls = self.program.classes()[0]
        # int() would turn 1.5 and True into class 1, so floats and booleans are rejected too.
        for bad in ('abc', 1.5, True, float('inf'), None, '+1', ' 1 ', '1_0', '\u0661'):
            for payload in ({'interested': [cls.id, bad], 'not_interested': []},
                            {'interested': [cls.id], 'not_interested': [bad]}):
                response = self.client.post(
                    self._url('mark_classes_interested'),
                    {'json_data': json.dumps(payload)},
                    HTTP_X_REQUESTED_WITH='XMLHttpRequest')
                self.assertEqual(response.status_code, 400, payload)
                self.assertEqual(response.content, b'JSON data mis-formatted.')
        self.assertFalse(
            StudentSubjectInterest.objects.filter(user=student).exists())

    def test_mark_classes_interested_non_ajax_redirects(self):
        """A plain form POST saves the stars and redirects to the main page."""
        student = self.students[0]
        self._login_with_profile(student)
        cls = self.program.classes()[0]
        response = self.client.post(
            self._url('mark_classes_interested'),
            {'json_data': json.dumps(
                {'interested': [cls.id], 'not_interested': []})})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            StudentSubjectInterest.valid_objects().filter(
                user=student, subject=cls).exists())

    def test_mark_classes_interested_closed_deadline_not_confirmed(self):
        """A save refused by the deadline must not look like a successful one."""
        student = self.students[0]
        self._login_with_profile(student)
        cls = self.program.classes()[0]
        Permission.objects.filter(
            program=self.program,
            permission_type__in=['Student/All', 'Student/Classes',
                                 'Student/Classes/Lottery']
        ).update(end_date=datetime.now() - timedelta(days=1))
        response = self.client.post(
            self._url('mark_classes_interested'),
            {'json_data': json.dumps(
                {'interested': [cls.id], 'not_interested': []})},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        # The refusal is a page with status 200, so only the JSON reply can
        # tell the catalog that the save worked.
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'errors/program/deadline-learn.html')
        self.assertNotIn('application/json', response.headers['Content-Type'])
        self.assertFalse(
            StudentSubjectInterest.objects.filter(
                user=student, subject=cls).exists())

    def test_mark_classes_interested_reports_refused_classes(self):
        """The reply lists the classes to star that weren't stored."""
        student = self.students[0]
        self._login_with_profile(student)
        valid, invalid = list(self.program.classes())[:2]
        invalid.status = ClassStatus.CANCELLED
        invalid.save()
        response = self.client.post(
            self._url('mark_classes_interested'),
            {'json_data': json.dumps(
                {'interested': [valid.id, invalid.id], 'not_interested': []})},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.json(),
                         {'saved': True, 'refused': [invalid.id]})
        self.assertEqual(
            list(StudentSubjectInterest.valid_objects().filter(
                user=student).values_list('subject_id', flat=True)),
            [valid.id])

    def test_mark_classes_interested_restar_reuses_expired_row(self):
        """Re-starring a class unexpires the old row instead of adding one."""
        student = self.students[0]
        self._login_with_profile(student)
        cls = self.program.classes()[0]
        ssi = StudentSubjectInterest.objects.create(user=student, subject=cls)
        ssi.expire()

        response = self.client.post(
            self._url('mark_classes_interested'),
            {'json_data': json.dumps(
                {'interested': [cls.id], 'not_interested': []})},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 200)

        rows = StudentSubjectInterest.objects.filter(user=student, subject=cls)
        self.assertEqual(rows.count(), 1)
        self.assertIsNone(rows[0].end_date)

    def test_mark_classes_interested_ignores_ineligible_classes(self):
        """Classes outside the student's grade or not approved are not starred."""
        student = self.students[0]
        self._login_with_profile(student)  # grade 10
        too_old, rejected, ok = list(self.program.classes())[:3]
        ClassSubject.objects.filter(pk=too_old.pk).update(
            grade_min=11, grade_max=12)
        ClassSubject.objects.filter(pk=rejected.pk).update(
            status=ClassStatus.REJECTED)

        response = self.client.post(
            self._url('mark_classes_interested'),
            {'json_data': json.dumps({
                'interested': [too_old.id, rejected.id, ok.id],
                'not_interested': []})},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 200)
        starred = set(StudentSubjectInterest.objects.filter(
            user=student).values_list('subject_id', flat=True))
        self.assertEqual(starred, {ok.id})

    # ---------------------------------------------------------------
    # Tests: save_priorities validation and update semantics
    # ---------------------------------------------------------------
    def test_save_priorities_non_dict_value_rejected(self):
        """The single timeslot key must map to a dict of choices."""
        student = self.students[0]
        self._login_with_profile(student)
        sec = self.program.sections()[0]
        self._place(sec, self.timeslots[0])
        response = self._post_priorities(
            self.timeslots[0], [str(sec.parent_class.id)])
        self.assertEqual(response.status_code, 400)
        self.assertFalse(self._valid_priorities(student).exists())

    def test_save_priorities_unknown_timeslot_rejected(self):
        """A timeslot id that doesn't exist or isn't numeric returns 400."""
        self._login_with_profile(self.students[0])
        bogus = Event.objects.order_by('-id')[0].id + 1000
        for timeslot_id in (str(bogus), 'abc'):
            response = self.client.post(
                self._url('save_priorities'),
                {'json_data': json.dumps({timeslot_id: {'1': ''}})})
            self.assertEqual(response.status_code, 400, timeslot_id)
            self.assertEqual(response.content, b'JSON data mis-formatted.')

    def test_save_priorities_other_program_timeslot_rejected(self):
        """A timeslot that isn't in this program returns 400 and saves nothing."""
        ts = self.timeslots[0]
        sec = self.program.sections()[0]
        self._place(sec, ts)
        other = Event.objects.create(
            program=None, event_type=ts.event_type, start=ts.start,
            end=ts.end, short_description='Other', description='Other')
        student = self.students[0]
        self._login_with_profile(student)

        response = self._post_priorities(
            other, {'1': str(sec.parent_class.id)})
        self.assertEqual(response.status_code, 400)
        self.assertFalse(self._valid_priorities(student).exists())

    def test_save_priorities_non_numeric_class_rejected(self):
        """A non-numeric class id returns 400 and saves no other ranks."""
        ts = self.timeslots[0]
        sec = self.program.sections()[0]
        self._place(sec, ts)
        student = self.students[0]
        self._login_with_profile(student)

        for bad in ('abc', None, [1], 1.5, True, float('inf'), '+1', ' 1 ', '1_0', '\u0661'):
            response = self._post_priorities(
                ts, {'1': str(sec.parent_class.id), '2': bad})
            self.assertEqual(response.status_code, 400, bad)
            self.assertEqual(response.content, b'JSON data mis-formatted.')
        self.assertFalse(
            StudentRegistration.objects.filter(user=student).exists())

    def test_save_priorities_top_level_array_rejected(self):
        """A JSON array instead of an object returns 400."""
        self._login_with_profile(self.students[0])
        response = self.client.post(
            self._url('save_priorities'),
            {'json_data': json.dumps([1, 2])})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.content, b'JSON data mis-formatted.')

    def test_save_priorities_unknown_rank_rejected(self):
        """A rank outside the priority limit, or with no Priority/N type, returns 400."""
        ts = self.timeslots[0]
        sec = self.program.sections()[0]
        self._place(sec, ts)
        student = self.students[0]
        self._login_with_profile(student)
        self.assertEqual(self.program.priorityLimit(), 3)
        # Priority/4 exists but is over the limit; Priority/3 is in range but missing.
        RegistrationType.objects.get_or_create(
            name='Priority/4', category='student')
        RegistrationType.objects.filter(
            name='Priority/3', category='student').delete()

        for rank in ('3', '4', '0', '9', 'abc'):
            response = self._post_priorities(
                ts, {rank: str(sec.parent_class_id)})
            self.assertEqual(response.status_code, 400, rank)
            self.assertEqual(response.content, b'JSON data mis-formatted.')
        self.assertFalse(
            StudentRegistration.objects.filter(user=student).exists())

    def test_save_priorities_unknown_rank_saves_no_other_ranks(self):
        """A valid rank posted alongside an unknown one is not saved either."""
        ts = self.timeslots[0]
        sec = self.program.sections()[0]
        self._place(sec, ts)
        student = self.students[0]
        self._login_with_profile(student)
        RegistrationType.objects.get_or_create(
            name='Priority/1', category='student')

        response = self._post_priorities(ts, {
            '1': str(sec.parent_class_id),
            '9': str(sec.parent_class_id),
        })
        self.assertEqual(response.status_code, 400)
        self.assertFalse(
            StudentRegistration.objects.filter(user=student).exists())

    def test_save_priorities_blank_choice_expires_existing(self):
        """An empty choice clears the existing priority for that slot."""
        ts = self.timeslots[0]
        sec = self.program.sections()[0]
        self._place(sec, ts)
        student = self.students[0]
        self._priority(student, sec)

        self._login_with_profile(student)
        response = self._post_priorities(ts, {'1': ''})
        self.assertEqual(response.status_code, 302)
        self.assertFalse(self._valid_priorities(student).exists())
        self.assertEqual(
            StudentRegistration.objects.filter(
                user=student, section=sec).count(), 1,
            'Clearing a priority should expire, not delete, the row')

    def test_save_priorities_blank_choice_leaves_other_slots(self):
        """Clearing one timeslot does not touch priorities in another."""
        ts0, ts1 = self.timeslots[0], self.timeslots[1]
        sec0, sec1 = list(self.program.sections())[:2]
        self._place(sec0, ts0)
        self._place(sec1, ts1)
        student = self.students[0]
        self._priority(student, sec0)
        self._priority(student, sec1)

        self._login_with_profile(student)
        response = self._post_priorities(ts0, {'1': ''})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            list(self._valid_priorities(student).values_list(
                'section_id', flat=True)),
            [sec1.id])

    def test_save_priorities_unknown_class_skipped_and_warns(self):
        """A class id that doesn't exist is logged and skipped."""
        ts = self.timeslots[0]
        student = self.students[0]
        self._login_with_profile(student)
        bogus = ClassSubject.objects.order_by('-id')[0].id + 1000

        with self.assertLogs(self.LOGGER_NAME, level='WARNING') as log_ctx:
            response = self._post_priorities(ts, {'1': str(bogus)})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            any('Could not save priority' in e for e in log_ctx.output))
        self.assertFalse(self._valid_priorities(student).exists())

    def test_save_priorities_class_in_other_timeslot_skipped(self):
        """A class that doesn't start in the posted timeslot isn't registered."""
        ts0, ts1 = self.timeslots[0], self.timeslots[1]
        sec = self.program.sections()[0]
        self._place(sec, ts1)
        student = self.students[0]
        self._login_with_profile(student)

        with self.assertLogs(self.LOGGER_NAME, level='WARNING'):
            response = self._post_priorities(
                ts0, {'1': str(sec.parent_class.id)})
        self.assertEqual(response.status_code, 302)
        self.assertFalse(self._valid_priorities(student).exists())

    def test_save_priorities_class_outside_grade_skipped_and_warns(self):
        """Students can't prioritize a class outside their grade range."""
        ts = self.timeslots[0]
        sec = self.program.sections()[0]
        self._place(sec, ts)
        ClassSubject.objects.filter(pk=sec.parent_class_id).update(
            grade_min=11, grade_max=12)
        student = self.students[0]
        self._login_with_profile(student)  # grade 10

        with self.assertLogs(self.LOGGER_NAME, level='WARNING') as log_ctx:
            response = self._post_priorities(
                ts, {'1': str(sec.parent_class_id)})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            any('not in class grade range' in e for e in log_ctx.output))
        self.assertFalse(self._valid_priorities(student).exists())

    def test_save_priorities_collapses_duplicate_registrations(self):
        """Duplicate rows for one slot/priority are reduced to a single valid one."""
        ts = self.timeslots[0]
        sec = self.program.sections()[0]
        self._place(sec, ts)
        student = self.students[0]
        self._priority(student, sec)
        self._priority(student, sec)

        self._login_with_profile(student)
        response = self._post_priorities(ts, {'1': str(sec.parent_class_id)})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self._valid_priorities(student).count(), 1)
        self.assertEqual(
            StudentRegistration.objects.filter(user=student).count(), 2)

    def test_save_priorities_duplicate_cleanup_keeps_lowest_id(self):
        """Duplicate cleanup keeps the lowest-id row and expires the rest."""
        ts = self.timeslots[0]
        sec = self.program.sections()[0]
        self._place(sec, ts)
        student = self.students[0]
        keep, dup1, dup2 = [self._priority(student, sec) for _ in range(3)]

        self._login_with_profile(student)
        with CaptureQueriesContext(connection) as queries:
            response = self._post_priorities(ts, {'1': str(sec.parent_class_id)})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            list(self._valid_priorities(student).values_list('id', flat=True)),
            [keep.id])
        # The duplicates are fetched once, in id order, rather than sliced in
        # two separate unordered queries. They're the registrations grouped
        # by meeting time; skip the exists() check on the same queryset.
        table = StudentRegistration._meta.db_table
        fetches = [q['sql'] for q in queries.captured_queries
                   if f'FROM "{table}"' in q['sql']
                   and 'HAVING MIN("cal_event"."start")' in q['sql']
                   and not q['sql'].startswith('SELECT 1 AS')]
        self.assertEqual(len(fetches), 1, fetches)
        self.assertNotIn('LIMIT', fetches[0])
        self.assertNotIn('OFFSET', fetches[0])
        self.assertIn(f'ORDER BY "{table}"."id" ASC', fetches[0])
        for dup in (dup1, dup2):
            dup.refresh_from_db()
            self.assertFalse(dup.is_valid(), dup.id)

    def test_save_priorities_reuses_expired_registration(self):
        """Re-choosing a class unexpires the old row instead of adding one."""
        ts = self.timeslots[0]
        sec = self.program.sections()[0]
        self._place(sec, ts)
        student = self.students[0]
        sr = self._priority(student, sec)
        sr.expire()

        self._login_with_profile(student)
        response = self._post_priorities(ts, {'1': str(sec.parent_class_id)})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            list(self._valid_priorities(student).values_list('id', flat=True)),
            [sr.id])
        self.assertEqual(
            StudentRegistration.objects.filter(user=student).count(), 1)

    def test_save_priorities_changing_choice_moves_registration(self):
        """Picking a different class for a slot updates the existing row."""
        ts = self.timeslots[0]
        old, new = list(self.program.sections())[:2]
        self._place(old, ts)
        self._place(new, ts)
        student = self.students[0]
        sr = self._priority(student, old)

        self._login_with_profile(student)
        response = self._post_priorities(ts, {'1': str(new.parent_class_id)})
        self.assertEqual(response.status_code, 302)
        sr.refresh_from_db()
        self.assertEqual(sr.section_id, new.id)
        self.assertEqual(
            list(self._valid_priorities(student).values_list('id', flat=True)),
            [sr.id])

    def test_save_priorities_multiple_ranks_in_one_slot(self):
        """Each rank in the payload gets its own Priority/N registration."""
        scrmi = self.program.studentclassregmoduleinfo
        scrmi.priority_limit = 2
        scrmi.save()
        ts = self.timeslots[0]
        first, second = list(self.program.sections())[:2]
        self._place(first, ts)
        self._place(second, ts)
        student = self.students[0]

        self._login_with_profile(student)
        response = self._post_priorities(ts, {
            '1': str(first.parent_class_id),
            '2': str(second.parent_class_id)})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            list(self._valid_priorities(student, 1).values_list(
                'section_id', flat=True)), [first.id])
        self.assertEqual(
            list(self._valid_priorities(student, 2).values_list(
                'section_id', flat=True)), [second.id])

    # ---------------------------------------------------------------
    # Tests: confirm_registration with priorities set
    # ---------------------------------------------------------------
    def test_confirm_lists_priorities_in_page_and_email(self):
        """The confirmation page and email include the student's priority choices."""
        scrmi = self.program.studentclassregmoduleinfo
        scrmi.priority_limit = 2
        scrmi.save()
        ts0, ts1 = self.timeslots[0], self.timeslots[1]
        sec, unscheduled = list(self.program.sections())[:2]
        self._place(sec, ts0)
        unscheduled.meeting_times.clear()
        student = self.students[0]
        self._priority(student, sec)
        # A choice on an unscheduled section is left out, not a crash.
        self._priority(student, unscheduled)

        self._login_with_profile(student)
        mail.outbox = []
        response = self.client.post(self._url('confirm_registration'))
        self.assertEqual(response.status_code, 200)

        schedule = {ts.id: prios for ts, prios in response.context['schedule']}
        self.assertEqual(
            schedule[ts0.id],
            [('Priority 1', sec.parent_class.title),
             ('Priority 2', '(not set)')])
        self.assertEqual(
            schedule[ts1.id],
            [('Priority 1', '(not set)'), ('Priority 2', '(not set)')])
        self.assertContains(response, sec.parent_class.title)

        self.assertEqual(len(mail.outbox), 1)
        self.assertIn(sec.parent_class.title, mail.outbox[0].body)
        self.assertNotIn(unscheduled.parent_class.title, mail.outbox[0].body)


class StudentRegTwoPhaseMisconfiguredTest(StudentRegTwoPhaseBaseTest):
    """
    TwoPhase must fail cleanly if the JSON Data Module isn't enabled.
    """

    def customize_program(self):
        json_mod = ProgramModule.objects.get(handler='JSONDataModule')
        self.program.program_modules.remove(json_mod)

    def _login_student(self):
        student = random.choice(self.students)
        self.assertTrue(
            self.client.login(username=student.username, password='password'),
            "Couldn't log in as student %s" % student.username)
        return student

    def test_json_data_module_not_enabled(self):
        """Sanity check that the test program really has JSONDataModule disabled."""
        self.assertFalse(self.program.hasModule('JSONDataModule'))

    def test_main_page_still_loads(self):
        """
        The overview page itself doesn't call any JSON endpoints directly,
        so it should still load normally even when misconfigured.
        """
        self._login_student()
        response = self.client.get(
            '/learn/%s/studentreg2phase' % self.program.getUrlBase())
        self.assertEqual(response.status_code, 200)

    def test_view_classes_fails_usefully(self):
        """view_classes should show a clear error, not a broken/blank page."""
        self._login_student()
        response = self.client.get(
            '/learn/%s/view_classes' % self.program.getUrlBase())
        self.assertContains(
            response, 'JSON Data Module', status_code=500)

    def test_mark_classes_fails_usefully(self):
        """mark_classes should show a clear error, not a broken/blank page."""
        self._login_student()
        response = self.client.get(
            '/learn/%s/mark_classes' % self.program.getUrlBase())
        self.assertContains(
            response, 'JSON Data Module', status_code=500)

    def test_rank_classes_fails_usefully(self):
        """rank_classes should show a clear error, not a broken/blank page."""
        self._login_student()
        timeslot = self.program.getTimeSlots()[0]
        response = self.client.get(
            '/learn/%s/rank_classes/%d' % (self.program.getUrlBase(), timeslot.id))
        self.assertContains(
            response, 'JSON Data Module', status_code=500)
