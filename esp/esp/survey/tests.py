"""
Tests for esp.survey

- Model tests: ListField descriptor, Survey, SurveyResponse, QuestionType, Question, Answer
- CSV Import tests: parse_csv utility function for bulk question import
- View tests: Cross-program teacher survey responses page
"""
import datetime
import re
from importlib import import_module
from types import SimpleNamespace

from django.apps import apps as django_apps
from django.contrib.auth.models import Group
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.db import connection
from django.http import HttpResponse
from django.test import RequestFactory
from unittest.mock import MagicMock, patch

from esp.program.class_status import ClassStatus
from esp.program.models import ClassCategories, ClassSection, ClassSubject, Program
from esp.program.tests import ProgramFrameworkTest
from esp.program.modules.base import ProgramModuleObj
from esp.survey.models import (
    Answer,
    ListField,
    Question,
    QuestionType,
    Survey,
    SurveyResponse,
)
from esp.survey.templatetags.survey import average, stdev
from esp.survey.views import survey_review
from esp.program.modules.forms.surveys import QuestionForm
from esp.tests.util import CacheFlushTestCase as TestCase


def _setup_roles():
    for name in ['Student', 'Teacher', 'Educator', 'Guardian', 'Volunteer', 'Administrator']:
        Group.objects.get_or_create(name=name)


# ===== Model Tests =====

class ListFieldTest(TestCase):
    """Test the ListField descriptor used in QuestionType."""

    def test_get_returns_tuple(self):
        qt = QuestionType.objects.create(
            name='Test Type',
            _param_names='a|b|c',
            is_numeric=False,
            is_countable=False,
        )
        self.assertEqual(qt.param_names, ('a', 'b', 'c'))

    def test_get_empty_string(self):
        qt = QuestionType.objects.create(
            name='Empty Params',
            _param_names='',
            is_numeric=False,
            is_countable=False,
        )
        result = qt.param_names
        self.assertIsInstance(result, tuple)

    def test_set(self):
        qt = QuestionType.objects.create(
            name='Settable',
            _param_names='',
            is_numeric=False,
            is_countable=False,
        )
        qt.param_names = ('x', 'y', 'z')
        self.assertEqual(qt._param_names, 'x|y|z')


class SurveyTest(TestCase):
    def setUp(self):
        super().setUp()
        _setup_roles()
        self.program = Program.objects.create(grade_min=7, grade_max=12)
        self.survey = Survey.objects.create(
            name='Test Survey',
            program=self.program,
            category='learn',
        )

    def test_str(self):
        result = str(self.survey)
        self.assertIn('Test Survey', result)

    def test_num_participants_zero(self):
        self.assertEqual(self.survey.num_participants(), 0)

    def test_num_participants_with_responses(self):
        self.program.students = MagicMock(return_value={'test_filter': ['user1']})
        with patch('esp.tagdict.models.Tag.getProgramTag', return_value='test_filter'):
            count = self.survey.num_participants()
        self.assertGreaterEqual(count, 1)


class SurveyResponseTest(TestCase):
    def setUp(self):
        super().setUp()
        _setup_roles()
        self.program = Program.objects.create(grade_min=7, grade_max=12)
        self.survey = Survey.objects.create(
            name='Response Survey',
            program=self.program,
            category='teach',
        )
        self.response = SurveyResponse.objects.create(survey=self.survey)

    def test_str(self):
        result = str(self.response)
        self.assertIsNotNone(result)

    def test_time_filled_auto(self):
        self.assertIsNotNone(self.response.time_filled)


class QuestionTypeTest(TestCase):
    def test_str_with_params(self):
        qt = QuestionType.objects.create(
            name='Rating',
            _param_names='min|max|step',
            is_numeric=True,
            is_countable=True,
        )
        result = str(qt)
        self.assertIn('Rating', result)

    def test_is_numeric(self):
        qt = QuestionType.objects.create(
            name='Numeric',
            _param_names='',
            is_numeric=True,
            is_countable=False,
        )
        self.assertTrue(qt.is_numeric)

    def test_is_countable(self):
        qt = QuestionType.objects.create(
            name='Countable',
            _param_names='',
            is_numeric=False,
            is_countable=True,
        )
        self.assertTrue(qt.is_countable)

    def test_clean_rejects_name_without_template(self):
        qt = QuestionType(name='open response')
        with self.assertRaises(ValidationError) as cm:
            qt.full_clean()
        self.assertIn('name', cm.exception.message_dict)

    def test_clean_accepts_name_with_template(self):
        QuestionType(name='Long Answer', _param_names='Rows').full_clean()

    def test_migration_question_types_have_templates(self):
        create_question_types = import_module(
            'esp.survey.migrations.0002_auto_20200301_1048').create_question_types
        # Re-run in case a TransactionTestCase flushed the migrated rows.
        create_question_types(django_apps, SimpleNamespace(connection=connection))
        for qt in QuestionType.objects.all():
            with self.subTest(name=qt.name):
                qt.full_clean()


class QuestionTest(TestCase):
    def setUp(self):
        super().setUp()
        _setup_roles()
        self.program = Program.objects.create(grade_min=7, grade_max=12)
        self.survey = Survey.objects.create(
            name='Q Survey',
            program=self.program,
            category='learn',
        )
        self.qt = QuestionType.objects.create(
            name='Yes/No',
            _param_names='',
            is_numeric=False,
            is_countable=False,
        )
        self.question = Question.objects.create(
            survey=self.survey,
            name='Do you like it?',
            question_type=self.qt,
            _param_values='',
            seq=1,
        )

    def test_str(self):
        result = str(self.question)
        self.assertIn('Do you like it?', result)

    def test_get_params(self):
        params = self.question.get_params()
        self.assertIsInstance(params, dict)


class LongAnswerQuestionValidationTest(TestCase):
    """Long Answer questions store textarea height in _param_values (Rows)."""

    def setUp(self):
        super().setUp()
        _setup_roles()
        self.program = Program.objects.create(grade_min=7, grade_max=12)
        self.survey = Survey.objects.create(
            name='Long Answer Survey',
            program=self.program,
            category='learn',
        )
        self.la_type, _ = QuestionType.objects.get_or_create(
            name='Long Answer',
            defaults={
                '_param_names': 'Rows',
                'is_numeric': False,
                'is_countable': False,
            },
        )

    def _question(self, param_values):
        return Question(
            survey=self.survey,
            name='Tell us more',
            question_type=self.la_type,
            _param_values=param_values,
            seq=0,
        )

    def test_full_clean_accepts_positive_rows(self):
        q = self._question('8')
        q.full_clean()

    def test_full_clean_rejects_negative_rows(self):
        q = self._question('-3')
        with self.assertRaises(ValidationError):
            q.full_clean()

    def test_full_clean_rejects_zero_rows(self):
        q = self._question('0')
        with self.assertRaises(ValidationError):
            q.full_clean()

    def test_full_clean_rejects_empty_param(self):
        q = self._question('')
        with self.assertRaises(ValidationError):
            q.full_clean()

    def test_full_clean_rejects_non_integer_rows(self):
        q = self._question('abc')
        with self.assertRaises(ValidationError):
            q.full_clean()

    def test_full_clean_rejects_whitespace_only_rows(self):
        q = self._question('   ')
        with self.assertRaises(ValidationError):
            q.full_clean()

    def test_full_clean_rejects_float_string_rows(self):
        q = self._question('3.5')
        with self.assertRaises(ValidationError):
            q.full_clean()


