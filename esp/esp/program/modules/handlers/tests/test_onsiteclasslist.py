import json
from types import SimpleNamespace
from unittest.mock import patch

from django.http import HttpResponse
from django.test import SimpleTestCase, RequestFactory

from esp.program.modules.handlers.onsiteclasslist import OnSiteClassList
from esp.program.models import (BooleanExpression, BooleanToken, ClassCategories, ClassSection, ClassSubject,
                                Program, RegistrationType, ScheduleConstraint,
                                ScheduleTestCategory, ScheduleTestOccupied, StudentRegistration)
from esp.program.tests import ProgramFrameworkTest
from esp.tests.util import CacheFlushTestCase, user_role_setup
from esp.users.models import ESPUser


class UpdateScheduleJsonTests(SimpleTestCase):
    """Regression tests for update_schedule_json early failure cases."""

    def setUp(self):
        self.factory = RequestFactory()
        self.module = SimpleNamespace()

    def _call(self, params):
        request = self.factory.get("/onsite/update", params)
        fn = getattr(OnSiteClassList.update_schedule_json, "method", OnSiteClassList.update_schedule_json)
        return fn(self.module, request, None, None, None, None, None, None)

    def _assert_user_not_found(self, resp):
        self.assertEqual(resp.status_code, 400)
        payload = json.loads(resp.content.decode())
        self.assertEqual(payload.get("messages"), ["User not found"])
        self.assertEqual(payload.get("sections"), [])

    def test_missing_user_param_returns_400(self):
        resp = self._call({})
        self._assert_user_not_found(resp)

    def test_non_numeric_user_param_returns_400(self):
        resp = self._call({"user": "abc"})
        self._assert_user_not_found(resp)

    def test_unknown_user_id_returns_400(self):
        with patch.object(ESPUser.objects, "get", side_effect=ESPUser.DoesNotExist):
            resp = self._call({"user": "9999"})
        self._assert_user_not_found(resp)

    def _assert_invalid_sections(self, resp):
        self.assertEqual(resp.status_code, 400)
        payload = json.loads(resp.content.decode())
        self.assertTrue(any('sections must be a JSON list' in msg for msg in payload.get('messages', [])))

    def test_sections_object_returns_400(self):
        user = SimpleNamespace(id=1)
        with patch.object(ESPUser.objects, "get", return_value=user):
            resp = self._call({"user": "1", "sections": "{}"})
        self._assert_invalid_sections(resp)

    def test_sections_scalar_returns_400(self):
        user = SimpleNamespace(id=1)
        with patch.object(ESPUser.objects, "get", return_value=user):
            resp = self._call({"user": "1", "sections": "5"})
        self._assert_invalid_sections(resp)

    def test_malformed_sections_json_returns_400(self):
        user = SimpleNamespace(id=1)
        with patch.object(ESPUser.objects, "get", return_value=user):
            resp = self._call({"user": "1", "sections": "not-json{{{"})
        self.assertEqual(resp.status_code, 400)
        payload = json.loads(resp.content.decode())
        self.assertTrue(any('could not parse' in msg for msg in payload.get('messages', [])))


class UpdateScheduleJsonSanitizationTests(ProgramFrameworkTest):
    """update_schedule_json must cast section IDs to ints, drop invalid
    entries, dedupe, and reject oversized lists (#4268)."""

    def setUp(self):
        super().setUp(
            num_timeslots=1,
            num_teachers=1,
            classes_per_teacher=1,
            sections_per_class=1,
            num_rooms=1,
            num_students=1,
        )
        self.schedule_randomly()
        self.add_user_profiles()
        self.student = self.students[0]
        self.section = self.program.sections()[0]
        self.factory = RequestFactory()
        self.admin = self.admins[0]

    def _call(self, sections_param):
        request = self.factory.get('/onsite/update_schedule_json', {
            'user': str(self.student.id),
            'sections': sections_param,
        })
        request.user = self.admin
        fn = getattr(OnSiteClassList.update_schedule_json, 'method', OnSiteClassList.update_schedule_json)
        module = SimpleNamespace(program=self.program)
        return fn(module, request, None, None, None, None, None, self.program)

    def test_invalid_and_duplicate_entries_are_sanitized(self):
        resp = self._call(json.dumps(['junk', self.section.id, self.section.id]))
        self.assertEqual(resp.status_code, 200)
        data = json.loads(resp.content.decode())
        self.assertTrue(any('ignored invalid section ID' in msg for msg in data['messages']))
        #   The duplicate entry must have been collapsed to a single attempt.
        add_messages = [m for m in data['messages'] if m.startswith('Added') or m.startswith('Failed to add')]
        self.assertEqual(len(add_messages), 1)

    def test_all_invalid_entries_rejected_without_wiping_schedule(self):
        self.section.preregister_student(self.student)
        resp = self._call(json.dumps(['junk']))
        self.assertEqual(resp.status_code, 400)
        self.assertTrue(
            StudentRegistration.valid_objects().filter(user=self.student, section=self.section).exists()
        )

    def test_oversized_list_returns_400(self):
        resp = self._call(json.dumps(list(range(300))))
        self.assertEqual(resp.status_code, 400)
        data = json.loads(resp.content.decode())
        self.assertTrue(any('too many sections' in msg for msg in data['messages']))

    def test_float_and_bool_entries_are_rejected(self):
        #   int(1.0) == 1 and int(True) == 1, so strict validation must
        #   reject floats (even 1.0) and bools instead of coercing them.
        resp = self._call(json.dumps([1.0, True, False, self.section.id]))
        self.assertEqual(resp.status_code, 200)
        data = json.loads(resp.content.decode())
        self.assertEqual(sum('ignored invalid section ID' in msg for msg in data['messages']), 3)
        add_messages = [m for m in data['messages'] if m.startswith('Added') or m.startswith('Failed to add')]
        self.assertEqual(len(add_messages), 1)

    def test_mixed_list_with_non_integer_sanitized(self):
        #   Regression for Copilot review: list containing non-integers
        #   like ["abc", 12] must sanitize, not 500 or wipe.
        resp = self._call(json.dumps(['abc', self.section.id]))
        self.assertEqual(resp.status_code, 200)
        data = json.loads(resp.content.decode())
        self.assertTrue(any('ignored invalid section ID' in msg for msg in data['messages']))

    def test_all_floats_rejected_without_wiping_schedule(self):
        self.section.preregister_student(self.student)
        resp = self._call(json.dumps([1.0, 2.5]))
        self.assertEqual(resp.status_code, 400)
        self.assertTrue(
            StudentRegistration.valid_objects().filter(user=self.student, section=self.section).exists()
        )

    def test_malformed_json_returns_400_without_wiping_schedule(self):
        self.section.preregister_student(self.student)
        request = self.factory.get('/onsite/update_schedule_json', {
            'user': str(self.student.id),
            'sections': 'not-json{{{',
        })
        request.user = self.admin
        fn = getattr(OnSiteClassList.update_schedule_json, 'method', OnSiteClassList.update_schedule_json)
        module = SimpleNamespace(program=self.program)
        resp = fn(module, request, None, None, None, None, None, self.program)
        self.assertEqual(resp.status_code, 400)
        data = json.loads(resp.content.decode())
        self.assertTrue(any('could not parse' in msg for msg in data['messages']))
        self.assertTrue(
            StudentRegistration.valid_objects().filter(user=self.student, section=self.section).exists()
        )


