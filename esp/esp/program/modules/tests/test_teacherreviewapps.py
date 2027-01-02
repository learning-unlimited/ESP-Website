"""
Behavioral tests for per-class application reviews.

A teacher who teaches two classes that the same student applied to must be
able to review that student once per class, rather than sharing a single
review between both classes.
"""

from datetime import datetime, timedelta

from esp.program.models import (RegistrationType, StudentAppQuestion,
                                StudentAppResponse, StudentAppReview,
                                StudentApplication, StudentRegistration)
from esp.program.modules.tests.support import ModuleHandlerTestMixin
from esp.program.tests import ProgramFrameworkTest
from esp.users.models import ESPUser, Permission


class TeacherReviewAppsTest(ModuleHandlerTestMixin, ProgramFrameworkTest):

    def setUp(self):
        super().setUp()
        self.student = self.students[0]
        self.teacher = self.teachers[0]

        #   ProgramFrameworkTest gives every teacher classes_per_teacher
        #   classes, so this teacher has two classes to review the same
        #   student for.
        self.cls_a, self.cls_b = list(
            self.teacher.classsubject_set.filter(parent_program=self.program).order_by('id')[:2]
        )

        enrolled, _ = RegistrationType.objects.get_or_create(
            name='Enrolled', defaults={'category': 'student'}
        )
        self.app = StudentApplication.objects.create(program=self.program, user=self.student)
        self.questions = {}
        for cls in (self.cls_a, self.cls_b):
            StudentRegistration.objects.get_or_create(
                user=self.student,
                section=cls.get_sections()[0],
                relationship=enrolled,
            )
            question = StudentAppQuestion.objects.create(
                subject=cls, question='Why %s?' % cls.title
            )
            self.app.questions.add(question)
            self.questions[cls.id] = question

        Permission.objects.create(
            user=self.teacher,
            permission_type='Teacher/AppReview',
            program=self.program,
            start_date=datetime.now() - timedelta(days=1),
        )

    def _review_url(self, cls):
        return self.get_module_url('teach', 'review_student') + \
               f'/{cls.id}?student={self.student.id}'

    def _add_response(self, cls, text='An answer.'):
        response = StudentAppResponse.objects.create(
            question=self.questions[cls.id], response=text, complete=True
        )
        self.app.responses.add(response)
        return response

    def test_review_student_creates_one_review_per_class(self):
        """Reviewing the same student for two classes creates two reviews."""
        self.login_as('teacher')
        for cls in (self.cls_a, self.cls_b):
            response = self.client.get(self._review_url(cls))
            self.assertEqual(response.status_code, 200)

        reviews = self.app.reviews.filter(reviewer=self.teacher)
        self.assertEqual(
            reviews.count(), 2,
            'A teacher of two applied-to classes should get one review per class'
        )
        self.assertEqual(
            set(reviews.values_list('class_subject_id', flat=True)),
            {self.cls_a.id, self.cls_b.id},
        )

    def test_review_student_reuses_the_review_for_that_class(self):
        """Revisiting the same class does not create a second review."""
        self.login_as('teacher')
        self.client.get(self._review_url(self.cls_a))
        self.client.get(self._review_url(self.cls_a))

        self.assertEqual(
            self.app.reviews.filter(reviewer=self.teacher, class_subject=self.cls_a).count(),
            1,
        )

    def test_roster_only_counts_the_review_for_that_class(self):
        """The roster marks a student reviewed only for the class reviewed."""
        review = StudentAppReview.objects.create(
            reviewer=self.teacher, class_subject=self.cls_a, score=10, comments=''
        )
        self.app.reviews.add(review)

        self.login_as('teacher')
        roster_url = self.get_module_url('teach', 'review_students')
        self.assertContains(self.client.get(f'{roster_url}/{self.cls_a.id}'), 'Score: 10')
        self.assertContains(self.client.get(f'{roster_url}/{self.cls_b.id}'), 'Not Reviewed')

    def _register(self, student, cls, name):
        relationship, _ = RegistrationType.objects.get_or_create(
            name=name, defaults={'category': 'student'}
        )
        StudentRegistration.objects.create(
            user=student, section=cls.get_sections()[0], relationship=relationship
        )

    def test_roster_lists_a_student_with_two_registrations_once(self):
        """A student who is both Enrolled and Applied appears once (#6425)."""
        self._register(self.student, self.cls_a, 'Applied')

        self.login_as('teacher')
        roster_url = self.get_module_url('teach', 'review_students')
        response = self.client.get(f'{roster_url}/{self.cls_a.id}')

        self.assertEqual(response.status_code, 200)
        self.assertEqual([s.id for s in response.context['students']], [self.student.id])

    def test_next_skips_the_second_registration_of_the_student_just_reviewed(self):
        """"next" opens the following student, not the one just reviewed (#6425)."""
        self._add_response(self.cls_a)
        self._register(self.student, self.cls_a, 'Applied')

        #   Registered after self.student, so listed after them.
        other = self.students[1]
        self._register(other, self.cls_a, 'Enrolled')
        other_app = StudentApplication.objects.create(program=self.program, user=other)
        other_app.questions.add(self.questions[self.cls_a.id])
        other_app.responses.add(StudentAppResponse.objects.create(
            question=self.questions[self.cls_a.id], response='Another answer.', complete=True
        ))

        self.login_as('teacher')
        roster_url = self.get_module_url('teach', 'review_students')
        response = self.client.get(f'{roster_url}/{self.cls_a.id}', {'prev': self.student.id})

        self.assertRedirects(
            response,
            self.get_module_url('teach', 'review_student') + f'/{self.cls_a.id}/?student={other.id}',
            fetch_redirect_response=False,
        )

    def test_get_rank_in_class_uses_the_review_for_that_class(self):
        """getRankInClass() reads the score for the class asked about."""
        for cls, score in ((self.cls_a, 10), (self.cls_b, 1)):
            self._add_response(cls)
            review = StudentAppReview.objects.create(
                reviewer=self.teacher, class_subject=cls, score=score, comments=''
            )
            self.app.reviews.add(review)

        self.assertEqual(ESPUser.getRankInClass(self.student, self.cls_a), 10)
        self.assertEqual(ESPUser.getRankInClass(self.student, self.cls_b), 1)

    def test_get_rank_in_class_ignores_unscored_reviews(self):
        """An unscored review (created just by opening the page) is not a score."""
        self._add_response(self.cls_a)
        review = StudentAppReview.objects.create(
            reviewer=self.teacher, class_subject=self.cls_a, comments=''
        )
        self.app.reviews.add(review)

        self.assertEqual(ESPUser.getRankInClass(self.student, self.cls_a, default=7), 7)

    def assert_esp_error(self, response, message):
        self.assertEqual(response.status_code, 500)
        self.assertTemplateUsed(response, 'error.html')
        self.assertIn(message, str(response.context['error']))

    def test_review_student_without_a_valid_student_shows_an_error(self):
        """A missing, non-numeric or unknown student id is an error page, not a crash (#6426)."""
        self.login_as('teacher')
        url = self.get_module_url('teach', 'review_student') + f'/{self.cls_a.id}'
        for params in ({}, {'student': ''}, {'student': 'abc'}, {'student': '999999'}):
            with self.subTest(params=params):
                self.assert_esp_error(self.client.get(url, params), 'Cannot find student')

    def test_roster_ignores_a_non_numeric_prev(self):
        """?prev=abc shows the roster instead of crashing (#6426)."""
        self.login_as('teacher')
        url = self.get_module_url('teach', 'review_students') + f'/{self.cls_a.id}'
        response = self.client.get(url, {'prev': 'abc'})

        self.assertEqual(response.status_code, 200)
        self.assertEqual([s.id for s in response.context['students']], [self.student.id])

    def test_roster_with_prev_and_no_students_shows_the_empty_roster(self):
        """?prev= on a class with no students shows the empty roster (#6426)."""
        StudentRegistration.objects.filter(section__parent_class=self.cls_b).delete()

        self.login_as('teacher')
        url = self.get_module_url('teach', 'review_students') + f'/{self.cls_b.id}'
        response = self.client.get(url, {'prev': self.student.id})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(response.context['students']), [])