class AnswerTest(TestCase):
    def setUp(self):
        super().setUp()
        _setup_roles()
        self.program = Program.objects.create(grade_min=7, grade_max=12)
        self.survey = Survey.objects.create(
            name='A Survey',
            program=self.program,
            category='learn',
        )
        self.qt = QuestionType.objects.create(
            name='Free',
            _param_names='',
            is_numeric=False,
            is_countable=False,
        )
        self.question = Question.objects.create(
            survey=self.survey,
            name='Comments?',
            question_type=self.qt,
            _param_values='',
            seq=1,
        )
        self.response = SurveyResponse.objects.create(survey=self.survey)
        self.answer = Answer.objects.create(
            survey_response=self.response,
            question=self.question,
            value='test answer',
        )

    def test_str(self):
        result = str(self.answer)
        self.assertIsNotNone(result)

    def test_answer_property_setter_and_getter(self):
        self.answer.answer = 'New answer'
        self.answer.save()
        self.answer.refresh_from_db()
        self.assertEqual(self.answer.answer, 'New answer')

    def testAnswerCleanValidation(self):
        '''Test that Answer.save() raises ValidationError if GenericForeignKey is partial.'''
        from django.core.exceptions import ValidationError

        # Both null -> OK
        ans_null = Answer(survey_response=self.response, question=self.question, value='test', content_type=None, object_id=None)
        ans_null.clean()  # Should not raise

        # Both set -> OK
        ct = ContentType.objects.get_for_model(self.program)
        ans_set = Answer(survey_response=self.response, question=self.question, value='test', content_type=ct, object_id=self.program.id)
        ans_set.clean()  # Should not raise

        # content_type set, object_id null -> ValidationError on save()
        ans_ct_only = Answer(survey_response=self.response, question=self.question, value='test', content_type=ct, object_id=None)
        with self.assertRaisesMessage(ValidationError, "Both parts of the GenericForeignKey"):
            ans_ct_only.save()

        # content_type null, object_id set -> ValidationError on save()
        ans_id_only = Answer(survey_response=self.response, question=self.question, value='test', content_type=None, object_id=self.program.id)
        with self.assertRaisesMessage(ValidationError, "Both parts of the GenericForeignKey"):
            ans_id_only.save()


class AnswerMigrationTest(TestCase):
    """Migrations 0005 and 0006 convert answers saved by the Python 2 code."""
    # What Python 2's pickle.dumps() gave for checkbox answers
    PY2_UNICODE_LIST = "(lp0\nVOption A\np1\naVCaf\\u00e9\np2\na."
    PY2_BYTES_LIST = "(lp0\nS'Option A'\np1\naS'Option B'\np2\na."

    def setUp(self):
        super().setUp()
        _setup_roles()
        survey = Survey.objects.create(name='A Survey', category='learn')
        question_type = QuestionType.objects.create(name='Free', _param_names='')
        self.question = Question.objects.create(
            survey=survey, name='Q', question_type=question_type, _param_values='', seq=1)
        checkboxes, _ = QuestionType.objects.get_or_create(name='Checkboxes', defaults={'is_countable': True})
        self.checkbox_question = Question.objects.create(
            survey=survey, name='Pick', question_type=checkboxes, _param_values='Option A|Option B|Café', seq=2)
        favorite, _ = QuestionType.objects.get_or_create(name='Favorite Class')
        self.favorite_question = Question.objects.create(
            survey=survey, name='Favorites', question_type=favorite, _param_values='', seq=3)
        self.response = SurveyResponse.objects.create(survey=survey)

    def make_answer(self, value, value_type='str', question=None):
        return Answer.objects.create(survey_response=self.response, question=question or self.question,
                                     value=value, value_type=value_type)

    def run_migration(self, name, function):
        migration = import_module('esp.survey.migrations.' + name)
        getattr(migration, function)(django_apps, SimpleNamespace(connection=connection))

    def assertAnswer(self, answer, value, value_type):
        answer = Answer.objects.get(id=answer.id)
        self.assertEqual(answer.value_type, value_type)
        self.assertEqual(answer.answer, value)

    def test_0005_converts_python2_answers(self):
        text = self.make_answer(':Great class')
        unicode_list = self.make_answer('+' + self.PY2_UNICODE_LIST)
        bytes_list = self.make_answer('+' + self.PY2_BYTES_LIST)
        number = self.make_answer('+I5\n.')
        self.run_migration('0005_answer_migration', 'migrate_answers')
        self.assertAnswer(text, 'Great class', "<class 'str'>")
        self.assertAnswer(unicode_list, ['Option A', 'Café'], "<class 'list'>")
        self.assertAnswer(bytes_list, ['Option A', 'Option B'], "<class 'list'>")
        self.assertAnswer(number, '5', "<class 'str'>")

    def test_0005_leaves_other_answers_alone(self):
        # Answers saved since Python 3 have a full value_type
        new_text = self.make_answer(':)', "<class 'str'>")
        new_plus = self.make_answer('+1 to this', "<class 'str'>")
        not_a_pickle = self.make_answer('+not a pickle')
        no_code = self.make_answer("+cos\nsystem\n(S'true'\ntR.")
        self.run_migration('0005_answer_migration', 'migrate_answers')
        self.assertAnswer(new_text, ':)', "<class 'str'>")
        self.assertAnswer(new_plus, '+1 to this', "<class 'str'>")
        self.assertAnswer(not_a_pickle, '+not a pickle', 'str')
        self.assertAnswer(no_code, "+cos\nsystem\n(S'true'\ntR.", 'str')

    def test_0005_decodes_each_byte_string_on_its_own(self):
        # Python 2 byte strings: UTF-8 "\u00e9" and Latin-1 "\u00fc" in one list
        mixed = self.make_answer("+(lp0\nS'\\xc3\\xa9'\np1\naS'\\xfc'\np2\na.")
        self.run_migration('0005_answer_migration', 'migrate_answers')
        self.assertAnswer(mixed, ['\u00e9', '\u00fc'], "<class 'list'>")

    def test_0005_leaves_lists_that_are_not_lists_of_strings(self):
        numbers = self.make_answer('+(lp0\nI1\naI2\na.')
        # A list that contains itself can't be saved as JSON
        circular = self.make_answer('+(lp0\ng0\na.')
        self.run_migration('0005_answer_migration', 'migrate_answers')
        self.assertAnswer(numbers, '+(lp0\nI1\naI2\na.', 'str')
        self.assertAnswer(circular, '+(lp0\ng0\na.', 'str')

    def test_0006_leaves_lists_shorter_than_two(self):
        # One checked box was saved as plain text, so these are labels
        empty = self.make_answer('(l.', question=self.checkbox_question)
        single = self.make_answer('(lp0\nVOnly\np1\na.', question=self.checkbox_question)
        self.run_migration('0006_repair_pickled_answers', 'repair_answers')
        self.assertAnswer(empty, '(l.', 'str')
        self.assertAnswer(single, '(lp0\nVOnly\np1\na.', 'str')

    def test_0006_leaves_option_labels_that_parse_as_pickles(self):
        # A printable label that decodes to a list of two strings
        label = "](U " + "a" * 32 + "q!h!e."
        self.checkbox_question._param_values = 'Option A|' + label
        self.checkbox_question.save()
        answer = self.make_answer(label, question=self.checkbox_question)
        self.run_migration('0006_repair_pickled_answers', 'repair_answers')
        self.assertAnswer(answer, label, 'str')

    def test_0006_repairs_answers_the_old_0005_left_as_pickles(self):
        stripped = self.make_answer(self.PY2_UNICODE_LIST, question=self.checkbox_question)
        single = self.make_answer('Option B', question=self.checkbox_question)
        self.run_migration('0006_repair_pickled_answers', 'repair_answers')
        self.assertAnswer(stripped, ['Option A', 'Café'], "<class 'list'>")
        self.assertAnswer(single, 'Option B', 'str')

    def test_0006_repairs_favorite_class_answers(self):
        # Favorite Class questions also use checkboxes (one per class ID)
        stripped = self.make_answer("(lp0\nV12\np1\naV34\np2\na.", question=self.favorite_question)
        self.run_migration('0006_repair_pickled_answers', 'repair_answers')
        self.assertAnswer(stripped, ['12', '34'], "<class 'list'>")

    def test_fresh_upgrade_keeps_checkbox_labels_that_parse_as_pickles(self):
        # 0005 gives converted strings the modern type, so 0006 leaves them alone
        label = self.make_answer(':(l.', question=self.checkbox_question)
        self.run_migration('0005_answer_migration', 'migrate_answers')
        self.run_migration('0006_repair_pickled_answers', 'repair_answers')
        self.assertAnswer(label, '(l.', "<class 'str'>")

    def test_0006_leaves_free_text_that_parses_as_a_pickle(self):
        # Only checkbox questions had pickled answers; other text is never unpickled
        number = self.make_answer('I5\n.')
        list_like = self.make_answer(self.PY2_UNICODE_LIST)
        text = self.make_answer('Fine.\nThanks.')
        self.run_migration('0006_repair_pickled_answers', 'repair_answers')
        self.assertAnswer(number, 'I5\n.', 'str')
        self.assertAnswer(list_like, self.PY2_UNICODE_LIST, 'str')
        self.assertAnswer(text, 'Fine.\nThanks.', 'str')


