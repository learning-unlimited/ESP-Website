"""
Unit tests for SurveyManagement (surveymanagement.py).

"""
from django.core.files.uploadedfile import SimpleUploadedFile

from esp.program.models import Program
from esp.program.modules.tests.support import ModuleHandlerTestMixin
from esp.program.tests import ProgramFrameworkTest
from esp.survey.models import Answer, Survey, SurveyResponse, Question, QuestionType
from esp.users.models import ESPUser, Permission


class SurveyManagementTest(ModuleHandlerTestMixin, ProgramFrameworkTest):

    def setUp(self, *args, **kwargs):
        kwargs.update({'num_students': 1, 'num_teachers': 1, 'num_admins': 1})
        super().setUp(*args, **kwargs)
        self.module = self.get_module_obj('SurveyManagement')
        self.qtype, _ = QuestionType.objects.get_or_create(
            name='yes-no response',
            defaults={'is_numeric': False, 'is_countable': False},
        )

    def _main_url(self):
        return self.get_module_url('manage', 'surveys')

    def _manage_url(self):
        return self._main_url() + '/manage'

    def test_main_page_renders_for_admin(self):
        self.login_as('admin')
        response = self.assert_view_ok(self._main_url())
        self.assertIn('surveys', response.context)
        self.assertIn('counts', response.context)

    def test_student_cannot_access(self):
        self.login_as('student')
        response = self.client.get(self._main_url())
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'errors/program/notanadmin.html')

    def test_manage_page_renders_with_dummy_context(self):
        self.login_as('admin')
        response = self.assert_view_ok(self._manage_url())
        self.assertIn('classes', response.context)
        self.assertIn('section', response.context)
        self.assertIn('survey_form', response.context)
        self.assertIn('question_form', response.context)

    def test_create_survey(self):
        self.login_as('admin')
        response = self.client.post(
            self._manage_url() + '?obj=survey',
            {'name': 'End of Program Survey', 'category': 'learn'},
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(
            Survey.objects.filter(
                name='End of Program Survey', program=self.program, category='learn'
            ).exists()
        )

    def test_edit_survey(self):
        survey = Survey.objects.create(
            name='Old Name', program=self.program, category='teach'
        )
        self.login_as('admin')
        response = self.client.post(
            self._manage_url() + '?obj=survey&id=%s' % survey.id,
            {'name': 'New Name', 'category': 'teach', 'survey_id': str(survey.id)},
        )
        self.assertEqual(response.status_code, 200)
        survey.refresh_from_db()
        self.assertEqual(survey.name, 'New Name')

    def test_create_question(self):
        survey = Survey.objects.create(
            name='Q Survey', program=self.program, category='learn'
        )
        self.login_as('admin')
        response = self.client.post(
            self._manage_url() + '?obj=question',
            {
                'survey': str(survey.id),
                'name': 'Did you enjoy the program?',
                'question_type': str(self.qtype.id),
                'per_class': False,
                'seq': '1',
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(
            Question.objects.filter(
                survey=survey, name='Did you enjoy the program?'
            ).exists()
        )

    def test_delete_survey_with_confirm(self):
        survey = Survey.objects.create(
            name='To Delete', program=self.program, category='learn'
        )
        Question.objects.create(
            survey=survey, name='Q1', question_type=self.qtype, seq=1
        )
        self.login_as('admin')
        response = self.client.post(
            self._manage_url() + '?obj=survey&op=delete&id=%s' % survey.id,
            {'delete_confirm': 'yes'},
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Survey.objects.filter(id=survey.id).exists())

    def test_delete_survey_confirmation_page(self):
        survey = Survey.objects.create(
            name='Confirm Delete', program=self.program, category='learn'
        )
        self.login_as('admin')
        response = self.client.get(
            self._manage_url() + '?obj=survey&op=delete&id=%s' % survey.id
        )
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response, 'program/modules/surveymanagement/survey_delete.html'
        )
        self.assertTrue(Survey.objects.filter(id=survey.id).exists())

    def test_csv_export(self):
        survey = Survey.objects.create(
            name='Export Me', program=self.program, category='learn'
        )
        Question.objects.create(
            survey=survey, name='Rate it', question_type=self.qtype, seq=1
        )
        self.login_as('admin')
        url = self._main_url() + '/csv_export?survey_id=%s' % survey.id
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertIn('text/csv', response['Content-Type'])
        content = response.content.decode('utf-8')
        self.assertIn('Rate it', content)
        self.assertIn('question_text', content)

    def test_csv_import_shows_form_errors(self):
        survey = Survey.objects.create(
            name='Import Here', program=self.program, category='learn'
        )
        csv_content = b'question_text,question_type\nLiked it?,yes-no response\n'
        self.login_as('admin')
        for content, survey_id, error in (
            (b'', survey.id, 'The submitted file is empty.'),
            (csv_content, 999999999, 'Select a valid choice.'),
        ):
            with self.subTest(error=error):
                response = self.client.post(self._main_url() + '/csv_import', {
                    'csv_file': SimpleUploadedFile('questions.csv', content, content_type='text/csv'),
                    'survey': survey_id,
                })
                self.assertTemplateUsed(response, 'program/modules/surveymanagement/manage.html')
                self.assertContains(response, error)
                # The section holding the form must be open for the error to be visible
                self.assertContains(response, 'id="question-section" class="accordion-collapse collapse show"')


class SurveyManagementProgramScopingTest(ModuleHandlerTestMixin, ProgramFrameworkTest):
    """An admin of one program cannot view, edit or delete another program's surveys and questions (#6388)."""

    def setUp(self, *args, **kwargs):
        kwargs.update({'num_students': 1, 'num_teachers': 1, 'num_admins': 1})
        super().setUp(*args, **kwargs)
        self.get_module_obj('SurveyManagement')
        self.qtype, _ = QuestionType.objects.get_or_create(
            name='yes-no response',
            defaults={'is_numeric': False, 'is_countable': False},
        )

        # Admin of self.program only, through a program-scoped permission
        self.progAdmin, _ = ESPUser.objects.get_or_create(username='surveyprogadmin')
        self.progAdmin.set_password('password')
        self.progAdmin.save()
        Permission.objects.create(user=self.progAdmin, permission_type='Administer', program=self.program)

        self.other_program = Program.objects.create(
            url='Other/2099_Spring', name='Other Program', grade_min=7, grade_max=12,
        )
        self.assertTrue(self.progAdmin.isAdmin(self.program))
        self.assertFalse(self.progAdmin.isAdmin(self.other_program))

        self.other_survey = Survey.objects.create(name='Other Survey', program=self.other_program, category='learn')
        self.other_question = Question.objects.create(
            survey=self.other_survey, name='Liked it?', question_type=self.qtype, per_class=False, seq=1,
        )
        self.other_response = SurveyResponse.objects.create(survey=self.other_survey)
        self.other_answer = Answer.objects.create(
            survey_response=self.other_response, question=self.other_question,
            value_type="<class 'str'>", value='Yes',
        )
        self.own_survey = Survey.objects.create(name='Own Survey', program=self.program, category='learn')

        self.url = self.get_module_url('manage', 'surveys') + '/manage'
        self.assertTrue(self.client.login(username='surveyprogadmin', password='password'))

    def assertOtherSurveyUnchanged(self):
        self.other_survey.refresh_from_db()
        self.other_question.refresh_from_db()
        self.assertEqual(self.other_survey.name, 'Other Survey')
        self.assertEqual(self.other_survey.program, self.other_program)
        self.assertEqual(self.other_question.name, 'Liked it?')
        self.assertEqual(self.other_question.survey, self.other_survey)
        self.assertTrue(SurveyResponse.objects.filter(id=self.other_response.id).exists())
        self.assertTrue(Answer.objects.filter(id=self.other_answer.id, question=self.other_question).exists())

    def test_edit_page_does_not_load_other_program_survey(self):
        response = self.client.get(self.url, {'obj': 'survey', 'op': 'edit', 'id': self.other_survey.id})
        self.assertContains(response, 'Survey not found for this program.', status_code=500)

    def test_cannot_delete_other_program_survey(self):
        response = self.client.get(self.url, {'obj': 'survey', 'op': 'delete', 'id': self.other_survey.id})
        self.assertTemplateNotUsed(response, 'program/modules/surveymanagement/survey_delete.html')
        self.client.post(
            self.url + '?obj=survey&op=delete&id=%s' % self.other_survey.id, {'delete_confirm': 'yes'},
        )
        self.assertOtherSurveyUnchanged()

    def test_cannot_edit_other_program_survey(self):
        self.client.post(self.url + '?obj=survey&id=%s' % self.other_survey.id, {
            'name': 'Renamed', 'category': 'learn', 'survey_id': str(self.other_survey.id),
        })
        self.assertOtherSurveyUnchanged()
        self.assertFalse(Survey.objects.filter(name='Renamed').exists())
        self.assertEqual(Survey.objects.filter(program=self.other_program).count(), 1)

    def test_edit_page_does_not_load_other_program_question(self):
        response = self.client.get(self.url, {'obj': 'question', 'op': 'edit', 'id': self.other_question.id})
        self.assertContains(response, 'Question not found for this program.', status_code=500)

    def test_cannot_delete_other_program_question(self):
        response = self.client.get(self.url, {'obj': 'question', 'op': 'delete', 'id': self.other_question.id})
        self.assertTemplateNotUsed(response, 'program/modules/surveymanagement/question_delete.html')
        self.client.post(
            self.url + '?obj=question&op=delete&id=%s' % self.other_question.id, {'delete_confirm': 'yes'},
        )
        self.assertOtherSurveyUnchanged()

    def test_cannot_move_other_program_question(self):
        self.client.post(self.url + '?obj=question&id=%s' % self.other_question.id, {
            'question_id': str(self.other_question.id), 'survey': str(self.own_survey.id),
            'name': 'Moved?', 'question_type': str(self.qtype.id), 'seq': '1',
        })
        self.assertOtherSurveyUnchanged()
        self.assertFalse(Question.objects.filter(name='Moved?').exists())

    def test_cannot_save_own_question_into_other_program_survey(self):
        own_question = Question.objects.create(
            survey=self.own_survey, name='Own question', question_type=self.qtype, per_class=False, seq=1,
        )
        data = {
            'survey': str(self.other_survey.id), 'name': 'Injected?',
            'question_type': str(self.qtype.id), 'seq': '1',
        }
        for extra in ({}, {'question_id': str(own_question.id)}):
            response = self.client.post(self.url + '?obj=question', {**data, **extra})
            self.assertIn('survey', response.context['question_form'].errors)
        own_question.refresh_from_db()
        self.assertEqual(own_question.survey, self.own_survey)
        self.assertEqual(list(self.other_survey.questions.all()), [self.other_question])

    def test_question_form_only_offers_own_surveys(self):
        response = self.client.get(self.url)
        self.assertEqual(
            [(str(value), label) for value, label in response.context['question_form'].fields['survey'].choices],
            [(str(self.own_survey.id), 'Own Survey (learn)')],
        )

    def test_unknown_id_is_not_saved_as_new(self):
        for bad_id in ('999999999', 'abc'):
            for obj in ('survey', 'question'):
                with self.subTest(obj=obj, id=bad_id):
                    response = self.client.post(self.url + '?obj=%s' % obj, {
                        '%s_id' % obj: bad_id, 'name': 'Stale', 'category': 'learn',
                        'survey': str(self.own_survey.id), 'question_type': str(self.qtype.id), 'seq': '1',
                    })
                    self.assertContains(response, 'not found for this program.', status_code=500)
        self.assertFalse(Survey.objects.filter(name='Stale').exists())
        self.assertFalse(Question.objects.filter(name='Stale').exists())

    def test_cannot_review_other_program_response(self):
        review_url = self.get_module_url('manage', 'surveys') + '/review_single?%s'
        response = self.client.get(review_url % self.other_response.id)
        self.assertContains(response, 'Survey response not found for this program.', status_code=500)

        own_response = SurveyResponse.objects.create(survey=self.own_survey)
        self.assertEqual(self.client.get(review_url % own_response.id).status_code, 200)

    def test_import_from_other_program_still_works(self):
        response = self.client.post(self.url + '?obj=survey&op=import', {
            'survey_id': str(self.other_survey.id),
            'import_confirm': 'yes',
            'to_import': [str(self.other_question.id)],
        })
        self.assertEqual(response.status_code, 200)
        imported = Survey.objects.get(name='Other Survey', program=self.program)
        self.assertEqual(list(imported.questions.values_list('name', flat=True)), ['Liked it?'])
        self.assertOtherSurveyUnchanged()

    def test_can_still_edit_and_delete_own_survey_and_question(self):
        own_question = Question.objects.create(
            survey=self.own_survey, name='Own question', question_type=self.qtype, per_class=False, seq=1,
        )
        self.client.post(self.url + '?obj=survey&id=%s' % self.own_survey.id, {
            'name': 'Own Survey renamed', 'category': 'learn', 'survey_id': str(self.own_survey.id),
        })
        self.own_survey.refresh_from_db()
        self.assertEqual(self.own_survey.name, 'Own Survey renamed')

        self.client.post(self.url + '?obj=question&id=%s' % own_question.id, {
            'question_id': str(own_question.id), 'survey': str(self.own_survey.id),
            'name': 'Own question renamed', 'question_type': str(self.qtype.id), 'seq': '1',
        })
        own_question.refresh_from_db()
        self.assertEqual(own_question.name, 'Own question renamed')

        self.client.post(
            self.url + '?obj=question&op=delete&id=%s' % own_question.id, {'delete_confirm': 'yes'},
        )
        self.assertFalse(Question.objects.filter(id=own_question.id).exists())
        self.client.post(
            self.url + '?obj=survey&op=delete&id=%s' % self.own_survey.id, {'delete_confirm': 'yes'},
        )
        self.assertFalse(Survey.objects.filter(id=self.own_survey.id).exists())
        self.assertOtherSurveyUnchanged()