class PrintScheduleStatusTests(SimpleTestCase):
    """Regression tests for printschedule_status early failure cases."""

    def setUp(self):
        self.factory = RequestFactory()
        self.module = SimpleNamespace()

    def _call(self, params):
        request = self.factory.get("/onsite/printschedule", params)
        fn = getattr(OnSiteClassList.printschedule_status, "method", OnSiteClassList.printschedule_status)
        return fn(self.module, request, None, None, None, None, None, None)

    def _assert_user_not_found(self, resp):
        self.assertEqual(resp.status_code, 400)
        payload = json.loads(resp.content.decode())
        self.assertIn("message", payload)

    def test_missing_user_param_returns_400(self):
        resp = self._call({})
        self._assert_user_not_found(resp)

    def test_non_numeric_user_param_returns_400(self):
        resp = self._call({"user": "abc"})
        self._assert_user_not_found(resp)

    def test_unknown_user_id_returns_400(self):
        with patch.object(ESPUser.objects, "get", side_effect=ESPUser.DoesNotExist):
            resp = self._call({"user": "9999"})
        self._assert_user_not_found(resp)


class SectionDataTests(ProgramFrameworkTest):
    """Tests for OnSiteClassList.section_data"""

    def setUp(self):
        super().setUp(
            num_timeslots=1,
            num_teachers=2,
            classes_per_teacher=1,
            sections_per_class=1,
            num_rooms=2,
            num_students=0,
        )
        self.section = self.program.sections()[0]
        self.result = OnSiteClassList.section_data(self.section)

    def test_section_data_has_required_keys(self):
        """Returned dict must contain exactly the five expected keys."""
        self.assertEqual(set(self.result.keys()), {'id', 'emailcode', 'title', 'teachers', 'rooms'})

    def test_section_data_id_matches(self):
        """result['id'] must equal the section's pk."""
        self.assertEqual(self.result['id'], self.section.id)

    def test_section_data_title_matches(self):
        """result['title'] must equal section.title()."""
        self.assertEqual(self.result['title'], self.section.title())

    def test_section_data_teachers_is_string(self):
        """result['teachers'] must be a string containing at least one teacher's name."""
        self.assertIsInstance(self.result['teachers'], str)
        # section_data builds the string from list(sec.teachers)
        teachers = list(self.section.teachers)
        self.assertTrue(len(teachers) > 0, "Expected at least one teacher on this section")
        self.assertIn(teachers[0].name(), self.result['teachers'])

    def test_section_data_rooms_is_string(self):
        """result['rooms'] must be a string (may be empty if the section has no room assigned)."""
        self.assertIsInstance(self.result['rooms'], str)

    def test_section_data_emailcode_is_string(self):
        """result['emailcode'] must be a non-empty string."""
        self.assertIsInstance(self.result['emailcode'], str)
        self.assertTrue(len(self.result['emailcode']) > 0)


class ClasschangeGridRefreshIntervalTests(SimpleTestCase):
    """classchange_grid passes the refresh Tag to the template in ms."""

    def _refresh_interval_ms(self, tag_value):
        prog = SimpleNamespace(
            getTimeSlots=lambda: [],
            dates=lambda: [],
            open_class_category=SimpleNamespace(id=1, symbol='O', category='Open'),
        )
        module = SimpleNamespace(baseDir=lambda: '')
        request = RequestFactory().get('/onsite/classchange_grid')
        fn = getattr(OnSiteClassList.classchange_grid, 'method', OnSiteClassList.classchange_grid)
        with patch('esp.program.modules.handlers.onsiteclasslist.Tag.getTag', return_value=tag_value), \
                patch('esp.program.modules.handlers.onsiteclasslist.Printer.objects.all') as mocked_printers, \
                patch('esp.program.modules.handlers.onsiteclasslist.render_to_response') as mocked_render:
            mocked_printers.return_value.values_list.return_value = []
            fn(module, request, None, None, None, None, None, prog)
        return mocked_render.call_args[0][2]['refresh_interval_ms']

    def test_tag_value_is_converted_to_ms(self):
        self.assertEqual(self._refresh_interval_ms('45'), 45000)

    def test_value_below_minimum_is_clamped(self):
        self.assertEqual(self._refresh_interval_ms('0'), 10000)

    def test_non_numeric_value_falls_back_to_default(self):
        self.assertEqual(self._refresh_interval_ms('abc'), 30000)