# ===== Choice / Rating Question Validation Tests =====

class ChoiceAndRatingQuestionValidationTest(TestCase):
    """Choice and rating questions store their choices / scale size in _param_values (#3858)."""

    def setUp(self):
        super().setUp()
        _setup_roles()
        self.program = Program.objects.create(grade_min=7, grade_max=12)
        self.survey = Survey.objects.create(
            name='Validation Test Survey',
            program=self.program,
            category='learn',
        )
        # Same definitions as the survey 0002 data migration
        self.qt_mc, _ = QuestionType.objects.get_or_create(
            name='Multiple Choice', defaults={'is_countable': True})
        self.qt_cb, _ = QuestionType.objects.get_or_create(
            name='Checkboxes', defaults={'is_countable': True})
        self.qt_nr, _ = QuestionType.objects.get_or_create(
            name='Numeric Rating',
            defaults={
                '_param_names': 'Number of ratings|Lower text|Middle text|Upper text',
                'is_numeric': True,
                'is_countable': True,
            },
        )
        self.qt_lnr, _ = QuestionType.objects.get_or_create(
            name='Labeled Numeric Rating',
            defaults={
                '_param_names': 'Number of ratings',
                'is_numeric': True,
                'is_countable': True,
            },
        )

    def _question(self, qt, param_values):
        return Question(
            survey=self.survey,
            name='Test Question',
            question_type=qt,
            _param_values=param_values,
            seq=0,
        )

    def _assert_invalid(self, qt, param_values, message):
        with self.assertRaisesMessage(ValidationError, message):
            self._question(qt, param_values).full_clean()

    def test_choices_valid(self):
        for qt in (self.qt_mc, self.qt_cb):
            self._question(qt, 'Choice 1|Choice 2|Choice 3').full_clean()
            self._question(qt, 'Only choice').full_clean()

    def test_choices_rejects_empty(self):
        for qt in (self.qt_mc, self.qt_cb):
            self._assert_invalid(qt, '', 'require at least one choice')
            self._assert_invalid(qt, '   ', 'require at least one choice')

    def test_choices_rejects_blank_choice(self):
        for qt in (self.qt_mc, self.qt_cb):
            self._assert_invalid(qt, '  |  ', 'Choices cannot be blank')
            self._assert_invalid(qt, 'A||B', 'Choices cannot be blank')
            self._assert_invalid(qt, 'A|B|', 'Choices cannot be blank')

    def test_choices_type_name_case_insensitive(self):
        qt = QuestionType.objects.create(name='checkboxes')
        self._assert_invalid(qt, '', 'require at least one choice')

    def test_ratings_valid(self):
        self._question(self.qt_nr, '5|Bad|OK|Good').full_clean()
        self._question(self.qt_nr, '2').full_clean()
        self._question(self.qt_lnr, '3|Bad|OK|Good').full_clean()

    def test_ratings_rejects_missing(self):
        for qt in (self.qt_nr, self.qt_lnr):
            self._assert_invalid(qt, '', 'require a Number of ratings')
            self._assert_invalid(qt, ' |Bad|Good', 'require a Number of ratings')

    def test_ratings_rejects_non_integer(self):
        for qt in (self.qt_nr, self.qt_lnr):
            self._assert_invalid(qt, 'f|Bad|Good', 'must be a whole number')
            self._assert_invalid(qt, '2.5|Bad|Good', 'must be a whole number')

    def test_ratings_rejects_below_minimum(self):
        for qt in (self.qt_nr, self.qt_lnr):
            for val in ('1', '0', '-3'):
                self._assert_invalid(qt, val + '|Bad|Good', 'must be at least 2')

    def test_labeled_ratings_require_label_per_rating(self):
        self._assert_invalid(self.qt_lnr, '2', 'label for each of the 2 ratings')
        self._assert_invalid(self.qt_lnr, '3|Bad|Good', 'label for each of the 3 ratings')
        self._assert_invalid(self.qt_lnr, '3|Bad||Good', 'label for each of the 3 ratings')
        self._assert_invalid(self.qt_lnr, '2|Bad|OK|Good', 'label for each of the 2 ratings')

    def test_ratings_keyed_on_param_name_not_type_name(self):
        qt = QuestionType.objects.create(
            name='Custom Scale',
            _param_names='Prompt|Number of ratings',
            is_numeric=True,
        )
        self._question(qt, 'Rate it|4').full_clean()
        self._assert_invalid(qt, 'Rate it|f', 'must be a whole number')
        self._assert_invalid(qt, 'Rate it', 'require a Number of ratings')

    def test_other_types_unaffected(self):
        qt = QuestionType.objects.create(name='Free Response')
        self._question(qt, '').full_clean()

    def test_question_form_reports_error_on_param_values(self):
        data = {
            'name': 'Test Question',
            'question_type': self.qt_nr.id,
            'survey': self.survey.id,
            '_param_values': 'f|Bad|OK|Good',
            'seq': 1,
        }
        form = QuestionForm(data=data, cur_prog=self.program)
        self.assertFalse(form.is_valid())
        self.assertIn('_param_values', form.errors)
        self.assertIn('must be a whole number', str(form.errors['_param_values']))

        data['_param_values'] = '5|Bad|OK|Good'
        form = QuestionForm(data=data, cur_prog=self.program)
        self.assertTrue(form.is_valid(), form.errors)


# ===== CSV Import Tests =====

