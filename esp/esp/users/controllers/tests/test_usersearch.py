from unittest import mock

from django.test.client import RequestFactory

from esp.program.tests import ProgramFrameworkTest
from esp.users.models import ESPUser, StudentInfo, Record, RecordType
from esp.program.models import RegistrationProfile
from esp.users.controllers.usersearch import UserSearchController
from esp.middleware import ESPError_NoLog


class TestUserSearchController(ProgramFrameworkTest):

    def setUp(self):
        super(TestUserSearchController, self).setUp()
        self.add_user_profiles()
        self.controller = UserSearchController()

    def _get_combination_post_data(self, list_a, list_b):
        return {
            'username': '',
            'checkbox_and_teacher_profile': '',
            'first_name': '',
            'last_name': '',
            'school': '',
            'use_checklist': '0',
            'gradyear_max': '',
            'userid': '',
            'zipcode': '',
            'combo_base_list': f'{list_a}:{list_b}',
            'email': '',
            'states': '',
            'zipdistance': '',
            'grade_min': '',
            'gradyear_min': '',
            'checkbox_and_class_approved': '',
            'grade_max': '',
            'student_sendto_self': '1',
            'zipdistance_exclude': '',
        }

    def test_student_confirmed(self):
        post_data = self._get_combination_post_data('Student', 'confirmed')
        query_result = self.controller.filter_from_postdata(self.program, post_data).getList(ESPUser)
        self.assertEqual(query_result.model, ESPUser)
        self.assertGreaterEqual(query_result.count(), 0)

    def test_teacher_interview(self):
        post_data = self._get_combination_post_data('Teacher', 'Teacher Interview')
        query_result = self.controller.filter_from_postdata(self.program, post_data).getList(ESPUser)
        self.assertEqual(query_result.model, ESPUser)
        self.assertGreaterEqual(query_result.count(), 0)

    def test_teacher_classroom_tables_query_from_post(self):
        post_data = self._get_combination_post_data('Teacher', 'allTeacher')
        query = self.controller.query_from_postdata(self.program, post_data)
        self.assertIsNotNone(query)
        result = ESPUser.objects.filter(query)
        self.assertEqual(result.model, ESPUser)
        self.assertGreater(result.count(), 0)

    def test_missing_base_list_raises_esperror(self):
        # No base_list/recipient_type and no combo_base_list: the controller
        # should raise an ESPError the views can show, not an UnboundLocalError.
        post_data = self._get_combination_post_data('Student', 'confirmed')
        del post_data['combo_base_list']
        with self.assertRaises(ESPError_NoLog):
            self.controller.query_from_postdata(self.program, post_data)
        with self.assertRaises(ESPError_NoLog):
            self.controller.filter_from_postdata(self.program, post_data)

        # base_list on its own (without recipient_type) is also incomplete.
        post_data['base_list'] = 'all_Student'
        with self.assertRaises(ESPError_NoLog):
            self.controller.query_from_postdata(self.program, post_data)

    def test_empty_list_selection_raises_esperror(self):
        # Empty values are kept by ListGenModule.processPost and used to fail
        # with KeyError (base_list) or ValueError (combo_base_list).
        post_data = self._get_combination_post_data('Student', 'confirmed')
        post_data['combo_base_list'] = ''
        with self.assertRaises(ESPError_NoLog):
            self.controller.query_from_postdata(self.program, post_data)

        # Malformed combination list value without ':' should also fail gracefully
        post_data = self._get_combination_post_data('Student', 'confirmed')
        post_data['combo_base_list'] = 'foo'
        with self.assertRaises(ESPError_NoLog):
            self.controller.query_from_postdata(self.program, post_data)

        post_data = self._get_combination_post_data('Student', 'confirmed')
        del post_data['combo_base_list']
        post_data['base_list'] = ''
        post_data['recipient_type'] = 'Student'
        with self.assertRaises(ESPError_NoLog):
            self.controller.query_from_postdata(self.program, post_data)

    def test_empty_unused_list_field_is_ignored(self):
        # A valid basic-list selection should still work when the combination
        # list field is also posted with an empty value, and vice versa.
        post_data = self._get_combination_post_data('Student', 'confirmed')
        post_data['combo_base_list'] = ''
        post_data['base_list'] = 'all_Student'
        post_data['recipient_type'] = 'Student'
        self.assertIsNotNone(self.controller.query_from_postdata(self.program, post_data))

        post_data = self._get_combination_post_data('Teacher', 'allTeacher')
        post_data['base_list'] = ''
        self.assertIsNotNone(self.controller.query_from_postdata(self.program, post_data))

    def test_create_filter_shows_error_when_no_list_selected(self):
        # The basic search form always sends recipient_type, but base_list is
        # a radio button and is left out when nothing is picked.
        request = RequestFactory().post('/manage/test/selectList', {'recipient_type': 'Student'})
        request.user = self.admins[0]
        with mock.patch('esp.users.controllers.usersearch.render_to_response') as render:
            _, found = self.controller.create_filter(request, self.program)
        self.assertFalse(found)
        context = render.call_args[0][2]
        self.assertEqual(context['error'], 'Please select a list to search.')

    def _usernames_for(self, criteria):
        query = self.controller.query_from_criteria('any', criteria)
        return sorted(ESPUser.objects.filter(query).distinct()
                      .values_list('username', flat=True))

    def test_username_matches_whole_username_only(self):
        """A plain username should match that account and not longer usernames."""
        ESPUser.objects.create_user(username='john', password='x')
        ESPUser.objects.create_user(username='johnny', password='x')
        ESPUser.objects.create_user(username='ajohn', password='x')

        self.assertEqual(self._usernames_for({'username': 'john'}), ['john'])

    def test_username_treats_regex_characters_literally(self):
        """'.' and '+' are legal in usernames, so they must not act as operators."""
        ESPUser.objects.create_user(username='alice.bob', password='x')
        ESPUser.objects.create_user(username='aliceXbob', password='x')

        self.assertEqual(self._usernames_for({'username': 'alice.bob'}), ['alice.bob'])

    def test_username_is_case_insensitive_and_stripped(self):
        ESPUser.objects.create_user(username='john', password='x')

        self.assertEqual(self._usernames_for({'username': '  JoHn  '}), ['john'])

    def test_blank_regex_flag_is_not_regex_mode(self):
        """A blank username__regex value must not re-enable substring matching."""
        ESPUser.objects.create_user(username='john', password='x')
        ESPUser.objects.create_user(username='johnny', password='x')

        self.assertEqual(
            self._usernames_for({'username': 'john', 'username__regex': ''}), ['john'])

    def test_username_regex_mode_matches_patterns(self):
        """Checking "Regex?" restores pattern searches such as prefixes."""
        for username in ['esp_alice', 'esp_bob', 'carol']:
            ESPUser.objects.create_user(username=username, password='x')

        self.assertEqual(
            self._usernames_for({'username': '^esp_', 'username__regex': 'true'}),
            ['esp_alice', 'esp_bob'])
        self.assertEqual(
            self._usernames_for({'username': 'esp_bob|carol', 'username__regex': 'true'}),
            ['carol', 'esp_bob'])

    def test_username_not_excludes_whole_username_only(self):
        ESPUser.objects.create_user(username='john', password='x')
        ESPUser.objects.create_user(username='johnny', password='x')

        usernames = self._usernames_for({'username': 'john', 'username__not': 'true'})
        self.assertNotIn('john', usernames)
        self.assertIn('johnny', usernames)

    def test_invalid_regex_raises_only_in_regex_mode(self):
        with self.assertRaises(ESPError_NoLog):
            self.controller.query_from_criteria(
                'any', {'username': 'john(', 'username__regex': 'true'})

        #   Without regex mode it is just a username that happens to match nobody
        self.assertEqual(self._usernames_for({'username': 'john('}), [])

    def test_overlap_bug(self):
        """
        Verify that combining mutually exclusive checklist filters (e.g., 'attended' AND
        'confirmed') using the combo_base_list intersection strategy does not result in a
        single row failing the AND condition, and instead properly intersects the subsets.
        Issue #956
        """
        # Base list: Student Profile
        post_data = self._get_combination_post_data('Student', 'student_profile')
        # Add AND filters for both 'attended' and 'confirmed'
        post_data['checkbox_and_attended'] = '1'
        post_data['checkbox_and_confirmed'] = '1'

        # Create test user
        test_user = self.students[0]  # Use existing test student from ProgramFrameworkTest

        # Setup RecordTypes
        rt_attended, _ = RecordType.objects.get_or_create(name='attended', defaults={'description': 'Attended'})
        rt_confirmed, _ = RecordType.objects.get_or_create(name='reg_confirmed', defaults={'description': 'Registration Confirmed'})

        # Create records for the same user
        Record.objects.create(user=test_user, event=rt_attended, program=self.program)
        Record.objects.create(user=test_user, event=rt_confirmed, program=self.program)

        # Create another user with only ONE record to ensure exclusion
        other_user = ESPUser.objects.create_user(username='otheruser', email='other@example.com', password='password')
        other_user.makeRole("Student")
        student_info = StudentInfo.objects.create(user=other_user, graduation_year=ESPUser.program_schoolyear(self.program)+2)
        RegistrationProfile.objects.create(user=other_user, program=self.program, student_info=student_info, most_recent_profile=True)
        Record.objects.create(user=other_user, event=rt_attended, program=self.program)

        query = self.controller.query_from_postdata(self.program, post_data)
        results = ESPUser.objects.filter(query).distinct()

        # The test_user should be found because they have BOTH records
        self.assertIn(test_user, results)
        # The other_user should NOT be found because they only have ONE of the records (AND logic)
        self.assertNotIn(other_user, results)
        self.assertEqual(results.count(), 1)

    def test_all_base_list_or_overlap(self):
        """
        Verify that using 'all_X' as the combo_base_list correctly seeds q_program
        with ESPUser.getAllOfType() instead of an empty Q(), so that OR conditions
        correctly produce a union rather than an intersection.

        Before the fix: using 'all_X' seeded q_program with Q(), so OR-ing in another
        list (e.g. 'class_submitted') collapsed to just that list, incorrectly excluding
        teachers who did not match the OR-ed list.

        After the fix: ESPUser.getAllOfType('Teacher') OR 'class_submitted' correctly
        returns all teachers.

        Issue #1655
        """
        # teacher_only: in the Teacher group, but has NO approved class
        teacher_only = ESPUser.objects.create_user(
            username='teacher_only_1655', email='tonly@example.com', password='password')
        teacher_only.makeRole('Teacher')

        # teacher_submitted: in the Teacher group AND has a proposed class
        teacher_submitted = ESPUser.objects.create_user(
            username='teacher_submitted_1655', email='tsub@example.com', password='password')
        teacher_submitted.makeRole('Teacher')

        # Create a class for teacher_submitted so they appear in class_submitted
        from esp.program.models import ClassSubject
        from esp.program.class_status import ClassStatus
        cls = ClassSubject.objects.create(
            parent_program=self.program,
            status=ClassStatus.UNREVIEWED,   # unreviewed/proposed status
            category=self.program.class_categories.first(),
            grade_min=7, grade_max=12,
            class_size_max=20,
            duration=1.0,
            title='Test Class',
        )
        cls.teachers.add(teacher_submitted)

        # Confirm class_submitted list includes teacher_submitted but NOT teacher_only
        teacher_lists = self.program.teachers(QObjects=True)
        submitted_qs = ESPUser.objects.filter(teacher_lists['class_submitted']).distinct()
        self.assertIn(teacher_submitted, submitted_qs)
        self.assertNotIn(teacher_only, submitted_qs)

        # Submit: base list = allTeacher, OR = class_submitted
        post_data = self._get_combination_post_data('Teacher', 'allTeacher')
        post_data['checkbox_or_class_submitted'] = '1'

        query = self.controller.query_from_postdata(self.program, post_data)
        results = ESPUser.objects.filter(query).distinct()

        # Both teachers must be in results because the base list is ALL teachers.
        # Before the fix, only teacher_submitted would be returned (erroneous AND behavior).
        self.assertIn(teacher_only, results,
            "teacher_only should be included via the all_Teacher base list")
        self.assertIn(teacher_submitted, results,
            "teacher_submitted should be included via both the base list and the OR condition")

    def test_combo_all_teacher_or_all_volunteer_deduplicated(self):
        """all_Teacher OR all_Volunteer includes both roles and deduplicates dual-role users."""
        teacher_only = ESPUser.objects.create_user(
            username='t_only_1796', email='t1796@example.com', password='password')
        teacher_only.makeRole('Teacher')
        volunteer_only = ESPUser.objects.create_user(
            username='v_only_1796', email='v1796@example.com', password='password')
        volunteer_only.makeRole('Volunteer')
        both = ESPUser.objects.create_user(
            username='tv_both_1796', email='tv1796@example.com', password='password')
        both.makeRole('Teacher')
        both.makeRole('Volunteer')

        post_data = self._get_combination_post_data('Teacher', 'all_Teacher')
        post_data['checkbox_or_all_Volunteer'] = '1'

        query = self.controller.query_from_postdata(self.program, post_data)
        results = list(ESPUser.objects.filter(query))
        self.assertIn(teacher_only, results)
        self.assertIn(volunteer_only, results)
        self.assertEqual(results.count(both), 1)
        self.assertEqual(len(results), len({u.pk for u in results}))

    def test_combo_all_student_or_all_guardian(self):
        """all_Student OR all_Guardian returns both students and guardians."""
        student = ESPUser.objects.create_user(
            username='s_1796', email='s1796@example.com', password='password')
        student.makeRole('Student')
        guardian = ESPUser.objects.create_user(
            username='g_1796', email='g1796@example.com', password='password')
        guardian.makeRole('Guardian')

        post_data = self._get_combination_post_data('Student', 'all_Student')
        post_data['checkbox_or_all_Guardian'] = '1'

        query = self.controller.query_from_postdata(self.program, post_data)
        results = list(ESPUser.objects.filter(query))
        self.assertIn(student, results)
        self.assertIn(guardian, results)

    def test_combo_all_list_and_and_not(self):
        """AND and NOT work with all_<Type> lists in Step 2."""
        both = ESPUser.objects.create_user(
            username='tv_and_1796', email='tvand1796@example.com', password='password')
        both.makeRole('Teacher')
        both.makeRole('Volunteer')
        teacher_only = ESPUser.objects.create_user(
            username='t_not_1796', email='tnot1796@example.com', password='password')
        teacher_only.makeRole('Teacher')

        # AND: Teacher AND Volunteer
        and_data = self._get_combination_post_data('Teacher', 'all_Teacher')
        and_data['checkbox_and_all_Volunteer'] = '1'
        and_results = list(ESPUser.objects.filter(
            self.controller.query_from_postdata(self.program, and_data)))
        self.assertIn(both, and_results)
        self.assertNotIn(teacher_only, and_results)

        # AND + NOT: Teacher AND NOT Volunteer
        not_data = self._get_combination_post_data('Teacher', 'all_Teacher')
        not_data['checkbox_and_all_Volunteer'] = '1'
        not_data['checkbox_not_all_Volunteer'] = '1'
        not_results = list(ESPUser.objects.filter(
            self.controller.query_from_postdata(self.program, not_data)))
        self.assertIn(teacher_only, not_results)
        self.assertNotIn(both, not_results)

        # OR + NOT: Student OR NOT Volunteer includes students and excludes volunteer-only users
        volunteer_only = ESPUser.objects.create_user(
            username='v_only_not_1796', email='vonot1796@example.com', password='password')
        volunteer_only.makeRole('Volunteer')
        or_not_data = self._get_combination_post_data('Student', 'all_Student')
        or_not_data['checkbox_or_all_Volunteer'] = '1'
        or_not_data['checkbox_not_all_Volunteer'] = '1'
        or_not_results = list(ESPUser.objects.filter(
            self.controller.query_from_postdata(self.program, or_not_data)))
        self.assertIn(teacher_only, or_not_results)
        self.assertNotIn(volunteer_only, or_not_results)

    def test_combo_all_emaillist_in_step2(self):
        """all_emaillist resolves to Q(password='emailuser') when combined in Step 2."""
        emaillist_user = ESPUser.objects.create_user(
            username='ml_1796', email='ml1796@example.com', password='password')
        ESPUser.objects.filter(pk=emaillist_user.pk).update(password='emailuser')
        regular_teacher = ESPUser.objects.create_user(
            username='rt_1796', email='rt1796@example.com', password='password')
        regular_teacher.makeRole('Teacher')

        post_data = self._get_combination_post_data('Teacher', 'all_Teacher')
        post_data['checkbox_or_all_emaillist'] = '1'
        results = list(ESPUser.objects.filter(
            self.controller.query_from_postdata(self.program, post_data)))
        self.assertIn(regular_teacher, results)
        self.assertIn(emaillist_user, results)

    def test_combo_all_emaillist_base_and_all_teacher(self):
        """all_emaillist as Step 1 base list with AND all_Teacher excludes regular teachers."""
        regular_teacher = ESPUser.objects.create_user(
            username='rt_base_1796', email='rtbase1796@example.com', password='password')
        regular_teacher.makeRole('Teacher')

        post_data = self._get_combination_post_data('emaillist', 'all_emaillist')
        post_data['checkbox_and_all_Teacher'] = '1'

        results_empty = list(ESPUser.objects.filter(
            self.controller.query_from_postdata(self.program, post_data)))
        self.assertEqual(results_empty, [])

        ml_teacher = ESPUser.objects.create_user(
            username='mlt_base_1796', email='mltbase1796@example.com', password='password')
        ml_teacher.makeRole('Teacher')
        ESPUser.objects.filter(pk=ml_teacher.pk).update(password='emailuser')

        results = list(ESPUser.objects.filter(
            self.controller.query_from_postdata(self.program, post_data)))
        self.assertEqual(results, [ml_teacher])
        self.assertNotIn(regular_teacher, results)

    def test_combo_pickle_does_not_evaluate_embedded_queryset(self):
        """PersistentQueryFilter.create_from_Q pickles unevaluated queries and preserves deduplication."""
        import pickle
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        from esp.users.models import PersistentQueryFilter

        teacher = ESPUser.objects.create_user(
            username='pqf_t_1796', email='pqft1796@example.com', password='password')
        teacher.makeRole('Teacher')
        volunteer = ESPUser.objects.create_user(
            username='pqf_v_1796', email='pqfv1796@example.com', password='password')
        volunteer.makeRole('Volunteer')
        both = ESPUser.objects.create_user(
            username='pqf_tv_1796', email='pqftv1796@example.com', password='password')
        both.makeRole('Teacher')
        both.makeRole('Volunteer')

        post_data = self._get_combination_post_data('Teacher', 'all_Teacher')
        post_data['checkbox_or_all_Volunteer'] = '1'

        query = self.controller.query_from_postdata(self.program, post_data)
        with CaptureQueriesContext(connection) as pickle_queries:
            pickle.dumps(query)
        self.assertEqual(len(pickle_queries), 0)

        pqf = PersistentQueryFilter.create_from_Q(ESPUser, query)
        results = list(pqf.getList(ESPUser))
        self.assertIn(teacher, results)
        self.assertIn(volunteer, results)
        self.assertEqual(results.count(both), 1)
        self.assertEqual(len(results), len({u.pk for u in results}))

    def test_list_selector_renders_all_combo_rows_and_separators(self):
        """list_selector.html renders all_<Type> checkboxes in Step 2 with one separator per category."""
        from django.template.loader import render_to_string

        context = self.controller.prepare_context(self.program)
        html = render_to_string('users/usersearch/list_selector.html', context)

        self.assertIn('id="checkbox_or_all_Teacher"', html)
        self.assertIn('id="checkbox_or_all_Guardian"', html)
        self.assertIn('id="checkbox_and_all_emaillist"', html)
        for category in context['lists']:
            self.assertEqual(html.count(f'Category: {category}'), 1)