class CatalogStatusTests(ProgramFrameworkTest):
    """Tests for OnSiteClassList.catalog_status"""

    def setUp(self):
        super().setUp(
            num_timeslots=2,
            num_teachers=2,
            classes_per_teacher=1,
            sections_per_class=1,
            num_rooms=2,
            num_students=0,
        )
        self.factory = RequestFactory()
        self.admin = self.admins[0]

    def _call(self):
        request = self.factory.get('/onsite/catalog')
        request.user = self.admin
        fn = getattr(OnSiteClassList.catalog_status, 'method', OnSiteClassList.catalog_status)
        module = SimpleNamespace()
        return fn(module, request, None, None, None, None, None, self.program)

    def test_returns_200(self):
        """catalog_status must return 200."""
        resp = self._call()
        self.assertEqual(resp.status_code, 200)

    def test_content_type_is_json(self):
        """Response Content-Type must include application/json."""
        resp = self._call()
        self.assertIn('application/json', resp['Content-Type'])

    def test_top_level_keys(self):
        """Parsed JSON body must have exactly classes, sections, timeslots, categories."""
        resp = self._call()
        data = json.loads(resp.content)
        self.assertEqual(set(data.keys()), {'classes', 'sections', 'timeslots', 'categories'})

    def test_classes_structure(self):
        """data['classes'] must be a list and first entry must have id, title, grade_min, grade_max, teacher_names."""
        resp = self._call()
        data = json.loads(resp.content)
        self.assertIsInstance(data['classes'], list)
        if data['classes']:
            entry = data['classes'][0]
            for key in ('id', 'title', 'grade_min', 'grade_max', 'teacher_names'):
                self.assertIn(key, entry)

    def test_sections_structure(self):
        """data['sections'] must be a list and first entry must have id, parent_class__id, enrolled_students, capacity."""
        resp = self._call()
        data = json.loads(resp.content)
        self.assertIsInstance(data['sections'], list)
        if data['sections']:
            entry = data['sections'][0]
            for key in ('id', 'parent_class__id', 'enrolled_students', 'capacity'):
                self.assertIn(key, entry)

    def test_timeslots_structure(self):
        """data['timeslots'] must be a list of 3-element entries; program has 2 timeslots so index 0 is safe."""
        resp = self._call()
        data = json.loads(resp.content)
        self.assertIsInstance(data['timeslots'], list)
        self.assertEqual(len(data['timeslots']), 2)
        self.assertEqual(len(data['timeslots'][0]), 3)

    def test_categories_non_empty(self):
        """data['categories'] must be non-empty; first entry must have id, symbol, category."""
        resp = self._call()
        data = json.loads(resp.content)
        self.assertGreater(len(data['categories']), 0)
        entry = data['categories'][0]
        for key in ('id', 'symbol', 'category'):
            self.assertIn(key, entry)

    def test_status_filter_excludes_rejected_class(self):
        """A class with status=-10 (rejected) must not appear in data['classes']."""
        cls = self.program.classes()[0]
        original_status = cls.status
        cls.status = -10
        cls.save()
        self.addCleanup(cls.__class__.objects.filter(pk=cls.pk).update, status=original_status)

        resp = self._call()
        data = json.loads(resp.content)
        class_ids = [c['id'] for c in data['classes']]
        self.assertNotIn(cls.id, class_ids)


class EnrollmentStatusTests(ProgramFrameworkTest):
    """Tests for OnSiteClassList.enrollment_status"""

    def setUp(self):
        super().setUp(
            num_timeslots=2,
            num_teachers=2,
            classes_per_teacher=1,
            sections_per_class=1,
            num_rooms=2,
            num_students=3,
        )
        self.schedule_randomly()
        self.add_user_profiles()
        self.factory = RequestFactory()
        self.admin = self.admins[0]
        # Enrolling students into sections
        for student in self.students:
            for section in self.program.sections()[:1]:
                section.preregister_student(student)
        self.enrolled_section = self.program.sections()[0]

    def _call(self):
        request = self.factory.get('/onsite/enrollment_status')
        request.user = self.admin
        fn = getattr(OnSiteClassList.enrollment_status, 'method', OnSiteClassList.enrollment_status)
        module = SimpleNamespace()
        return fn(module, request, None, None, None, None, None, self.program)

    def test_returns_200(self):
        """enrollment_status must return 200."""
        resp = self._call()
        self.assertEqual(resp.status_code, 200)

    def test_content_type_is_json(self):
        """Response Content-Type must include application/json."""
        resp = self._call()
        self.assertIn('application/json', resp['Content-Type'])

    def test_returns_list(self):
        """Parsed JSON body must be a list."""
        resp = self._call()
        data = json.loads(resp.content)
        self.assertIsInstance(data, list)

    def test_enrolled_pair_appears(self):
        """[student.id, section.id] pair for an enrolled student must appear in the result."""
        resp = self._call()
        data = json.loads(resp.content)
        student = self.students[0]
        expected_pair = [student.id, self.enrolled_section.id]
        self.assertIn(expected_pair, data)

    def test_only_enrolled_relationship(self):
        """A non-Enrolled registration must not duplicate the enrolled pair."""
        # Created a Waitlisted registration for students[0] on the same section
        waitlisted_rt, _ = RegistrationType.objects.get_or_create(
            name='Waitlisted', category='student'
        )
        StudentRegistration.objects.create(
            user=self.students[0],
            section=self.enrolled_section,
            relationship=waitlisted_rt,
        )
        resp = self._call()
        data = json.loads(resp.content)
        # The enrolled pair should appear exactly once (waitlisted is excluded)
        student = self.students[0]
        expected_pair = [student.id, self.enrolled_section.id]
        count = data.count(expected_pair)
        self.assertEqual(count, 1)

    def test_excluded_when_section_status_negative(self):
        """Students enrolled in a section with status <= 0 must not appear in the result."""
        original_status = self.enrolled_section.status
        self.enrolled_section.status = -10
        self.enrolled_section.save()
        self.addCleanup(
            self.enrolled_section.__class__.objects.filter(pk=self.enrolled_section.pk).update,
            status=original_status,
        )
        resp = self._call()
        data = json.loads(resp.content)
        user_ids_in_result = [pair[0] for pair in data]
        self.assertNotIn(self.students[0].id, user_ids_in_result)


class CountsStatusTests(ProgramFrameworkTest):
    """Tests for OnSiteClassList.counts_status"""

    def setUp(self):
        super().setUp(
            num_timeslots=2,
            num_teachers=2,
            classes_per_teacher=1,
            sections_per_class=1,
            num_rooms=2,
            num_students=3,
        )
        self.schedule_randomly()
        self.add_user_profiles()
        self.factory = RequestFactory()
        self.admin = self.admins[0]
        # Enroll students into sections
        for student in self.students:
            for section in self.program.sections()[:1]:
                section.preregister_student(student)
        self.enrolled_section = self.program.sections()[0]

    def _call(self):
        request = self.factory.get('/onsite/counts_status')
        request.user = self.admin
        fn = getattr(OnSiteClassList.counts_status, 'method', OnSiteClassList.counts_status)
        module = SimpleNamespace()
        return fn(module, request, None, None, None, None, None, self.program)

    def test_returns_200(self):
        """counts_status must return 200."""
        resp = self._call()
        self.assertEqual(resp.status_code, 200)

    def test_content_type_is_json(self):
        """Response Content-Type must include application/json."""
        resp = self._call()
        self.assertIn('application/json', resp['Content-Type'])

    def test_returns_list_of_triples(self):
        """Parsed JSON body must be a list; each entry must have exactly 3 elements."""
        resp = self._call()
        data = json.loads(resp.content)
        self.assertIsInstance(data, list)
        for entry in data:
            self.assertEqual(len(entry), 3)

    def test_triple_structure(self):
        """Each triple must have int section id, int enrolled count, int attending count."""
        resp = self._call()
        data = json.loads(resp.content)
        for entry in data:
            self.assertIsInstance(entry[0], int)
            self.assertIsInstance(entry[1], int)
            self.assertIsInstance(entry[2], int)

    def test_enrolled_count_reflects_registrations(self):
        """The enrolled count for the enrolled_section must be >= number of students enrolled."""
        resp = self._call()
        data = json.loads(resp.content)
        section_entry = next(
            (entry for entry in data if entry[0] == self.enrolled_section.id), None
        )
        self.assertIsNotNone(section_entry, "enrolled_section not found in counts_status result")
        self.assertGreaterEqual(section_entry[1], len(self.students))

    def test_status_filter(self):
        """A section with status <= 0 must not appear in the result."""
        original_status = self.enrolled_section.status
        self.enrolled_section.status = -10
        self.enrolled_section.save()
        self.addCleanup(
            self.enrolled_section.__class__.objects.filter(pk=self.enrolled_section.pk).update,
            status=original_status,
        )
        resp = self._call()
        data = json.loads(resp.content)
        section_ids = [entry[0] for entry in data]
        self.assertNotIn(self.enrolled_section.id, section_ids)