class CSVImportTest(TestCase):
    """Test the parse_csv utility function for CSV survey question import."""

    def setUp(self):
        super().setUp()
        _setup_roles()
        self.program = Program.objects.create(grade_min=7, grade_max=12)
        self.survey = Survey.objects.create(
            name='CSV Test Survey',
            program=self.program,
            category='learn',
        )
        self.qt_yesno = QuestionType.objects.create(
            name='test yes-no response',
            _param_names='',
            is_numeric=False,
            is_countable=False,
        )
        self.qt_rating = QuestionType.objects.create(
            name='test numeric rating',
            _param_names='Number of ratings|Lower text|Upper text',
            is_numeric=True,
            is_countable=True,
        )

    def _make_csv_file(self, content):
        """Create a file-like object from CSV string content."""
        import io
        return io.BytesIO(content.encode('utf-8'))

    def test_csv_parse_valid(self):
        """Valid CSV with all columns produces correct parsed rows."""
        from esp.program.modules.forms.surveys import parse_csv

        csv_content = (
            'question_text,question_type,per_class,seq,param_values\n'
            'Do you like it?,test yes-no response,false,1,\n'
            'Rate the class,test numeric rating,true,2,5|Low|High\n'
        )
        parsed_rows, errors = parse_csv(self._make_csv_file(csv_content))
        self.assertEqual(len(errors), 0)
        self.assertEqual(len(parsed_rows), 2)
        self.assertEqual(parsed_rows[0]['question_text'], 'Do you like it?')
        self.assertEqual(parsed_rows[0]['question_type'], self.qt_yesno)
        self.assertFalse(parsed_rows[0]['per_class'])
        self.assertEqual(parsed_rows[0]['seq'], 1)
        self.assertEqual(parsed_rows[1]['question_text'], 'Rate the class')
        self.assertEqual(parsed_rows[1]['question_type'], self.qt_rating)
        self.assertTrue(parsed_rows[1]['per_class'])
        self.assertEqual(parsed_rows[1]['param_values'], '5|Low|High')

    def test_csv_parse_missing_required_column(self):
        """CSV missing question_text column returns header-level error."""
        from esp.program.modules.forms.surveys import parse_csv

        csv_content = 'question_type,per_class,seq\nyes-no response,false,1\n'
        parsed_rows, errors = parse_csv(self._make_csv_file(csv_content))
        self.assertEqual(len(parsed_rows), 0)
        self.assertEqual(len(errors), 1)
        self.assertEqual(errors[0]['row_number'], 0)
        self.assertIn('question_text', errors[0]['message'])

    def test_csv_parse_invalid_question_type(self):
        """Unrecognized question_type is flagged as error."""
        from esp.program.modules.forms.surveys import parse_csv

        csv_content = (
            'question_text,question_type\n'
            'Some question,nonexistent_type\n'
        )
        parsed_rows, errors = parse_csv(self._make_csv_file(csv_content))
        self.assertEqual(len(parsed_rows), 0)
        self.assertEqual(len(errors), 1)
        self.assertIn('nonexistent_type', errors[0]['message'])

    def test_csv_parse_invalid_per_class(self):
        """Non-boolean per_class value is flagged as error."""
        from esp.program.modules.forms.surveys import parse_csv

        csv_content = (
            'question_text,question_type,per_class\n'
            'Some question,yes-no response,maybe\n'
        )
        parsed_rows, errors = parse_csv(self._make_csv_file(csv_content))
        self.assertEqual(len(parsed_rows), 0)
        self.assertEqual(len(errors), 1)
        self.assertIn('per_class', errors[0]['message'])

    def test_csv_parse_partial_errors(self):
        """Mix of valid/invalid rows: valid rows succeed, invalid rows reported."""
        from esp.program.modules.forms.surveys import parse_csv

        csv_content = (
            'question_text,question_type,per_class,seq,param_values\n'
            'Good question,yes-no response,false,1,\n'
            ',yes-no response,false,2,\n'
            'Another good one,numeric rating,true,3,5|Low|Mid|High\n'
        )
        parsed_rows, errors = parse_csv(self._make_csv_file(csv_content))
        self.assertEqual(len(parsed_rows), 2)
        self.assertEqual(len(errors), 1)
        self.assertEqual(errors[0]['row_number'], 3)
        self.assertIn('question_text is empty', errors[0]['message'])

    def test_csv_parse_invalid_param_values(self):
        """param_values are checked with the same rules as the question form."""
        from esp.program.modules.forms.surveys import parse_csv

        csv_content = (
            'question_text,question_type,param_values\n'
            'Rate it,test numeric rating,f|Low|High\n'
            'Rate it again,test numeric rating,1|Low|High\n'
            'Pick one,multiple choice,\n'
            'Pick some,checkboxes,A||C\n'
            'Rate it well,test numeric rating,5|Low|High\n'
        )
        parsed_rows, errors = parse_csv(self._make_csv_file(csv_content))
        self.assertEqual(len(parsed_rows), 1)
        self.assertEqual(parsed_rows[0]['row_number'], 6)
        self.assertEqual([e['row_number'] for e in errors], [2, 3, 4, 5])
        self.assertIn('whole number', errors[0]['message'])
        self.assertIn('at least 2', errors[1]['message'])
        self.assertIn('at least one choice', errors[2]['message'])
        self.assertIn('cannot be blank', errors[3]['message'])


# ===== View Tests (cross-program teacher survey page, #3228) =====

class TeacherSurveyAllTest(ProgramFrameworkTest):
    """Tests for the cross-program teacher survey responses page."""

    def setUp(self, *args, **kwargs):
        kwargs.update({
            'num_timeslots': 3, 'timeslot_length': 50, 'timeslot_gap': 10,
            'num_teachers': 3, 'classes_per_teacher': 1, 'sections_per_class': 1,
            'num_rooms': 6,
        })
        super().setUp(*args, **kwargs)

        self.add_student_profiles()
        self.schedule_randomly()

        for pmo in self.program.getModules():
            pmo.__class__ = ProgramModuleObj
            pmo.required = False
            pmo.save()

        # Create a student survey with per-class questions
        self.survey, _ = Survey.objects.get_or_create(
            name='Test Student Survey', program=self.program, category='learn')
        text_qtype, _ = QuestionType.objects.get_or_create(
            name='yes-no response')
        number_qtype, _ = QuestionType.objects.get_or_create(
            name='numeric rating', is_numeric=True, is_countable=True,
            _param_names="Number of ratings|Lower text|Middle text|Upper text")

        self.question_perclass, _ = Question.objects.get_or_create(
            survey=self.survey, name='Was this class good?',
            question_type=text_qtype, per_class=True, seq=0)
        self.question_rating, _ = Question.objects.get_or_create(
            survey=self.survey, name='Rate this class',
            question_type=number_qtype, per_class=True, seq=1,
            _param_values="5|Terrible|Okay|Awesome")

        # Pick a teacher and a section they teach
        self.teacher = self.teachers[0]
        self.section = self.teacher.getTaughtSections(self.program)[0]

        # Create a survey response with answers targeting this section
        self.response = SurveyResponse.objects.create(survey=self.survey)
        section_ct = ContentType.objects.get_for_model(self.section)
        Answer.objects.create(
            survey_response=self.response,
            question=self.question_perclass,
            content_type=section_ct,
            object_id=self.section.id,
            value='Yes', value_type="<class 'str'>")
        Answer.objects.create(
            survey_response=self.response,
            question=self.question_rating,
            content_type=section_ct,
            object_id=self.section.id,
            value='4', value_type="<class 'str'>")

    def test_teacher_sees_own_responses(self):
        """A teacher can view their own aggregated survey responses."""
        self.client.login(username=self.teacher.username, password='password')
        response = self.client.get('/myesp/survey_responses')
        self.assertEqual(response.status_code, 200)
        content = str(response.content, encoding='UTF-8')
        self.assertIn('All Survey Responses', content)
        self.assertIn(self.teacher.name(), content)
        self.assertIn(self.program.niceName(), content)
        self.assertIn('Was this class good?', content)

    def test_anonymous_user_redirected(self):
        """Anonymous users should be redirected to login."""
        self.client.logout()
        response = self.client.get('/myesp/survey_responses')
        self.assertEqual(response.status_code, 302)
        self.assertIn('login', response.url.lower())

    def test_admin_sees_teacher_search(self):
        """An admin sees the teacher search form."""
        admin = self.admins[0]
        self.client.login(username=admin.username, password='password')
        response = self.client.get('/myesp/survey_responses')
        self.assertEqual(response.status_code, 200)
        content = str(response.content, encoding='UTF-8')
        self.assertIn('Search for a teacher', content)

    def test_admin_search_for_teacher(self):
        """Admin can search for a specific teacher via teacher_id GET param."""
        admin = self.admins[0]
        self.client.login(username=admin.username, password='password')
        response = self.client.get(
            '/myesp/survey_responses?teacher_id=%d' % self.teacher.id)
        self.assertEqual(response.status_code, 200)
        content = str(response.content, encoding='UTF-8')
        self.assertIn(self.teacher.name(), content)
        self.assertIn(self.program.niceName(), content)

    def test_teacher_no_surveys(self):
        """A teacher with no surveys sees a 'no responses' message."""
        other_teacher = self.teachers[2]
        # Delete all surveys for this teacher's sections
        self.survey.delete()
        self.client.login(
            username=other_teacher.username, password='password')
        response = self.client.get('/myesp/survey_responses')
        self.assertEqual(response.status_code, 200)
        content = str(response.content, encoding='UTF-8')
        self.assertIn('No survey responses found', content)

    def test_student_gets_error(self):
        """A student (non-teacher) should get an error."""
        student = self.students[0]
        self.client.login(username=student.username, password='password')
        response = self.client.get('/myesp/survey_responses')
        # ESPError returns 500
        self.assertEqual(response.status_code, 500)

    def test_admin_search_invalid_teacher_id(self):
        """Invalid teacher_id is gracefully ignored."""
        admin = self.admins[0]
        self.client.login(username=admin.username, password='password')
        response = self.client.get(
            '/myesp/survey_responses?teacher_id=notanumber')
        self.assertEqual(response.status_code, 200)

    def test_admin_search_nonexistent_teacher(self):
        """Non-existent teacher_id is gracefully ignored."""
        admin = self.admins[0]
        self.client.login(username=admin.username, password='password')
        response = self.client.get(
            '/myesp/survey_responses?teacher_id=999999')
        self.assertEqual(response.status_code, 200)

    def test_summary_table_and_accordion_present(self):
        """The page includes the summary table and accordion elements."""
        self.client.login(username=self.teacher.username, password='password')
        response = self.client.get('/myesp/survey_responses')
        self.assertEqual(response.status_code, 200)
        content = str(response.content, encoding='UTF-8')
        self.assertIn('Overview', content)
        self.assertIn('summary-table', content)
        self.assertIn('Detailed Responses', content)
        self.assertIn('accordion-header', content)
        self.assertIn('Expand All', content)

    def test_summary_shows_rating_and_responses(self):
        """The summary table shows avg rating and response count."""
        self.client.login(username=self.teacher.username, password='password')
        response = self.client.get('/myesp/survey_responses')
        content = str(response.content, encoding='UTF-8')
        # Our test setup created 1 response with rating 4
        self.assertIn('4.0', content)
        # Response count should be visible in the summary table cell
        self.assertIn('>1<', content)

    def test_admin_post_search_for_teacher(self):
        """Admin can search for a teacher via POST form."""
        admin = self.admins[0]
        self.client.login(username=admin.username, password='password')
        response = self.client.post(
            '/myesp/survey_responses',
            {'target_user': self.teacher.id})
        self.assertEqual(response.status_code, 200)
        content = str(response.content, encoding='UTF-8')
        self.assertIn(self.teacher.name(), content)
        self.assertIn(self.program.niceName(), content)

    def test_admin_post_invalid_form(self):
        """Admin POST with invalid data shows form errors, not crash."""
        admin = self.admins[0]
        self.client.login(username=admin.username, password='password')
        response = self.client.post(
            '/myesp/survey_responses',
            {'target_user': 'not-a-valid-id'})
        self.assertEqual(response.status_code, 200)

    def test_teacher_no_responses_but_survey_exists(self):
        """A teacher with sections and a survey but zero responses doesn't crash."""
        self.response.delete()
        self.client.login(username=self.teacher.username, password='password')
        response = self.client.get('/myesp/survey_responses')
        self.assertEqual(response.status_code, 200)
        content = str(response.content, encoding='UTF-8')
        self.assertIn('N/A', content)
        self.assertIn('0', content)


