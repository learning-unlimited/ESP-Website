" Survey models for Educational Studies Program. "

__author__    = "$LastChangedBy$"
__date__      = "$LastChangedDate$"
__rev__       = "$LastChangedRevision$"
__headurl__   = "$HeadURL$"
__license__   = "AGPL v.3"
__copyright__ = """
This file is part of the ESP Web Site
Copyright (c) 2007 by the individual contributors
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
import json
from django.core.exceptions import ValidationError
from django.db import models
from django.template import loader, TemplateDoesNotExist
from django.contrib.contenttypes.models import ContentType
from django.contrib.contenttypes.fields import GenericForeignKey

from argcache import cache_function
from collections import OrderedDict

from esp.db.fields import AjaxForeignKey

# Models to depend on.
from esp.middleware import ESPError
from esp.program.models import Program
from esp.tagdict.models import Tag
from esp.survey.fields import ListField

class Survey(models.Model):
    """ A single survey. """
    name = models.CharField(max_length=255)
    program = models.ForeignKey(Program, related_name='surveys',
                                blank=True, null=True,
                                help_text="Blank if not associated to a program", on_delete=models.CASCADE)

    survey_choices = [("learn", "learn"), ("teach", "teach")]
    category = models.CharField(max_length = 10, choices = survey_choices)

    def __str__(self):
        return f'{self.name} ({self.category}) for {self.program}'

    def num_participants(self):
        #   If there is a program for this survey, select the appropriate number
        #   of participants based on the category.
        prog = self.program
        if prog:
            if self.category == 'teach':
                filters = [x.strip() for x in Tag.getProgramTag('survey_teacher_filter', prog).split(",") if x.strip()]
                return len(set().union(*[prog.teachers().get(filter, []) for filter in filters]))
            elif self.category == 'learn':
                filters = [x.strip() for x in Tag.getProgramTag('survey_student_filter', prog).split(",") if x.strip()]
                return len(set().union(*[prog.students().get(filter, []) for filter in filters]))
            else:
                return 0
        else:
            return 0

class SurveyResponse(models.Model):
    """ A single survey taken by a person. """
    time_filled = models.DateTimeField(default=datetime.datetime.now)
    survey = models.ForeignKey(Survey, db_index=True, on_delete=models.CASCADE)

    def set_answers(self, get_or_post, save=False):
        """ For a given get or post, get a set of answers. """
        from esp.program.models import ClassSection

        # First, set up attendance dictionary based on the attendance questions
        # If there were no attendance questions, this wasn't a student survey
        attendances = {}
        keys = [x for x in list(get_or_post.keys()) if x.startswith('attendance_')]
        for key in keys:
            try:
                attendances[ int( key[11:] ) ] = int(get_or_post.getlist(key)[0])
            except (TypeError, ValueError):
                pass

        answers = []
        keys = [x for x in list(get_or_post.keys()) if x.startswith('question_')]
        for key in keys:
            value = get_or_post.getlist(key)
            if len(value) == 1: value = value[0]
            str_list = key.split('_')
            if len(str_list) < 2 or len(str_list) > 3:
                raise ESPError(f'Inappropriate question key: {key}')

            new_answer = Answer()
            new_answer.survey_response = self

            if len(str_list) > 2:
                try:
                    qid = int(str_list[1])
                    cid = int(str_list[2])
                    if cid in attendances:
                        cid = attendances[cid]
                    if not cid:
                        continue
                    question = Question.objects.get(id=qid)
                    sec = ClassSection.objects.get(id=cid)
                except ClassSection.DoesNotExist:
                    raise ESPError(f'Error finding class from {key}')
                except Question.DoesNotExist:
                    raise ESPError(f'Error finding question from {key}')
                except ValueError:
                    raise ESPError(f'Error getting IDs from {key}')

                new_answer.target = sec

            elif len(str_list) == 2:
                try:
                    qid = int(str_list[1])
                    question = Question.objects.get(id=qid)
                except Question.DoesNotExist:
                    raise ESPError(f'Error finding question from {key}')
                except ValueError:
                    raise ESPError(f'Error getting IDs from {key}')
                new_answer.target = self.survey.program

            new_answer.answer = value
            new_answer.question = question
            answers.append(new_answer)

        if save:
            for answer in answers:
                answer.save()

        return answers

    def __str__(self):
        return f"Survey for {self.survey.program} filled out at {self.time_filled}"

class SurveyCompletion(models.Model):
    """ Marks that a user has filled out a survey.

    SurveyResponse is anonymous, so this is the only place that records which
    survey a user completed.  A blank section means the general (program-wide)
    questions; otherwise it is the per-class questions for that section. """
    user = AjaxForeignKey('users.ESPUser', on_delete=models.CASCADE)
    survey = models.ForeignKey(Survey, on_delete=models.CASCADE)
    section = AjaxForeignKey('program.ClassSection', blank=True, null=True, on_delete=models.CASCADE)
    time = models.DateTimeField(default=datetime.datetime.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['user', 'survey'],
                condition=models.Q(section__isnull=True),
                name='unique_general_survey_completion',
            ),
            models.UniqueConstraint(
                fields=['user', 'survey', 'section'],
                condition=models.Q(section__isnull=False),
                name='unique_section_survey_completion',
            ),
        ]

    @classmethod
    def user_completed(cls, user, survey, section=None):
        """ Returns True if user has completed survey (for section, if given). """
        return cls.objects.filter(user=user, survey=survey, section=section).exists()

    def __str__(self):
        if self.section_id:
            return f"{self.user} completed {self.survey.name} for {self.section}"
        return f"{self.user} completed {self.survey.name}"

class QuestionType(models.Model):
    """ A type of question.
    Examples:
        - Yes/No
        - Rate from 1-5
        - Free Response short
        - Free Response long
    """

    # Canonical name for the Long Answer row in migrations / DB (template path derives from name).
    LONG_ANSWER_NAME = 'Long Answer'
    # Types whose _param_values are the list of choices (compared case-insensitively, like template_file).
    CHOICE_NAMES = ('multiple choice', 'checkboxes')
    # Rating type whose extra _param_values are one label per rating.
    LABELED_RATING_NAME = 'labeled numeric rating'
    # Normalized (as in Question.get_params) name of the param that sets the size of a rating scale.
    NUM_RATINGS_PARAM = 'number_of_ratings'

    name = models.CharField(max_length=255)
    _param_names = models.TextField("Parameter names", blank=True,
                                    help_text="A pipe (|) delimited list of parameter names.")
    param_names = ListField('_param_names')
    is_numeric = models.BooleanField(default=False)
    is_countable = models.BooleanField(default=False)

    @property
    def template_file(self):
        return f'survey/questions/{self.name.replace(" ", "_").lower()}.html'

    def __str__(self):
        if len(self.param_names) > 0:
            return f'{self.name}: includes {self._param_names.replace("|", ", ")}'
        else:
            return str(self.name)

    def clean(self):
        super().clean()
        # Questions are rendered from template_file, so it must exist.
        try:
            loader.get_template(self.template_file)
        except TemplateDoesNotExist:
            raise ValidationError({
                'name': f'No question template found at {self.template_file}.',
            })

class Question(models.Model):
    survey = models.ForeignKey(Survey, related_name="questions", on_delete=models.CASCADE)
    name = models.CharField(max_length=255)
    question_type = models.ForeignKey(QuestionType, on_delete=models.CASCADE)
    _param_values = models.TextField("Parameter values", blank=True,
                                     help_text="A pipe (|) delimited list of values.")
    param_values = ListField('_param_values')
    per_class = models.BooleanField(default=False)
    seq = models.IntegerField(default=0)

    def get_params(self):
        " Get the parameters for this question, as a dictionary. "

        a, b = self.question_type.param_names, self.param_values
        params = OrderedDict(list(zip([x.replace(' ', '_').lower() for x in a],
                          b)))
        min_length = min(len(a), len(b))
        params['list'] = b[min_length:]

        return params

    def clean(self):
        super().clean()
        self._validate_long_answer_params()
        self._validate_choice_params()
        self._validate_rating_params()

    def _is_long_answer_question_type(self):
        """True if this question uses the Long Answer type, without an extra query when FK is cached."""
        if not self.question_type_id:
            return False
        cached = self.__dict__.get('question_type')
        if cached is not None:
            return cached.name == QuestionType.LONG_ANSWER_NAME
        return QuestionType.objects.filter(
            pk=self.question_type_id,
            name=QuestionType.LONG_ANSWER_NAME,
        ).exists()

    def _validate_long_answer_params(self):
        """Ensure Long Answer questions have a valid textarea row count (>= 1)."""
        if not self._is_long_answer_question_type():
            return
        vals = self.param_values
        if not vals or not str(vals[0]).strip():
            raise ValidationError({
                '_param_values': (
                    f'{QuestionType.LONG_ANSWER_NAME} questions require a Rows value of at least 1.'
                ),
            })
        try:
            rows = int(str(vals[0]).strip())
        except (ValueError, TypeError):
            raise ValidationError({
                '_param_values': 'Rows must be a whole number.',
            })
        if rows < 1:
            raise ValidationError({
                '_param_values': 'Rows must be at least 1.',
            })

    def _validate_choice_params(self):
        """Ensure Multiple Choice / Checkboxes questions have at least one choice and no blank choices."""
        if not self.question_type_id or self.question_type.name.lower() not in QuestionType.CHOICE_NAMES:
            return
        choices = [str(c).strip() for c in self.param_values]
        if not choices:
            raise ValidationError({
                '_param_values': f'{self.question_type.name} questions require at least one choice.',
            })
        if not all(choices):
            raise ValidationError({
                '_param_values': 'Choices cannot be blank.',
            })

    def _validate_rating_params(self):
        """Ensure question types with a "Number of ratings" param have a whole number >= 2 for it."""
        if not self.question_type_id:
            return
        names = [x.replace(' ', '_').lower() for x in self.question_type.param_names]
        if QuestionType.NUM_RATINGS_PARAM not in names:
            return
        idx = names.index(QuestionType.NUM_RATINGS_PARAM)
        vals = self.param_values
        value = str(vals[idx]).strip() if idx < len(vals) else ''
        if not value:
            raise ValidationError({
                '_param_values': f'{self.question_type.name} questions require a Number of ratings.',
            })
        try:
            num_ratings = int(value)
        except ValueError:
            raise ValidationError({
                '_param_values': 'Number of ratings must be a whole number.',
            })
        if num_ratings < 2:
            raise ValidationError({
                '_param_values': 'Number of ratings must be at least 2.',
            })
        if self.question_type.name.lower() == QuestionType.LABELED_RATING_NAME:
            labels = [str(x).strip() for x in vals[len(names):]]
            if len(labels) != num_ratings or not all(labels):
                raise ValidationError({
                    '_param_values': f'Provide a label for each of the {num_ratings} ratings.',
                })

    def __str__(self):
        return f'{self.survey.name}, {self.seq}: "{self.name}" ({self.question_type.name})'

    def get_value(self, data_dict):
        question_key = f'question_{self.id}'

        try:
            value = data_dict.getlist(question_key)
            if len(value) == 1:
                value = value[0]
        except AttributeError:
            value = data_dict.get(question_key, None)

        return value

    def render(self, data_dict=None):
        """ Render this question to text (usually HTML).

        If specified, data_dict will contain the pre-filled data
        from a GET or POST operation.
        """

        ##########
        # Get any pre-filled data
        if not data_dict:
            data_dict = {}
        value = self.get_value(data_dict)

        ##########
        # Render the HTML
        params = self.get_params()
        params['name'] = self.name
        params['id'] = self.id
        params['value'] = value

        if self.per_class:
            params['for_class'] = True

        return loader.render_to_string(self.question_type.template_file, params)

    @cache_function
    def global_average(self):
        def pretty_val(val):
            if val == 0:
                return 'N/A'
            else:
                return str(round(val, 2))

        if not self.question_type.is_numeric:
            return None

        try:
            ans = Answer.objects.filter(question=self)
            ans_count = ans.count()
            ans_sum = 0.0
            for a in ans:
                ans_sum += float(a.answer)
            if ans_count == 0:
                new_val = 0
            else:
                new_val = ans_sum // ans_count;
            return pretty_val(new_val)
        except (ValueError, TypeError):
            return 'N/A'
    global_average.depend_on_row('survey.Answer', lambda ans: {'self': ans.question})

    class Meta:
        ordering = ['seq']

class Answer(models.Model):
    """ An answer for a single question for a single survey response. """

    survey_response = models.ForeignKey(SurveyResponse, db_index=True,
                                        related_name='answers', on_delete=models.CASCADE)

    ## Generic ForeignKey: either the program, the class, or the section ##
    content_type = models.ForeignKey(ContentType, blank=True, null=True, on_delete=models.CASCADE)
    object_id = models.PositiveIntegerField(blank=True, null=True)
    target = GenericForeignKey(ct_field='content_type', fk_field='object_id')
    ## End Generic ForeignKey ##

    question = models.ForeignKey(Question, db_index=True, on_delete=models.CASCADE)
    value_type = models.TextField()
    value = models.TextField()

    def clean(self):
        super().clean()
        if (self.content_type_id is None) != (self.object_id is None):
            from django.core.exceptions import ValidationError
            raise ValidationError("Both parts of the GenericForeignKey (content_type and object_id) must be either both null or both set.")

    def save(self, *args, **kwargs):
        self.clean()
        return super().save(*args, **kwargs)

    def _answer_getter(self):
        """ The actual, unpickled answer. """
        if not self.value:
            return None
        if hasattr(self, '_answer'):
            return self._answer
        if self.value_type == "<class 'list'>":
            value = json.loads(self.value)
        else:
            value = self.value
        self._answer = value
        return value

    def _answer_setter(self, value):
        self._answer = value
        self.value_type = str(type(value))
        if self.value_type == "<class 'list'>":
            self.value = json.dumps(value)
        else:
            self.value = value

    answer = property(_answer_getter, _answer_setter)

    def __str__(self):
        return f"Answer for question #{self.question.id}: {self.value}"