class FullStatusTests(ProgramFrameworkTest):
    """Tests for OnSiteClassList.full_status"""

    def setUp(self):
        super().setUp(
            num_timeslots=2,
            num_teachers=2,
            classes_per_teacher=1,
            sections_per_class=1,
            num_rooms=2,
            num_students=0,
        )
        self.schedule_randomly()
        self.factory = RequestFactory()
        self.admin = self.admins[0]

    def _call(self):
        request = self.factory.get('/onsite/full_status')
        request.user = self.admin
        fn = getattr(OnSiteClassList.full_status, 'method', OnSiteClassList.full_status)
        module = SimpleNamespace()
        return fn(module, request, None, None, None, None, None, self.program)

    def test_returns_200(self):
        """full_status must return HTTP 200."""
        resp = self._call()
        self.assertEqual(resp.status_code, 200)

    def test_content_type_is_json(self):
        """Response Content-Type must include application/json."""
        resp = self._call()
        self.assertIn('application/json', resp['Content-Type'])

    def test_returns_list_of_pairs(self):
        """Parsed JSON body must be a list; each entry must have exactly 2 elements."""
        resp = self._call()
        data = json.loads(resp.content)
        self.assertIsInstance(data, list)
        for entry in data:
            self.assertEqual(len(entry), 2)

    def test_pair_structure(self):
        """Each pair must be [int section_id, bool is_full]."""
        resp = self._call()
        data = json.loads(resp.content)
        for entry in data:
            self.assertIsInstance(entry[0], int)
            self.assertIsInstance(entry[1], bool)

    def test_not_full_section_returns_false(self):
        """Sections with 0 enrolled students must not be full (entry[1] == False)."""
        resp = self._call()
        data = json.loads(resp.content)
        section = self.program.sections()[0]
        entry = next((e for e in data if e[0] == section.id), None)
        self.assertIsNotNone(entry, "Section not found in full_status result")
        self.assertEqual(entry[1], False)

    def test_status_filter(self):
        """A section with status <= 0 must not appear in the result."""
        section = self.program.sections()[0]
        original_status = section.status
        section.status = -10
        section.save()
        self.addCleanup(
            section.__class__.objects.filter(pk=section.pk).update,
            status=original_status,
        )
        resp = self._call()
        data = json.loads(resp.content)
        section_ids = [entry[0] for entry in data]
        self.assertNotIn(section.id, section_ids)

    def test_full_section_returns_true(self):
        """A section where enrolled_students >= capacity must return is_full == True."""
        section = self.program.sections()[0]
        original_enrolled = section.enrolled_students
        capacity = section.capacity
        section.enrolled_students = capacity + 5
        section.save(update_fields=['enrolled_students'])
        self.addCleanup(
            section.__class__.objects.filter(pk=section.pk).update,
            enrolled_students=original_enrolled,
        )
        resp = self._call()
        data = json.loads(resp.content)
        entry = next((e for e in data if e[0] == section.id), None)
        self.assertIsNotNone(entry, "Section not found in full_status result")
        self.assertTrue(entry[1])

    def test_query_count_is_bounded_and_avoids_n_plus_one(self):
        """Proof for issue #4385: full_status must execute a bounded number
        of queries (O(1)) regardless of the number of class sections, rather
        than producing N+1 queries from per-section isFull() loops."""
        from django.db import connection, reset_queries
        from django.conf import settings
        from esp.program.models import ClassSection

        self._call()

        old_debug = settings.DEBUG
        settings.DEBUG = True
        try:
            reset_queries()
            self._call()
            initial_query_count = len(connection.queries)

            first_sec = self.program.sections()[0]
            new_secs = [
                ClassSection.objects.create(parent_class=first_sec.parent_class, status=10)
                for _ in range(18)
            ]
            meeting_times = list(first_sec.meeting_times.all())
            for section in new_secs:
                section.meeting_times.set(meeting_times)
            self.addCleanup(
                ClassSection.objects.filter(id__in=[s.id for s in new_secs]).delete
            )

            reset_queries()
            self._call()
            scaled_query_count = len(connection.queries)

            self.assertEqual(
                scaled_query_count,
                initial_query_count,
                f"Query count scaled with number of sections: {initial_query_count} -> {scaled_query_count}"
            )
            self.assertLessEqual(scaled_query_count, 10)
        finally:
            settings.DEBUG = old_debug

    def test_query_count_is_bounded_and_avoids_n_plus_one_in_attendance_mode(self):
        """Proof for issue #4385: full_status must execute a bounded number
        of queries (O(1)) in attendance switch mode (Mode 2) where switch_time
        has passed and >= 5 students are checked into the program."""
        from django.db import connection, reset_queries
        from django.conf import settings
        from django.contrib.contenttypes.models import ContentType
        from esp.program.models import ClassSection
        from esp.tagdict.models import Tag
        from esp.users.models import ESPUser, Record, RecordType

        Tag.setTag('switch_time_program_attendance', target=self.program, value='00:00')
        prog_ct = ContentType.objects.get_for_model(self.program)
        self.addCleanup(
            Tag.objects.filter(
                key='switch_time_program_attendance',
                content_type=prog_ct,
                object_id=self.program.id,
            ).delete
        )

        rec_type = RecordType.objects.get(name='attended')
        attn_users = [
            ESPUser.objects.create(
                username=f'attn_test_student_{i}',
                email=f'attn_{i}@example.com',
            )
            for i in range(5)
        ]
        for u in attn_users:
            Record.objects.create(user=u, program=self.program, event=rec_type)

        self.addCleanup(
            Record.objects.filter(user__in=attn_users, program=self.program).delete
        )
        self.addCleanup(
            ESPUser.objects.filter(id__in=[u.id for u in attn_users]).delete
        )

        self._call()

        old_debug = settings.DEBUG
        settings.DEBUG = True
        try:
            reset_queries()
            self._call()
            initial_query_count = len(connection.queries)

            first_sec = self.program.sections()[0]
            new_secs = [
                ClassSection.objects.create(parent_class=first_sec.parent_class, status=10)
                for _ in range(18)
            ]
            meeting_times = list(first_sec.meeting_times.all())
            for section in new_secs:
                section.meeting_times.set(meeting_times)
            self.addCleanup(
                ClassSection.objects.filter(id__in=[s.id for s in new_secs]).delete
            )

            reset_queries()
            self._call()
            scaled_query_count = len(connection.queries)

            self.assertEqual(
                scaled_query_count,
                initial_query_count,
                f"Query count scaled with sections in attendance mode: {initial_query_count} -> {scaled_query_count}"
            )
            self.assertLessEqual(scaled_query_count, 10)
        finally:
            settings.DEBUG = old_debug

    def test_attendance_mode_fullness_evaluation(self):
        """In attendance switch mode (Mode 2), verify that section fullness
        is evaluated against checked-in students rather than raw enrollment."""
        from django.contrib.contenttypes.models import ContentType
        from esp.program.models import RegistrationType, StudentRegistration
        from esp.tagdict.models import Tag
        from esp.users.models import ESPUser, Record, RecordType

        section = self.program.sections()[0]
        capacity = section.capacity
        self.assertGreater(capacity, 0)

        Tag.setTag('switch_time_program_attendance', target=self.program, value='00:00')
        prog_ct = ContentType.objects.get_for_model(self.program)
        self.addCleanup(
            Tag.objects.filter(
                key='switch_time_program_attendance',
                content_type=prog_ct,
                object_id=self.program.id,
            ).delete
        )

        rec_type = RecordType.objects.get(name='attended')
        rt_enrolled = RegistrationType.objects.get(name='Enrolled')

        attn_users = [
            ESPUser.objects.create(
                username=f'attn_eval_user_{i}',
                email=f'attn_eval_{i}@example.com',
            )
            for i in range(max(5, capacity))
        ]
        for u in attn_users:
            Record.objects.create(user=u, program=self.program, event=rec_type)

        self.addCleanup(
            Record.objects.filter(user__in=attn_users, program=self.program).delete
        )
        self.addCleanup(
            ESPUser.objects.filter(id__in=[u.id for u in attn_users]).delete
        )

        orig_enrolled = section.enrolled_students
        section.enrolled_students = capacity + 5
        section.save(update_fields=['enrolled_students'])
        self.addCleanup(
            section.__class__.objects.filter(pk=section.pk).update,
            enrolled_students=orig_enrolled,
        )

        resp = self._call()
        data = json.loads(resp.content)
        entry = next((e for e in data if e[0] == section.id), None)
        self.assertIsNotNone(entry)
        self.assertFalse(entry[1], "Section should not be full when checked-in students count is 0")

        created_regs = []
        for i in range(capacity):
            reg = StudentRegistration.objects.create(
                section=section,
                user=attn_users[i],
                relationship=rt_enrolled,
            )
            created_regs.append(reg)
        self.addCleanup(
            StudentRegistration.objects.filter(id__in=[r.id for r in created_regs]).delete
        )

        resp = self._call()
        data = json.loads(resp.content)
        entry = next((e for e in data if e[0] == section.id), None)
        self.assertIsNotNone(entry)
        self.assertTrue(entry[1], "Section should be full when checked-in students >= capacity")