class TeacherSurveyMultiSectionTest(ProgramFrameworkTest):
    """Tests for multi-section class aggregation in the survey page."""

    def setUp(self, *args, **kwargs):
        kwargs.update({
            'num_timeslots': 3, 'timeslot_length': 50, 'timeslot_gap': 10,
            'num_teachers': 2, 'classes_per_teacher': 1, 'sections_per_class': 2,
            'num_rooms': 6,
        })
        super().setUp(*args, **kwargs)

        self.add_student_profiles()
        self.schedule_randomly()

        for pmo in self.program.getModules():
            pmo.__class__ = ProgramModuleObj
            pmo.required = False
            pmo.save()

        self.survey, _ = Survey.objects.get_or_create(
            name='Multi-Section Survey', program=self.program, category='learn')
        number_qtype, _ = QuestionType.objects.get_or_create(
            name='numeric rating', is_numeric=True, is_countable=True,
            _param_names="Number of ratings|Lower text|Middle text|Upper text")
        self.question_rating, _ = Question.objects.get_or_create(
            survey=self.survey, name='Rate this class',
            question_type=number_qtype, per_class=True, seq=1,
            _param_values="5|Bad|OK|Great")

        self.teacher = self.teachers[0]
        self.sections = list(self.teacher.getTaughtSections(self.program).order_by('id'))
        assert len(self.sections) >= 2, "Need at least 2 sections for this test"

        section_ct = ContentType.objects.get_for_model(self.sections[0])
        # Section 1: rating 3
        resp1 = SurveyResponse.objects.create(survey=self.survey)
        Answer.objects.create(
            survey_response=resp1, question=self.question_rating,
            content_type=section_ct, object_id=self.sections[0].id,
            value='3', value_type="<class 'str'>")
        # Section 2: rating 5
        resp2 = SurveyResponse.objects.create(survey=self.survey)
        Answer.objects.create(
            survey_response=resp2, question=self.question_rating,
            content_type=section_ct, object_id=self.sections[1].id,
            value='5', value_type="<class 'str'>")

    def test_summary_aggregates_across_sections(self):
        """Summary shows one row per class with aggregated data, not per-section."""
        self.client.login(username=self.teacher.username, password='password')
        response = self.client.get('/myesp/survey_responses')
        self.assertEqual(response.status_code, 200)
        content = str(response.content, encoding='UTF-8')
        # Should show aggregated avg: (3+5)/2 = 4.0
        self.assertIn('4.0', content)
        # The class emailcode should appear only once in summary table
        emailcode = self.sections[0].parent_class.emailcode()
        summary_section = content.split('Detailed Responses')[0]
        self.assertEqual(summary_section.count(emailcode), 1,
                         "Class should appear exactly once in summary table")
        # Should show total 2 responses in the summary table
        self.assertIn('>2<', summary_section)


class TopClassesFilterTest(ProgramFrameworkTest):
    """The "Filter" form on the top classes page of a program with several student surveys."""

    def setUp(self, *args, **kwargs):
        kwargs.update({
            'num_timeslots': 1, 'timeslot_length': 50, 'timeslot_gap': 10,
            'num_teachers': 1, 'classes_per_teacher': 1, 'sections_per_class': 1,
            'num_rooms': 1,
        })
        super().setUp(*args, **kwargs)
        self.url = f'/manage/{self.program.getUrlBase()}/surveys/top_classes'
        self.client.login(username=self.admins[0].username, password='password')

        self.cls = self.program.classes()[0]
        rating_type, _ = QuestionType.objects.get_or_create(
            name='numeric rating', is_numeric=True, is_countable=True,
            _param_names='Number of ratings|Lower text|Middle text|Upper text')
        self.rating_survey = self._answered_survey(
            Question(name='Overall rating', question_type=rating_type, per_class=True, seq=0,
                     _param_values='5|Bad|Okay|Great'),
            4, self.cls.get_sections()[0])
        self.favorite_survey = self._answered_survey(
            Question(name='Which class did you like best?', seq=0,
                     question_type=QuestionType.objects.get(name='Favorite Class')),
            self.cls.id)

    def _answered_survey(self, question, answer, target=None):
        """A student survey with one question and one response to it."""
        question.survey = Survey.objects.create(
            name=f'{question.question_type} survey', program=self.program, category='learn')
        question.save()
        Answer.objects.create(
            survey_response=SurveyResponse.objects.create(survey=question.survey),
            question=question, target=target, answer=str(answer))
        return question.survey

    def _filter_fields(self, response):
        """What the browser sends when "Filter" is clicked."""
        form = re.search(r'<form action="" method="get".*?</form>', response.content.decode(), re.DOTALL).group()
        return {re.search(r'name="(\w+)"', field).group(1): re.search(r'value="([^"]*)"', field).group(1)
                for field in re.findall(r'<input[^>]*>', form)}

    def test_filter_stays_on_the_chosen_survey(self):
        self.assertContains(self.client.get(self.url), 'Please Select a Survey')
        for survey in (self.rating_survey, self.favorite_survey):
            with self.subTest(survey=survey.name):
                fields = self._filter_fields(self.client.get(self.url, {'survey_id': survey.id}))
                response = self.client.get(self.url, fields)
                self.assertNotContains(response, 'Please Select a Survey')
                self.assertEqual(response.context['survey'], survey)
                self.assertContains(response, f'id="class_{self.cls.emailcode()}"')

    def test_filter_stays_when_no_class_meets_the_minimums(self):
        for survey, minimum in ((self.rating_survey, {'rating_cut': '5.0'}), (self.favorite_survey, {'num_cut': '2'})):
            with self.subTest(survey=survey.name):
                response = self.client.get(self.url, {'survey_id': survey.id, **minimum})
                self.assertContains(response, 'No classes meet these minimums')
                self.assertNotContains(response, 'There are no responses')
                fields = self._filter_fields(response)
                self.assertEqual(fields, {**fields, 'survey_id': str(survey.id), **minimum})

    def test_survey_without_responses(self):
        SurveyResponse.objects.all().delete()
        for survey in (self.rating_survey, self.favorite_survey):
            for num_cut in ('1', '0'):
                with self.subTest(survey=survey.name, num_cut=num_cut):
                    response = self.client.get(self.url, {'survey_id': survey.id, 'num_cut': num_cut})
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(self._filter_fields(response)['num_cut'], num_cut)
                    self.assertNotContains(response, 'No classes meet these minimums')


