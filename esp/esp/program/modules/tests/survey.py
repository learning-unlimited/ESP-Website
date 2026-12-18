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

from esp.program.models import StudentRegistration
from esp.program.modules.base import ProgramModuleObj
from esp.program.tests import ProgramFrameworkTest
from esp.survey.models import Survey, Question, QuestionType, SurveyCompletion, SurveyResponse, Answer
from esp.users.models import Record, ESPUser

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

    def test_generic_survey(self):
        # Create a generic survey
        survey = Survey.objects.create(name='Generic Feedback Survey', program=self.program, category='generic')
        text_qtype, _ = QuestionType.objects.get_or_create(name='yes-no response')
        question_base = Question.objects.create(survey=survey, name='Did you have a good experience?', question_type=text_qtype, per_class=False, seq=0)

        # Unauthenticated user should be redirected to login
        response = self.client.get(f'/survey/{self.program.url}')
        self.assertEqual(response.status_code, 302)

        # Create a generic user (not enrolled as student or teacher)
        volunteer = ESPUser.objects.create_user(username='volunteer_user', password='password')
        self.assertTrue(self.client.login(username=volunteer.username, password='password'))

        # Not yet completed
        self.assertFalse(SurveyCompletion.objects.filter(user=volunteer, survey=survey).exists())

        # Generic route must not allow section-level completion acknowledgment
        sec = random.choice(self.program.sections())
        response = self.client.post(f'/survey/{self.program.url}?sec={sec.id}', {})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(
            StudentRegistration.objects.filter(
                section=sec, user=volunteer, relationship__name="SurveyCompleted"
            ).exists()
        )

        # Submitting a foreign survey's question or section-targeted answer must fail and roll back
        other_survey = Survey.objects.create(name='Student Survey', program=self.program, category='learn')
        other_question = Question.objects.create(survey=other_survey, name='Other Q', question_type=text_qtype, per_class=False, seq=0)
        response = self.client.post(
            f'/survey/{self.program.url}?general',
            {f'question_{question_base.id}': 'Yes', f'question_{other_question.id}': 'No'},
        )
        self.assertEqual(response.status_code, 500)
        self.assertFalse(SurveyCompletion.objects.filter(user=volunteer, survey=survey).exists())
        self.assertEqual(SurveyResponse.objects.filter(survey=survey).count(), 0)
        self.assertEqual(Answer.objects.filter(question=other_question).count(), 0)
        self.assertEqual(Answer.objects.filter(question=question_base).count(), 0)

        # Submitting a section-targeted key to a generic survey must fail and roll back
        response = self.client.post(
            f'/survey/{self.program.url}?general',
            {f'question_{question_base.id}_{sec.id}': 'Yes'},
        )
        self.assertEqual(response.status_code, 500)
        self.assertFalse(SurveyCompletion.objects.filter(user=volunteer, survey=survey).exists())
        self.assertEqual(SurveyResponse.objects.filter(survey=survey).count(), 0)

        # Submitting a deleted/non-existent question must roll back completion so the user can retry
        response = self.client.post(
            f'/survey/{self.program.url}?general',
            {f'question_{question_base.id}': 'Yes', 'question_999999': 'No'},
        )
        self.assertEqual(response.status_code, 500)
        self.assertFalse(SurveyCompletion.objects.filter(user=volunteer, survey=survey).exists())
        self.assertEqual(SurveyResponse.objects.filter(survey=survey).count(), 0)
        self.assertEqual(Answer.objects.filter(question=question_base).count(), 0)

        # Access survey view list
        response = self.client.get(f'/survey/{self.program.url}')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'General Program Survey')
        self.assertContains(response, 'Take Survey')

        # Access with trailing slash
        response = self.client.get(f'/survey/{self.program.url}/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'General Program Survey')

        # Access /survey/.../survey
        response = self.client.get(f'/survey/{self.program.url}/survey')
        self.assertEqual(response.status_code, 200)

        # Access general survey questions page
        response = self.client.get(f'/survey/{self.program.url}?general')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Did you have a good experience?')

        # Submit the survey
        form_data = {
            f'question_{question_base.id}': 'Yes',
        }
        response = self.client.post(f'/survey/{self.program.url}?general', form_data, follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'have been saved')

        # Check database records
        self.assertEqual(SurveyResponse.objects.filter(survey=survey).count(), 1)
        self.assertEqual(Answer.objects.filter(question=question_base).count(), 1)
        answer = Answer.objects.get(question=question_base)
        self.assertEqual(answer.answer, 'Yes')
        self.assertEqual(answer.target, self.program)

        # User is marked as completed for this survey
        self.assertTrue(SurveyCompletion.objects.filter(user=volunteer, survey=survey).exists())

        # Duplicate attempt shows already completed
        response = self.client.get(f'/survey/{self.program.url}?general')
        self.assertContains(response, 'already completed the')
        response = self.client.post(f'/survey/{self.program.url}?general', form_data, follow=True)
        self.assertContains(response, 'already completed the')
        self.assertEqual(SurveyResponse.objects.filter(survey=survey).count(), 1)

        # A second generic survey in the same program must remain independently completable
        survey_b = Survey.objects.create(name='Second Generic Survey', program=self.program, category='generic')
        question_b = Question.objects.create(survey=survey_b, name='Second question?', question_type=text_qtype, per_class=False, seq=0)
        response = self.client.get(f'/survey/{self.program.url}?survey_id={survey_b.id}')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Take Survey')
        response = self.client.post(
            f'/survey/{self.program.url}?survey_id={survey_b.id}&general',
            {f'question_{question_b.id}': 'No'},
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'have been saved')
        self.assertTrue(SurveyCompletion.objects.filter(user=volunteer, survey=survey_b).exists())
        self.assertEqual(SurveyResponse.objects.filter(survey=survey_b).count(), 1)

        # First survey still rejects duplicate submission
        response = self.client.get(f'/survey/{self.program.url}?survey_id={survey.id}&general')
        self.assertContains(response, 'already completed the')

        # Check program.survey url alias
        response = self.client.get(f'/survey/{self.program.url}/program.survey?survey_id={survey.id}')
        self.assertEqual(response.status_code, 200)

        # Admin view should show link for generic survey
        self.client.logout()
        admin = self.admins[0]
        self.client.login(username=admin.username, password='password')
        response = self.client.get(f'/manage/{self.program.url}/surveys')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, f'/survey/{self.program.getUrlBase()}?survey_id={survey.id}')