class StudentsStatusTests(ProgramFrameworkTest):
    """Tests for OnSiteClassList.students_status"""

    def setUp(self):
        super().setUp(
            num_timeslots=1,
            num_teachers=1,
            classes_per_teacher=1,
            sections_per_class=1,
            num_rooms=1,
            num_students=5,
        )
        self.add_user_profiles()

        # Seed one extra student who has no registration profile
        # It makes sure that a q='student' search always returns both has_profile=True and
        # has_profile=False rows so the sort assertion is never skipped.
        no_profile_student, _ = ESPUser.objects.get_or_create(
            username='student_noprofile',
            defaults={
                'first_name': 'student_noprofile',
                'last_name': 'student_noprofile',
                'email': 'student_noprofile@learningu.org',
            },
        )
        no_profile_student.makeRole('Student')
        self.no_profile_student = no_profile_student

        self.factory = RequestFactory()
        self.admin = self.admins[0]

    def _call(self, params=None):
        request = self.factory.get('/onsite/students', params or {})
        request.user = self.admin
        fn = getattr(OnSiteClassList.students_status, 'method', OnSiteClassList.students_status)
        module = SimpleNamespace(program=self.program)
        return fn(module, request, None, None, None, None, None, self.program)

    def test_returns_200(self):
        """students_status must return HTTP 200."""
        resp = self._call()
        self.assertEqual(resp.status_code, 200)

    def test_content_type_is_json(self):
        """Response Content-Type must include application/json."""
        resp = self._call()
        self.assertIn('application/json', resp['Content-Type'])

    def test_returns_list(self):
        """Parsed JSON body must be a list."""
        resp = self._call()
        data = json.loads(resp.content)
        self.assertIsInstance(data, list)

    def test_entry_structure(self):
        """Each entry must be a 4-element list: [id, last_name, first_name, has_profile_bool]."""
        resp = self._call()
        data = json.loads(resp.content)
        self.assertGreater(len(data), 0, "Expected at least one student entry")
        entry = data[0]
        self.assertEqual(len(entry), 4)
        self.assertIsInstance(entry[3], bool)

    def test_known_student_appears(self):
        """self.students[0].id must appear in the result."""
        resp = self._call()
        data = json.loads(resp.content)
        ids = [e[0] for e in data]
        self.assertIn(self.students[0].id, ids)

    def test_profile_students_sorted_first(self):
        """Entries with has_profile == True must all come before entries with has_profile == False."""
        resp = self._call({'q': 'student'})
        data = json.loads(resp.content)
        # Find the index of the first False entry
        false_indices = [i for i, e in enumerate(data) if e[3] is False]
        true_indices = [i for i, e in enumerate(data) if e[3] is True]
        if false_indices and true_indices:
            self.assertLess(
                max(true_indices),
                min(false_indices),
                "All True entries must precede all False entries",
            )

    def test_search_returns_matching_student(self):
        """Searching by a student's first name prefix must return that student."""
        student = self.students[0]
        query = student.first_name[:4]
        resp = self._call({'q': query})
        data = json.loads(resp.content)
        ids = [e[0] for e in data]
        self.assertIn(student.id, ids)

    def test_search_limits_to_20_results(self):
        """Search results must be capped at 20 entries.
        This test creates 21 extra users with first_name student.
        """
        bulk_users = []
        for i in range(21):
            bulk_users.append(ESPUser(
                username=f'student_bulk_{i}',
                first_name=f'student_bulk_{i}',
                last_name='Bulk',
                email=f'student_bulk_{i}@learningu.org',
            ))
        ESPUser.objects.bulk_create(bulk_users)
        resp = self._call({'q': 'student'})
        data = json.loads(resp.content)
        self.assertLessEqual(len(data), 20)

    def test_search_has_profile_flag(self):
        """A student with a profile must have entry[3] == True when found via search."""
        student = self.students[0]
        query = student.first_name[:4]
        resp = self._call({'q': query})
        data = json.loads(resp.content)
        entry = next((e for e in data if e[0] == student.id), None)
        self.assertIsNotNone(entry, "Student not found in search results")
        self.assertTrue(entry[3])