# ===== View Tests (regressions for #5991) =====

class SurveyReviewSingleErrorHandlingTest(ProgramFrameworkTest):
    """
    Regression tests for #5991: `survey_review_single` used to pass an
    unvalidated query-string key straight into `SurveyResponse.objects.filter
    (id=...)`, raising an unhandled ValueError (-> 500 with no friendly
    message) for a non-numeric key instead of falling through to the
    existing "pick an individual response" ESPError message.
    """

    def setUp(self, *args, **kwargs):
        kwargs.update({
            'num_timeslots': 1, 'timeslot_length': 50, 'timeslot_gap': 10,
            'num_teachers': 1, 'classes_per_teacher': 1, 'sections_per_class': 1,
            'num_rooms': 1,
        })
        super().setUp(*args, **kwargs)

        self.survey, _ = Survey.objects.get_or_create(
            name='Review Single Survey', program=self.program, category='learn')
        self.response = SurveyResponse.objects.create(survey=self.survey)

        self.admin = self.admins[0]
        self.review_single_url = '/manage/%s/surveys/review_single' % self.program.getUrlBase()

    def test_non_numeric_key_shows_friendly_error(self):
        """A non-numeric query-string key no longer raises an unhandled ValueError."""
        self.client.login(username=self.admin.username, password='password')
        response = self.client.get('%s?not-a-number=' % self.review_single_url)
        self.assertEqual(response.status_code, 500)
        content = str(response.content, encoding='UTF-8')
        self.assertIn('reviewing the whole survey', content)

    def test_valid_response_id_still_works(self):
        """A valid numeric response id still resolves to that response's page."""
        self.client.login(username=self.admin.username, password='password')
        response = self.client.get('%s?%d=' % (self.review_single_url, self.response.id))
        self.assertEqual(response.status_code, 200)

    def test_missing_response_id_shows_friendly_error(self):
        """No query string at all still hits the pre-existing friendly error path."""
        self.client.login(username=self.admin.username, password='password')
        response = self.client.get(self.review_single_url)
        self.assertEqual(response.status_code, 500)
        content = str(response.content, encoding='UTF-8')
        self.assertIn('reviewing the whole survey', content)


class SurveyViewsContextIsolationTest(ProgramFrameworkTest):
    """
    Regression tests for #5991: `context = {}` as a default argument is a
    single dict created once at function-definition time, so every call
    that doesn't pass its own `context` used to mutate and reuse the exact
    same shared dict across requests. This class asserts each call now gets
    its own fresh dict.
    """

    def setUp(self, *args, **kwargs):
        kwargs.update({
            'num_timeslots': 1, 'timeslot_length': 50, 'timeslot_gap': 10,
            'num_teachers': 1, 'classes_per_teacher': 1, 'sections_per_class': 1,
            'num_rooms': 1,
        })
        super().setUp(*args, **kwargs)

        Survey.objects.get_or_create(
            name='Context Isolation Survey', program=self.program, category='learn')

        self.admin = self.admins[0]
        self.factory = RequestFactory()

    def _manage_request(self):
        request = self.factory.get('/')
        request.user = self.admin
        request.session = {}
        return request

    @patch('esp.survey.views.render_to_response')
    def test_context_dict_not_shared_across_calls(self, mock_render):
        """Two calls to survey_review get two distinct context dict objects."""
        mock_render.return_value = HttpResponse('')

        survey_review(self._manage_request(), 'manage', self.program.program_type, self.program.program_instance)
        first_context = mock_render.call_args[0][2]

        # Simulate data one request left behind in its context dict.
        first_context['leaked_from_first_request'] = True

        survey_review(self._manage_request(), 'manage', self.program.program_type, self.program.program_instance)
        second_context = mock_render.call_args[0][2]

        self.assertIsNot(first_context, second_context)
        self.assertNotIn('leaked_from_first_request', second_context)


# ===== Template Filter Tests =====

class SurveyTemplateFiltersTest(TestCase):
    """Tests for the average and stdev template filters in esp.survey.templatetags.survey."""

    def test_average_fractional_result(self):
        self.assertEqual(average([3, 4, 4]), '3.67')
        self.assertEqual(average(['3', '4', '4']), '3.67')

    def test_average_exact_result(self):
        self.assertEqual(average([2, 4, 6]), '4.0')
        self.assertEqual(average([5]), '5.0')

    def test_average_empty_list(self):
        self.assertEqual(average([]), 'N/A')

    def test_average_non_numeric_input(self):
        self.assertEqual(average(['3', 'invalid', '4']), 'N/A')
        self.assertEqual(average([None]), 'N/A')

    def test_stdev_fractional_result(self):
        # Population stdev of [3, 4, 4]: mean = 11/3, variance = 2/9, stdev = sqrt(2)/3 ≈ 0.4714 -> '0.47'
        self.assertEqual(stdev([3, 4, 4]), '0.47')
        self.assertEqual(stdev(['3', '4', '4']), '0.47')

    def test_stdev_distinguishes_from_mean_absolute_deviation(self):
        # For [1, 2, 3, 4]: mean = 2.5
        # Mean absolute deviation = (1.5 + 0.5 + 0.5 + 1.5) / 4 = 1.0
        # Population stdev = sqrt((2.25 + 0.25 + 0.25 + 2.25) / 4) = sqrt(1.25) ≈ 1.118 -> '1.12'
        self.assertEqual(stdev([1, 2, 3, 4]), '1.12')

    def test_stdev_identical_values(self):
        self.assertEqual(stdev([4, 4, 4]), '0.0')
        self.assertEqual(stdev([5]), '0.0')

    def test_stdev_empty_list(self):
        self.assertEqual(stdev([]), 'N/A')

    def test_stdev_non_numeric_input(self):
        self.assertEqual(stdev(['3', 'invalid', '4']), 'N/A')
        self.assertEqual(stdev([None]), 'N/A')


