__author__    = "Individual contributors (see AUTHORS file)"
__date__      = "$DATE$"
__rev__       = "$REV$"
__license__   = "AGPL v.3"
__copyright__ = """
This file is part of the ESP Web Site
Copyright (c) 2011 by the individual contributors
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

from django.apps import apps as django_apps

from esp.program.models import RegistrationType, StudentRegistration
from esp.program.modules.base import ProgramModuleObj
from esp.program.tests import ProgramFrameworkTest
from esp.survey.models import Survey, SurveyCompletion, Question, QuestionType, SurveyResponse, Answer
from esp.users.models import Record, RecordType

import datetime
import importlib
import random
import re

class SurveyTest(ProgramFrameworkTest):
    def setUp(self, *args, **kwargs):
        # Set up the program -- we want to be sure of these parameters
        kwargs.update( {
            'num_timeslots': 3, 'timeslot_length': 50, 'timeslot_gap': 10,
            'num_teachers': 6, 'classes_per_teacher': 1, 'sections_per_class': 2,
            'num_rooms': 6,
            } )
        super().setUp(*args, **kwargs)

        self.add_student_profiles()
        self.schedule_randomly()

        #   Make all modules non-required for now, so we don't have to be shown required pages
        for pmo in self.program.getModules():
            pmo.__class__ = ProgramModuleObj
            pmo.required = False
            pmo.save()

    def test_survey(self):
        #   Pick a student and sign them up for a class
        student = random.choice(self.students)
        sec = random.choice(self.program.sections())
        sec.preregister_student(student)
        self.assertTrue( self.client.login( username=student.username, password='password' ), "Couldn't log in as student %s" % student.username )

        #   Access the survey page - there should be no surveys and we should get an error
        response = self.client.get('/learn/%s/survey' % self.program.url)
        self.assertContains(response, 'no such survey', status_code=500)

        #   Create a survey
        (survey, created) = Survey.objects.get_or_create(name='Test Survey', program=self.program, category='learn')
        (text_qtype, created) = QuestionType.objects.get_or_create(name='yes-no response')
        (number_qtype, created) = QuestionType.objects.get_or_create(name='numeric rating', is_numeric=True, is_countable=True,
                                                                     _param_names = "Number of ratings|Lower text|Middle text|Upper text")
        (question_base, created) = Question.objects.get_or_create(survey=survey, name='Question1', question_type=text_qtype, per_class=False, seq=0)
        (question_perclass, created) = Question.objects.get_or_create(survey=survey, name='Question2', question_type=text_qtype, per_class=True, seq=1)
        (question_number, created) = Question.objects.get_or_create(survey=survey, name='Question3', question_type=number_qtype, per_class=True, seq=2,
                                                                    _param_values="5|Terrible|Okay|Awesome")

        #   Make sure the user is marked as not having completed it
        self.assertFalse(Record.user_completed(student, 'student_survey', self.program))

        #   Now we should be able to access the survey
        #   Check the general survey
        response = self.client.get('/learn/%s/survey?general' % self.program.url)
        self.assertEqual(response.status_code, 200)
        self.assertIn('Question1', str(response.content, encoding='UTF-8'))
        #   Check the section-specific survey
        response = self.client.get(f'/learn/{self.program.url}/survey?sec={sec.id}')
        self.assertEqual(response.status_code, 200)
        self.assertIn('Question2', str(response.content, encoding='UTF-8'))
        self.assertIn('Question3', str(response.content, encoding='UTF-8'))

        #   Fill out the survey with some arbitrary answers
        sec_timeslot = sec.get_meeting_times()[0]
        form_settings = {
            'attendance_%d' % sec_timeslot.id: '%s' % sec.id,
            'question_%d' % question_base.id: 'Yes',
            f'question_{question_perclass.id}_{sec_timeslot.id}': 'No',
            f'question_{question_number.id}_{sec_timeslot.id}': '3',
        }

        #   Submit the survey
        response = self.client.post('/learn/%s/survey?general' % self.program.url, form_settings, follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn('have been saved', str(response.content, encoding='UTF-8'))

        #   Check that we have a SurveyRecord with the right answers associated with it
        self.assertEqual(SurveyResponse.objects.filter(survey=survey).count(), 1)
        record = SurveyResponse.objects.filter(survey=survey)[0]
        self.assertEqual(Answer.objects.filter(question=question_base).count(), 1)
        answer_base = Answer.objects.filter(question=question_base)[0]
        self.assertEqual(answer_base.answer, 'Yes')
        self.assertEqual(answer_base.target, self.program)
        self.assertEqual(Answer.objects.filter(question=question_perclass).count(), 1)
        answer_perclass = Answer.objects.filter(question=question_perclass)[0]
        self.assertEqual(answer_perclass.answer, 'No')
        self.assertEqual(answer_perclass.target, sec)
        answer_number = Answer.objects.filter(question=question_number)[0]
        self.assertEqual(answer_number.answer, '3')
        self.assertEqual(answer_number.target, sec)

        #   Check that the student is marked as having filled out the survey
        self.assertTrue(Record.user_completed(student, 'student_survey', self.program))

        #   Check that we get an error if we try to visit the survey again
        response = self.client.get('/learn/%s/survey?general' % self.program.url)
        self.assertIn('already completed the', str(response.content, encoding='UTF-8'))

        # student logs out, teacher logs in
        self.client.logout()
        teacher = sec.parent_class.get_teachers()[0]
        self.client.login(username=teacher.username, password='password')

        # teacher should see per-class questions only
        response = self.client.get('/teach/%s/survey/review' % self.program.url)
        self.assertContains(response, 'Question2')
        self.assertContains(response, 'Question3')
        self.assertNotContains(response, 'Question1')

    def test_completion_is_per_survey(self):
        """Filling out one survey must not mark another survey of the same kind as completed (#6336)."""
        student = random.choice(self.students)
        sec = random.choice(self.program.sections())
        sec.preregister_student(student)
        self.assertTrue(self.client.login(username=student.username, password='password'))

        qtype = QuestionType.objects.get_or_create(name='yes-no response')[0]
        surveys = []
        for name in ('First Survey', 'Second Survey'):
            survey = Survey.objects.create(name=name, program=self.program, category='learn')
            general_q = Question.objects.create(survey=survey, name=f'{name} general', question_type=qtype, per_class=False, seq=0)
            perclass_q = Question.objects.create(survey=survey, name=f'{name} per class', question_type=qtype, per_class=True, seq=1)
            surveys.append((survey, general_q, perclass_q))
        (first, first_general, first_perclass), (second, second_general, second_perclass) = surveys
        url = '/learn/%s/survey' % self.program.url

        #   Fill out the general questions of the first survey
        response = self.client.post(f'{url}?general&survey_id={first.id}', {f'question_{first_general.id}': 'Yes'})
        self.assertTrue(response.context['submitted'])
        self.assertTrue(SurveyCompletion.user_completed(student, first))
        self.assertTrue(Record.user_completed(student, 'student_survey', self.program))

        #   The first survey is done, the second one is still open
        response = self.client.get(f'{url}?general&survey_id={first.id}')
        self.assertTrue(response.context['completed'])
        response = self.client.get(f'{url}?general&survey_id={second.id}')
        self.assertFalse(response.context['completed'])
        self.assertContains(response, 'Second Survey general')
        response = self.client.get(f'{url}?survey_id={second.id}')
        self.assertFalse(response.context['general_done'])

        #   Submitting the first survey again does not save another response
        response = self.client.post(f'{url}?general&survey_id={first.id}', {f'question_{first_general.id}': 'No'})
        self.assertTrue(response.context['completed'])
        self.assertFalse(response.context['submitted'])
        self.assertEqual(SurveyResponse.objects.filter(survey=first).count(), 1)

        #   Fill out the per-class questions of the first survey for the section
        response = self.client.post(f'{url}?sec={sec.id}&survey_id={first.id}', {f'question_{first_perclass.id}_{sec.id}': 'Yes'})
        self.assertTrue(response.context['submitted'])
        self.assertTrue(SurveyCompletion.user_completed(student, first, sec))

        #   The section is done in the first survey only
        response = self.client.get(f'{url}?sec={sec.id}&survey_id={second.id}')
        self.assertFalse(response.context['completed'])
        self.assertContains(response, 'Second Survey per class')
        response = self.client.get(f'{url}?sec={sec.id}&survey_id={first.id}')
        self.assertTrue(response.context['completed'])

        #   The second survey can still be filled out and is then completed too;
        #   the review caches are cleared again once each submission commits
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            response = self.client.post(f'{url}?general&survey_id={second.id}', {f'question_{second_general.id}': 'Yes'})
        self.assertTrue(response.context['submitted'])
        self.assertEqual(len(callbacks), 1)
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            response = self.client.post(f'{url}?sec={sec.id}&survey_id={second.id}', {f'question_{second_perclass.id}_{sec.id}': 'Yes'})
        self.assertTrue(response.context['submitted'])
        self.assertEqual(len(callbacks), 1)
        self.assertEqual(SurveyCompletion.objects.filter(user=student).count(), 4)
        self.assertEqual(Record.objects.filter(user=student, event__name='student_survey', program=self.program).count(), 1)

    def test_migration_copies_existing_completions(self):
        """Completions stored the old way are copied to every survey they counted for."""
        migration = importlib.import_module('esp.survey.migrations.0006_surveycompletion')
        student, other_student = self.students[:2]
        teacher = self.teachers[0]
        sec = self.program.sections()[0]
        learn_surveys = [Survey.objects.create(name=f'Student Survey {i}', program=self.program, category='learn') for i in range(2)]
        teach_survey = Survey.objects.create(name='Teacher Survey', program=self.program, category='teach')

        Record.objects.create(user=student, event=RecordType.objects.get(name='student_survey'), program=self.program)
        Record.objects.create(user=student, event=RecordType.objects.get(name='student_survey'), program=self.program)
        Record.objects.create(user=teacher, event=RecordType.objects.get(name='teacher_survey'), program=self.program)
        #   A record dated in the future doesn't count as completed yet
        Record.objects.create(user=other_student, event=RecordType.objects.get(name='student_survey'), program=self.program,
                              time=datetime.datetime.now() + datetime.timedelta(days=1))
        survey_completed = RegistrationType.objects.get_or_create(name='SurveyCompleted', category='student')[0]
        StudentRegistration.objects.create(user=other_student, section=sec, relationship=survey_completed)
        SurveyCompletion.objects.all().delete()

        migration.copy_existing_completions(django_apps, None)

        for survey in learn_surveys:
            self.assertTrue(SurveyCompletion.user_completed(student, survey))
            self.assertTrue(SurveyCompletion.user_completed(other_student, survey, sec))
            self.assertFalse(SurveyCompletion.user_completed(other_student, survey))
            self.assertFalse(SurveyCompletion.user_completed(teacher, survey))
        self.assertTrue(SurveyCompletion.user_completed(teacher, teach_survey))
        self.assertFalse(SurveyCompletion.user_completed(student, teach_survey))
        self.assertTrue(SurveyCompletion.user_completed(other_student, teach_survey, sec))
        self.assertEqual(SurveyCompletion.objects.count(), 6)

        #   Running it again adds nothing
        migration.copy_existing_completions(django_apps, None)
        self.assertEqual(SurveyCompletion.objects.count(), 6)

    def test_csv_template_download(self):
        # Create various question types to cover all cases
        QuestionType.objects.get_or_create(name='rating', is_numeric=True, is_countable=True)
        QuestionType.objects.get_or_create(name='yes-no response')
        QuestionType.objects.get_or_create(name='checkboxes')
        QuestionType.objects.get_or_create(name='multiple choice')
        QuestionType.objects.get_or_create(name='open response')

        # Login as admin
        admin = self.admins[0]
        self.assertTrue(self.client.login(username=admin.username, password='password'))

        # Download the template
        response = self.client.get(f'/manage/{self.program.url}/surveys/csv_template')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'text/csv')

        content = response.content.decode('utf-8')
        lines = content.strip().splitlines()
        self.assertGreater(len(lines), 1)

        # Check headers
        self.assertEqual(lines[0], 'question_text,question_type,per_class,seq,param_values')

        # Check content and make sure no "(example for" remains
        self.assertNotIn('(example for', content)
        self.assertNotIn('Sample question for', content)

        # Check checkboxes and multiple choice have option values
        for line in lines[1:]:
            parts = line.split(',')
            if len(parts) < 5:
                continue
            q_text, q_type, _, _, param_val = parts[0], parts[1], parts[2], parts[3], parts[4]
            if q_type in ('checkboxes', 'multiple choice'):
                self.assertEqual(param_val, 'Option 1|Option 2|Option 3')
                self.assertEqual(q_text, 'Select from the options')