class ClassListReloadTests(ProgramFrameworkTest):
    """The scrolling onsite class list should reload once it reaches the end
    of a scroll cycle, rather than on a fixed timer that can interrupt the
    list mid-scroll.
    """

    def setUp(self):
        super().setUp(
            num_timeslots=2,
            num_teachers=2,
            classes_per_teacher=1,
            sections_per_class=1,
            num_rooms=2,
            num_students=0,
        )
        self.factory = RequestFactory()
        self.admin = self.admins[0]

    def _render(self, options):
        request = self.factory.get('/onsite/classlist', options)
        request.user = self.admin
        module = SimpleNamespace(
            program=self.program,
            baseDir=lambda: 'program/modules/onsiteclasslist/'
        )
        resp = OnSiteClassList.classList_base(
            module,
            request,
            'onsite',
            None,
            None,
            None,
            None,
            self.program,
            options=options,
            template_name='classlist.html',
        )
        resp.render()
        return resp.content.decode()

    def test_no_meta_refresh_tag(self):
        """The page must not use a blind <meta http-equiv="refresh"> reload."""
        content = self._render({'refresh': '30', 'scrollspeed': '1'})
        self.assertNotIn('http-equiv="refresh"', content)

    def test_refresh_interval_reflects_option(self):
        """Refresh option should be passed to JS as milliseconds."""
        content = self._render({'refresh': '30', 'scrollspeed': '1'})
        self.assertIn('refresh_interval_ms = 30 * 1000', content)

    def test_refresh_option_respects_server_minimum(self):
        """Refresh values below the configured minimum should be clamped."""
        content = self._render({'refresh': '1', 'scrollspeed': '1'})
        self.assertNotIn('refresh_interval_ms = 1 * 1000', content)

    def test_scroll_checks_elapsed_time_before_reloading(self):
        """Reload should happen only after checking elapsed time when the
        scroll wraps around."""
        content = self._render({'refresh': '30', 'scrollspeed': '1'})

        wrap_index = content.index('elt1.offsetHeight + scroll_offset < 0')
        check_index = content.index(
            'Date.now() - page_load_time >= refresh_interval_ms'
        )
        reload_index = content.index('location.reload()')

        self.assertLess(wrap_index, check_index)
        self.assertLess(check_index, reload_index)

    def test_refresh_non_numeric_fallback(self):
        """Non-numeric refresh should fall back to 120."""
        content = self._render({'refresh': '2 minutes', 'scrollspeed': '1'})
        self.assertIn('refresh_interval_ms = 120 * 1000', content)

    def test_refresh_empty_fallback(self):
        """Empty refresh should fall back to 120."""
        content = self._render({'refresh': '', 'scrollspeed': '1'})
        self.assertIn('refresh_interval_ms = 120 * 1000', content)

    def test_scrollspeed_non_numeric_fallback(self):
        """Non-numeric scrollspeed should fall back to 1.0."""
        content = self._render({'refresh': '120', 'scrollspeed': '2 fast'})
        self.assertIn('scroll_offset -= 1.0;', content)

    def test_scrollspeed_fractional_scale_factor(self):
        """Fractional scrollspeed should be preserved (float parsing, not int)."""
        content = self._render({'refresh': '120', 'scrollspeed': '0.5'})
        self.assertIn('scroll_offset -= 0.5;', content)

    def test_scrollspeed_nan_fallback(self):
        """scrollspeed='nan' is a valid float() input but non-finite; must fall back to 1.0."""
        content = self._render({'refresh': '120', 'scrollspeed': 'nan'})
        self.assertIn('scroll_offset -= 1.0;', content)

    def test_scrollspeed_inf_fallback(self):
        """scrollspeed='inf' is a valid float() input but non-finite; must fall back to 1.0."""
        content = self._render({'refresh': '120', 'scrollspeed': 'inf'})
        self.assertIn('scroll_offset -= 1.0;', content)

    def test_scrollspeed_overflow_fallback(self):
        """scrollspeed='1e309' overflows to inf (non-finite); must fall back to 1.0."""
        content = self._render({'refresh': '120', 'scrollspeed': '1e309'})
        self.assertIn('scroll_offset -= 1.0;', content)