class SurveyResultsMalformedIdTest(ProgramFrameworkTest):
    """The survey results pages must ignore a non-numeric teacher_id,
    classsection_id or classsubject_id instead of raising ValueError
    (issue #6290)."""

    def setUp(self):
        super().setUp(num_students=0)
        self.survey = Survey.objects.create(
            name='Learn Survey', program=self.program, category='learn')
        Survey.objects.create(
            name='Teach Survey', program=self.program, category='teach')
        self.factory = RequestFactory()
        self.admin = self.admins[0]
        self.one, self.two = self.program.url.split('/')

    def call(self, method, data):
        from esp.survey.views import get_survey_info
        request = getattr(self.factory, method)('/manage/survey', data)
        request.user = self.admin
        return get_survey_info(request, 'manage', self.one, self.two)

    def test_non_numeric_get_teacher_id_is_ignored(self):
        for value in ['abc', '', '1.5']:
            user, prog, surveys = self.call('get', {'teacher_id': value})
            self.assertEqual(user, self.admin)
            self.assertEqual(prog, self.program)
            self.assertEqual(surveys.count(), 2)

    def test_non_numeric_post_teacher_id_is_ignored(self):
        user, prog, surveys = self.call('post', {'teacher_id': 'abc'})
        self.assertEqual(user, self.admin)
        self.assertEqual(surveys.count(), 2)

    def test_valid_teacher_id_still_selects_teacher(self):
        teacher = self.teachers[0]
        user, prog, surveys = self.call('get', {'teacher_id': str(teacher.id)})
        self.assertEqual(user, teacher)
        self.assertEqual(list(surveys), [self.survey])

    def test_searched_teacher_used_when_url_teacher_id_malformed(self):
        # The teacher search form posts back to the current URL, query string included.
        from esp.survey.views import get_survey_info
        teacher = self.teachers[0]
        request = self.factory.post('/manage/survey?teacher_id=abc', {'target_user': teacher.id})
        request.user = self.admin
        user, prog, surveys = get_survey_info(request, 'manage', self.one, self.two)
        self.assertEqual(user, teacher)
        self.assertEqual(list(surveys), [self.survey])

    def test_pages_render_with_malformed_ids(self):
        teacher = self.teachers[0]
        pages = [
            (self.admin, f'/manage/{self.program.url}/surveys/review'),
            (self.admin, f'/manage/{self.program.url}/surveys/review_pdf'),
            (self.admin, f'/manage/{self.program.url}/surveys/dump'),
            (teacher, f'/teach/{self.program.url}/survey/review'),
        ]
        with patch('esp.survey.views.render_to_latex', return_value=HttpResponse()):
            for user, url in pages:
                self.client.force_login(user)
                for key in ['teacher_id', 'classsection_id', 'classsubject_id']:
                    for value in ['abc', '', '1.5']:
                        for method in [self.client.get, self.client.post]:
                            with self.subTest(url=url, key=key, value=value, method=method.__name__):
                                response = method(url, {key: value})
                                self.assertEqual(response.status_code, 200)

    def test_review_selects_requested_teacher(self):
        teacher = self.teachers[0]
        self.client.force_login(self.admin)
        url = f'/manage/{self.program.url}/surveys/review'
        for method in [self.client.get, self.client.post]:
            response = method(url, {'teacher_id': teacher.id})
            self.assertEqual(response.context['teacher'], teacher)
            self.assertEqual(
                set(response.context['sections']),
                set(teacher.getTaughtSections(self.program)))


class TeacherSurveyReviewAccessTest(ProgramFrameworkTest):
    """Teachers can only see survey results for classes they teach."""

    def setUp(self):
        super().setUp(num_students=0)
        self.me, self.other = self.teachers[0], self.teachers[1]
        mine = set(self.me.getTaughtSections(self.program))
        self.my_sec = next(iter(mine))
        self.other_sec = next(sec for sec in self.other.getTaughtSections(self.program) if sec not in mine)
        survey = Survey.objects.create(name='Learn Survey', program=self.program, category='learn')
        qtype, _ = QuestionType.objects.get_or_create(name='Long Answer', defaults={'_param_names': 'Rows'})
        question = Question.objects.create(
            survey=survey, name='Comments?', question_type=qtype, per_class=True, seq=0)
        response = SurveyResponse.objects.create(survey=survey)
        Answer.objects.create(
            survey_response=response, question=question,
            content_type=ContentType.objects.get_for_model(ClassSection), object_id=self.other_sec.id,
            value='OTHER TEACHER FEEDBACK', value_type="<class 'str'>")
        self.url = f'/teach/{self.program.url}/survey/review'

    def get(self, user, data):
        self.client.force_login(user)
        with patch('esp.survey.views.render_to_latex', return_value=HttpResponse()):
            return self.client.get(self.url, data)

    def test_other_teachers_classes_are_refused(self):
        for data in [{'teacher_id': self.other.id},
                     {'classsection_id': self.other_sec.id},
                     {'classsubject_id': self.other_sec.parent_class_id}]:
            with self.subTest(data=data):
                response = self.get(self.me, data)
                self.assertNotContains(response, 'OTHER TEACHER FEEDBACK', status_code=500)
                self.assertContains(response, 'classes you teach', status_code=500)

    def test_own_classes_are_allowed(self):
        for data in [{}, {'teacher_id': self.me.id},
                     {'classsection_id': self.my_sec.id},
                     {'classsubject_id': self.my_sec.parent_class_id}]:
            with self.subTest(data=data):
                self.assertEqual(self.get(self.me, data).status_code, 200)

    def test_own_unapproved_classes_are_allowed(self):
        cls = self.my_sec.parent_class
        for status in [ClassStatus.DRAFT, ClassStatus.REJECTED, ClassStatus.CANCELLED]:
            for obj in [cls, self.my_sec]:
                obj.status = status
                obj.save()
            for data in [{'classsection_id': self.my_sec.id}, {'classsubject_id': cls.id}]:
                with self.subTest(status=status, data=data):
                    self.assertEqual(self.get(self.me, data).status_code, 200)


    def test_admin_can_view_any_class(self):
        response = self.get(self.admins[0], {'classsection_id': self.other_sec.id})
        self.assertContains(response, 'OTHER TEACHER FEEDBACK')