class OnsiteAuthorizationTests(CacheFlushTestCase):
    """Integration-level tests for the needs_onsite access guard on catalog_status.
    Uses CacheFlushTestCase directly to allow control over users and permissions.
    """

    def setUp(self):
        super().setUp()
        user_role_setup()

        # create a student (no onsite/admin access)
        self.student = ESPUser.objects.create_user(
            username='auth_test_student',
            password='password',
            email='auth_student@test.com',
            first_name='Auth',
            last_name='Student',
        )
        self.student.makeRole('Student')

        # create an admin user.
        self.admin = ESPUser.objects.create_user(
            username='auth_test_admin',
            password='password',
            email='auth_admin@test.com',
            first_name='Auth',
            last_name='Admin',
        )
        self.admin.makeRole('Administrator')

        # create a minimal program.
        self.program = Program.objects.create(
            name='Auth Test Program',
            url='authtest/2222',
            grade_min=7,
            grade_max=12,
        )

        self.factory = RequestFactory()

    def _call_catalog_status(self, user):
        """Call the needs_onsite-wrapped catalog_status with the given user.
        Returns the HttpResponse produced by the decorator or the view itself.
        """
        request = self.factory.get('/onsite/%s/catalog_status' % self.program.url)
        request.user = user
        request.session = self.client.session
        wrapped_fn = OnSiteClassList.catalog_status
        module = SimpleNamespace(program=self.program)
        return wrapped_fn(module, request, 'onsite', None, None, None, None, self.program)

    def test_anonymous_user_redirected(self):
        """An unauthenticated request must be redirected to the login page."""
        from django.contrib.auth.models import AnonymousUser
        anonymous = AnonymousUser()
        resp = self._call_catalog_status(anonymous)
        self.assertEqual(resp.status_code, 302)
        location = resp.get('Location', '')
        self.assertIn('login', location)

    def test_student_denied(self):
        """A student must not receive a successful JSON response.
        needs_onsite renders errors/program/notonsite.html when access is denied,
        so the response is not valid JSON.
        """
        resp = self._call_catalog_status(self.student)
        self.assertNotIn('application/json', resp.get('Content-Type', ''))

    def test_admin_gets_200(self):
        """A user in the Administrator group must pass the guard and get JSON."""
        resp = self._call_catalog_status(self.admin)
        self.assertEqual(resp.status_code, 200)
        self.assertIn('application/json', resp.get('Content-Type', ''))


class ClassListFullStatusTests(ProgramFrameworkTest):
    """The scrolling onsite class list should mark classes that fill up mid-scroll,
    using full_status with the same fullness check as the list."""

    def setUp(self):
        super().setUp(
            num_timeslots=2,
            num_teachers=2,
            classes_per_teacher=1,
            sections_per_class=1,
            num_rooms=2,
            num_students=0,
        )
        self.schedule_randomly()
        self.factory = RequestFactory()
        self.admin = self.admins[0]

    def _render(self):
        options = {'refresh': '30', 'scrollspeed': '1'}
        request = self.factory.get('/onsite/classlist', options)
        request.user = self.admin
        module = SimpleNamespace(
            program=self.program,
            baseDir=lambda: 'program/modules/onsiteclasslist/'
        )
        resp = OnSiteClassList.classList_base(
            module,
            request,
            'onsite',
            'one',
            'two',
            None,
            None,
            self.program,
            options=options,
            template_name='classlist.html',
        )
        resp.render()
        return resp.content.decode()

    def _call_full_status(self, params=None):
        request = self.factory.get('/onsite/full_status', params or {})
        request.user = self.admin
        fn = getattr(OnSiteClassList.full_status, 'method', OnSiteClassList.full_status)
        return json.loads(fn(SimpleNamespace(), request, None, None, None, None, None, self.program).content)

    def test_rows_carry_section_ids(self):
        """Each listed class row must be tagged with its section ID so it can be marked full."""
        content = self._render()
        for section in self.program.sections():
            self.assertIn('data-section-id="%d"' % section.id, content)

    def test_polls_full_status_on_refresh_interval(self):
        """The page must poll full_status, with the list's fullness check, every refresh interval."""
        content = self._render()
        self.assertIn('/onsite/one/two/full_status?ignore_changes=true', content)
        self.assertIn('setInterval(update_full_status, refresh_interval_ms)', content)

    def test_full_status_ignore_changes_uses_list_fullness_check(self):
        """ignore_changes=true must use isFullIgnoreChanges, which the list filters on."""
        with patch.object(ClassSection, 'isFullIgnoreChanges', return_value=True), \
                patch.object(ClassSection, 'isFull', return_value=False):
            default = self._call_full_status()
            ignoring = self._call_full_status({'ignore_changes': 'true'})
        self.assertTrue(default)
        self.assertFalse(any(is_full for _, is_full in default))
        self.assertTrue(all(is_full for _, is_full in ignoring))


class SchedulePdfTests(SimpleTestCase):
    """Regression tests for schedule_pdf early failure cases and success path."""

    def setUp(self):
        self.factory = RequestFactory()
        self.module = SimpleNamespace()

    def _call(self, params, prog=None):
        request = self.factory.get("/onsite/schedule_pdf", params)
        self.last_request = request
        fn = getattr(OnSiteClassList.schedule_pdf, "method", OnSiteClassList.schedule_pdf)
        return fn(self.module, request, None, None, None, None, None, prog)

    def _assert_user_not_found(self, resp):
        self.assertEqual(resp.status_code, 400)
        self.assertIn("Could not find user", resp.content.decode())

    def test_missing_user_param_returns_400(self):
        resp = self._call({})
        self._assert_user_not_found(resp)

    def test_non_numeric_user_param_returns_400(self):
        resp = self._call({"user": "abc"})
        self._assert_user_not_found(resp)

    def test_unknown_user_id_returns_400(self):
        with patch.object(ESPUser.objects, "get", side_effect=ESPUser.DoesNotExist):
            resp = self._call({"user": "9999"})
        self._assert_user_not_found(resp)

    def test_success_calls_program_printables_with_expected_args(self):
        user = SimpleNamespace(id=123)
        program = SimpleNamespace()
        response = HttpResponse("ok")
        with patch.object(ESPUser.objects, "get", return_value=user), patch(
            "esp.program.modules.handlers.onsiteclasslist.ProgramPrintables.get_student_schedules",
            return_value=response,
        ) as mocked_get:
            resp = self._call({"user": "123"}, prog=program)

        self.assertIs(resp, response)
        mocked_get.assert_called_once_with(self.last_request, [user], program, onsite=False)


class ScheduleConstraintMessageTests(ProgramFrameworkTest):
    """The grid reports unmet schedule constraints instead of enforcing or ignoring them."""

    def setUp(self):
        super().setUp(
            num_timeslots=2,
            num_teachers=2,
            classes_per_teacher=1,
            sections_per_class=1,
            num_rooms=2,
            num_students=1,
        )
        self.schedule_randomly()
        self.add_user_profiles()
        self.factory = RequestFactory()
        self.admin = self.admins[0]
        self.student = self.students[0]
        #   Pin the schedule rather than relying on schedule_randomly(), so that
        #   "a class during this block" is unambiguous.
        timeslots = list(self.program.getTimeSlots())
        self.timeslot, self.other_timeslot = timeslots[0], timeslots[1]
        self.section = self.program.sections()[0]
        self.section.meeting_times.set([self.timeslot])
        self.section.preregister_student(self.student)

        #   Unconditionally require a class during the section's timeslot, so
        #   dropping it leaves the requirement unmet.
        condition = BooleanExpression.objects.create(label='always')
        BooleanToken.objects.create(exp=condition, text='True', seq=0)
        self.requirement = BooleanExpression.objects.create(label='have a class during the first block')
        ScheduleTestOccupied.objects.create(exp=self.requirement, timeblock=self.timeslot, seq=0)
        self.constraint = ScheduleConstraint.objects.create(program=self.program, condition=condition,
                                                           requirement=self.requirement)

    def enforce_constraint(self):
        self.constraint.enforce = True
        self.constraint.save()

    def _call(self, view_name, params):
        request = self.factory.get('/onsite/' + view_name, params)
        request.user = self.admin
        view = getattr(OnSiteClassList, view_name)
        fn = getattr(view, 'method', view)
        return json.loads(fn(SimpleNamespace(), request, None, None, None, None, None, self.program).content)

    def test_get_schedule_json_reports_nothing_while_satisfied(self):
        data = self._call('get_schedule_json', {'user': self.student.id})
        self.assertEqual(data['messages'], [])

    def test_update_schedule_json_removes_section_and_warns(self):
        data = self._call('update_schedule_json', {'user': self.student.id, 'sections': '[]'})

        self.assertEqual(data['sections'], [], 'Section should have been removed')
        self.assertTrue(any(self.requirement.label in message for message in data['messages']),
                        'Expected a warning about the unmet requirement in %r' % data['messages'])

    def test_get_schedule_json_warns_once_schedule_is_empty(self):
        self.section.unpreregister_student(self.student)
        data = self._call('get_schedule_json', {'user': self.student.id})
        self.assertTrue(any(self.requirement.label in message for message in data['messages']),
                        'Expected a warning about the unmet requirement in %r' % data['messages'])

    def test_enforced_constraint_makes_no_changes_without_override(self):
        self.enforce_constraint()
        data = self._call('update_schedule_json', {'user': self.student.id, 'sections': '[]'})

        self.assertEqual(data['sections'], [self.section.id],
                         'Enforced constraint should have prevented the removal')
        self.assertTrue(any('Made no changes' in message for message in data['messages']),
                        'Expected a refusal message in %r' % data['messages'])
        self.assertTrue(any(self.requirement.label in message for message in data['messages']))

    def test_override_applies_the_change_anyway(self):
        self.enforce_constraint()
        data = self._call('update_schedule_json',
                          {'user': self.student.id, 'sections': '[]', 'override': 'true'})

        self.assertEqual(data['sections'], [], 'Override should have applied the removal')
        self.assertFalse(any('Made no changes' in message for message in data['messages']),
                         'Override should not report a refusal: %r' % data['messages'])
        #   The admin is still told what the resulting schedule fails.
        self.assertTrue(any(self.requirement.label in message for message in data['messages']))

    def test_enforced_constraint_does_not_trap_a_schedule_already_in_violation(self):
        self.enforce_constraint()
        self.section.unpreregister_student(self.student)

        #   Enroll in a class in the *other* block, so the requirement stays unmet
        #   and dropping this class cannot be what breaks it.
        other = self.program.sections().exclude(id=self.section.id).first()
        if other is None:
            self.skipTest('Program has only one section')
        other.meeting_times.set([self.other_timeslot])
        other.preregister_student(self.student)

        data = self._call('update_schedule_json', {'user': self.student.id, 'sections': '[]'})
        self.assertEqual(data['sections'], [],
                         'An already-violating schedule should still be changeable')

    def test_override_constraints_flag_applies_a_removal(self):
        """Removals send override_constraints, not the confirm-gated size override."""
        self.enforce_constraint()
        data = self._call('update_schedule_json',
                          {'user': self.student.id, 'sections': '[]',
                           'override_constraints': 'true'})

        self.assertEqual(data['sections'], [], 'Override should have applied the removal')
        self.assertFalse(any('Made no changes' in message for message in data['messages']),
                         'Override should not report a refusal: %r' % data['messages'])

    def reserved_option(self):
        """An accepted section that would satisfy a category requirement."""
        from esp.program.class_status import ClassStatus
        category = ClassCategories.objects.create(category='Reserved', symbol='R')
        subject = ClassSubject.objects.create(
            title='Reserved', category=category, parent_program=self.program,
            grade_min=7, grade_max=12, class_size_max=100, duration='1.0',
            status=ClassStatus.ACCEPTED)
        section = ClassSection.objects.create(
            parent_class=subject, duration='1.0', max_class_capacity=100,
            status=ClassStatus.ACCEPTED)
        section.meeting_times.add(self.other_timeslot)
        return category, section

    def require_category_in_other_block(self, category):
        ScheduleConstraint.objects.filter(program=self.program).delete()
        condition = BooleanExpression.objects.create(label='always')
        BooleanToken.objects.create(exp=condition, text='True', seq=0)
        requirement = BooleanExpression.objects.create(label='keep the second block free for Reserved')
        ScheduleTestCategory.objects.create(exp=requirement, timeblock=self.other_timeslot,
                                            category=category, seq=0)
        return ScheduleConstraint.objects.create(program=self.program, condition=condition,
                                                 requirement=requirement, enforce=True)

    def test_grid_refuses_an_add_that_uses_up_the_last_option(self):
        """The grid judges class adds the way the student interface does."""
        category, _option = self.reserved_option()
        constraint = self.require_category_in_other_block(category)

        intruder = self.program.sections().exclude(id=self.section.id).first()
        if intruder is None:
            self.skipTest('Program has only one non-lunch section')
        intruder.meeting_times.set([self.other_timeslot])

        data = self._call('update_schedule_json',
                          {'user': self.student.id,
                           'sections': '[%d, %d]' % (self.section.id, intruder.id)})

        self.assertNotIn(intruder.id, data['sections'],
                         'Grid should refuse an add that uses up the last way to comply')
        self.assertTrue(any(constraint.requirement.label in message for message in data['messages']),
                        'Expected a refusal naming the requirement in %r' % data['messages'])

    def test_grid_allows_an_add_that_leaves_a_way_to_comply(self):
        category, _option = self.reserved_option()
        self.require_category_in_other_block(category)

        #   Scheduled opposite the reserved block, so the option survives.
        intruder = self.program.sections().exclude(id=self.section.id).first()
        if intruder is None:
            self.skipTest('Program has only one non-lunch section')
        intruder.meeting_times.set([self.timeslot])

        data = self._call('update_schedule_json',
                          {'user': self.student.id,
                           'sections': '[%d, %d]' % (self.section.id, intruder.id)})

        self.assertIn(intruder.id, data['sections'],
                      'Grid should allow an add that leaves the requirement satisfiable')