class SurveyOutputEscapingTest(TestCase):
    """Survey answers are written into spreadsheets and PostScript as text."""

    def setUp(self):
        super().setUp()
        _setup_roles()
        self.program = Program.objects.create(grade_min=7, grade_max=12)
        self.survey = Survey.objects.create(name='A Survey', program=self.program, category='learn')
        question_type = QuestionType.objects.create(name='Free', _param_names='')
        self.question = Question.objects.create(
            survey=self.survey, name='=HYPERLINK("x")', question_type=question_type, _param_values='', seq=1)
        response = SurveyResponse.objects.create(survey=self.survey)
        Answer.objects.create(survey_response=response, question=self.question,
                              value='=1+1', value_type="<class 'str'>")

    def test_xlsx_export_keeps_answers_starting_with_equals_as_text(self):
        import openpyxl
        from io import BytesIO
        from esp.survey.views import dump_survey_xlsx
        request = RequestFactory().get('/')
        response = dump_survey_xlsx(None, self.program, [self.survey], request, 'manage')
        ws = openpyxl.load_workbook(BytesIO(response.content)).worksheets[0]
        for cell in (ws.cell(row=1, column=3), ws.cell(row=2, column=3)):
            self.assertEqual(cell.data_type, 's')
        self.assertEqual(ws.cell(row=1, column=3).value, '=HYPERLINK("x")')
        self.assertEqual(ws.cell(row=2, column=3).value, '=1+1')

    def test_histogram_escapes_labels_for_postscript(self):
        from esp.survey.templatetags.survey import histogram
        written = {}

        def fake_gs(args):
            with open(args[-1]) as eps:
                written['eps'] = eps.read()
        with patch('esp.survey.templatetags.survey.subprocess.call', fake_gs):
            histogram([') 0 0 moveto (', 'Q&A', 'back\\slash'], 'format=tex')
        eps = written['eps']
        self.assertIn('(\\) 0 0 moveto \\() show', eps)
        self.assertIn('(Q&A) show', eps)
        self.assertIn('(back\\\\slash) show', eps)
        self.assertTrue(eps.lstrip().startswith('%!PS'))

    def test_histogram_keeps_options_with_special_characters(self):
        import json
        from django.template.loader import render_to_string
        question_type = QuestionType.objects.create(name='Checkboxes', _param_names='', is_countable=True)
        options = ['Q&A', "Don't know", 'Say "hi"', 'C++', '100%', 'Last']
        question = Question.objects.create(survey=self.survey, name='Pick some', question_type=question_type,
                                           _param_values='|'.join(options), seq=2)
        response = SurveyResponse.objects.create(survey=self.survey)
        Answer.objects.create(survey_response=response, question=question,
                              value=json.dumps(['Q&A', 'C++']), value_type="<class 'list'>")
        for template in ('survey/answers.html', 'survey/answers.tex'):
            with self.subTest(template=template):
                written = []

                def fake_gs(args):
                    with open(args[-1]) as eps:
                        written.append(eps.read())
                with patch('esp.survey.templatetags.survey.subprocess.call', fake_gs):
                    render_to_string(template, {
                        'q': {'question': question, 'answers': question.answer_set.all()},
                        'survey': self.survey, 'num_participants': 1, 'tl': 'manage'})
                labels = re.findall(r'^\((.*)\) show$', written[0], re.M)
                for option in options:
                    self.assertIn(option, labels)
                for cut_off in ('Q', 'Don', 'Say ', 'C  '):
                    self.assertNotIn(cut_off, labels)

    def test_histogram_keeps_no_image_when_ghostscript_fails(self):
        import os
        from django.conf import settings
        from esp.survey.templatetags import survey as survey_tags
        attempts = []

        def failing_gs(args):
            output = next(a for a in args if a.startswith('-sOutputFile=')).split('=', 1)[1]
            # Ghostscript dies after writing part of the image.
            with open(output, 'wb') as image:
                image.write(b'\x89PNG\r\n\x1a\npartial')
            attempts.append(output)
            return 1

        with patch('esp.survey.templatetags.survey.subprocess.call', failing_gs):
            markup = survey_tags.histogram(['Broken render', 'No'], 'format=html')

        self.assertEqual(len(attempts), 1)
        self.assertFalse(
            os.path.exists(attempts[0]),
            'a failed render left a partial image behind for the next request to serve')
        #   The markup still points at the image the page would have served, so
        #   check that path too: a renderer that installed a non-empty partial
        #   file would pass the temporary-path check above and fail this one.
        name = markup.split('/media/images/histograms/')[1].split('"')[0]
        self.assertFalse(
            os.path.exists(os.path.join(settings.MEDIA_ROOT, 'images', 'histograms', name)),
            'the failed render installed an image at the path the page serves')

    def test_histogram_retries_the_render_after_a_failure(self):
        from esp.survey.templatetags import survey as survey_tags
        attempts = []

        def failing_gs(args):
            attempts.append(args)
            return 1

        with patch('esp.survey.templatetags.survey.subprocess.call', failing_gs):
            survey_tags.histogram(['Retried render', 'No'], 'format=html')
            survey_tags.histogram(['Retried render', 'No'], 'format=html')

        self.assertEqual(len(attempts), 2)

    def test_histogram_moves_a_finished_image_into_place(self):
        import os
        from django.conf import settings
        from esp.survey.templatetags import survey as survey_tags
        written = []

        def working_gs(args):
            output = next(a for a in args if a.startswith('-sOutputFile=')).split('=', 1)[1]
            with open(output, 'wb') as image:
                image.write(b'\x89PNG\r\n\x1a\ncomplete')
            written.append(output)
            return 0

        with patch('esp.survey.templatetags.survey.subprocess.call', working_gs):
            markup = survey_tags.histogram(['Moved into place', 'No'], 'format=html')

        self.assertEqual(len(written), 1)
        self.assertFalse(os.path.exists(written[0]), 'the temporary image was left behind')
        name = markup.split('/media/images/histograms/')[1].split('"')[0]
        final = os.path.join(settings.MEDIA_ROOT, 'images', 'histograms', name)
        # The image is cached by path, so leave the directory as it was for the
        # other histogram tests, which would otherwise skip their own renders.
        self.addCleanup(lambda: os.path.exists(final) and os.remove(final))
        self.assertTrue(os.path.exists(final))
        #   An empty or half-written file would satisfy the existence check, so
        #   compare what the page would serve with what Ghostscript wrote.
        with open(final, 'rb') as image:
            self.assertEqual(image.read(), b'\x89PNG\r\n\x1a\ncomplete')
        #   The web server may run as a different user than the site.
        self.assertEqual(os.stat(final).st_mode & 0o777, 0o644)

    def test_results_redraw_a_chart_after_a_failure(self):
        import os
        from django.conf import settings
        from django.template import Context, Template
        question_type, _ = QuestionType.objects.get_or_create(name='Yes-No Response', defaults={'_param_names': ''})
        question_type.is_countable = True
        question_type.save()
        section = ClassSection.objects.create(parent_class=ClassSubject.objects.create(
            title='Charted', category=ClassCategories.objects.create(category='Charted', symbol='C'),
            grade_min=7, grade_max=12, parent_program=self.program))
        for per_class, target in ((False, self.program), (True, section)):
            question = Question.objects.create(
                survey=self.survey, name='Was it fun?', question_type=question_type, _param_values='',
                per_class=per_class, seq=3)
            #   Different answers give each question its own chart.
            for answer in ['Yes', 'No'] if per_class else ['Yes']:
                Answer.objects.create(
                    survey_response=SurveyResponse.objects.create(survey=self.survey), question=question,
                    content_type=ContentType.objects.get_for_model(target), object_id=target.id,
                    value=answer, value_type="<class 'str'>")
        statuses = []

        def fake_gs(args):
            output = next(a for a in args if a.startswith('-sOutputFile=')).split('=', 1)[1]
            with open(output, 'wb') as image:
                image.write(b'image')
            return statuses.pop(0)

        for tag in ('render_responses_for_program survey', 'render_responses_for_program_pdf survey',
                    'render_responses_for_section section survey "manage"',
                    'render_responses_for_section_pdf section survey'):
            with self.subTest(tag=tag), patch('esp.survey.templatetags.survey.subprocess.call', fake_gs):
                page = Template('{% load survey %}{% ' + tag + ' %}')
                context = {'survey': self.survey, 'section': section}
                statuses[:] = [1, 0]
                failed = page.render(Context(context))
                chart = re.search(r'(?:/media/|\{)([^\s{}"]*[0-9a-f]{64}\.png)', failed).group(1)
                path = os.path.join(settings.MEDIA_ROOT, chart)
                self.addCleanup(lambda path=path: os.path.exists(path) and os.remove(path))
                self.assertFalse(os.path.exists(path))
                page.render(Context(context))
                self.assertEqual(statuses, [], 'the second request did not try the chart again')
                self.assertTrue(os.path.exists(path))
                #   Once the chart is drawn, the output is served from the cache.
                with self.assertNumQueries(0):
                    page.render(Context(context))

    def test_histogram_image_name_changes_with_template(self):
        from io import BytesIO
        from esp.survey.templatetags import survey as survey_tags
        real_open = survey_tags.open

        def edited_template_open(path, mode='r', *args, **kwargs):
            if path.endswith('histogram_base.eps') and mode == 'rb':
                with real_open(path, mode) as template_handle:
                    return BytesIO(template_handle.read() + b'% edited\n')
            return real_open(path, mode, *args, **kwargs)
        with patch('esp.survey.templatetags.survey.subprocess.call'):
            before = survey_tags.histogram(['Yes', 'No'], 'format=html')
            with patch('esp.survey.templatetags.survey.open', edited_template_open):
                after = survey_tags.histogram(['Yes', 'No'], 'format=html')
            again = survey_tags.histogram(['Yes', 'No'], 'format=html')
        self.assertNotEqual(before, after)
        self.assertEqual(before, again)
