"""
Tests for LunchConstraintGenerator (esp/program/controllers/lunch_constraints.py).

The generator creates a lunch class with one section per lunch timeslot on each
day, and a ScheduleConstraint per day requiring students to choose one of them.
"""

import datetime
import itertools
from types import SimpleNamespace
from unittest.mock import MagicMock

from django.test import SimpleTestCase

from esp.cal.models import Event, EventType
from esp.program.class_status import ClassStatus
from esp.program.controllers.lunch_constraints import LunchConstraintGenerator
from esp.program.models import BooleanExpression, BooleanToken, ClassCategories, ClassSection, ClassSubject, ScheduleConstraint
from esp.tests.factories import make_program
from esp.tests.util import CacheFlushTestCase


def fake_timeslot(day, hour, timeslot_id):
    return SimpleNamespace(id=timeslot_id, start=datetime.datetime.combine(day, datetime.time(hour)))


def make_generator(timeslots, lunch_timeslots=None, **kwargs):
    """ Build a generator over a mock program; getTimeSlots() is chronological, as in Program. """
    program = MagicMock()
    program.getTimeSlots.return_value = timeslots
    return LunchConstraintGenerator(program, lunch_timeslots, **kwargs)


class LunchConstraintGeneratorInitTest(SimpleTestCase):
    day = datetime.date(2222, 7, 7)

    def test_defaults(self):
        generator = make_generator([])

        self.assertEqual(generator.lunch_timeslots, [])
        self.assertTrue(generator.generate_constraints)
        self.assertTrue(generator.include_conditions)
        self.assertFalse(generator.enforce)
        self.assertFalse(generator.autocorrect)
        self.assertEqual(generator.undeleted_sections, [])

    def test_groups_timeslots_around_lunch(self):
        morning, lunch1, lunch2, afternoon = [fake_timeslot(self.day, h, i) for i, h in enumerate([9, 11, 12, 14])]

        generator = make_generator([morning, lunch1, lunch2, afternoon], [lunch1, lunch2])

        self.assertEqual(generator.days, {self.day: {'before': [morning], 'lunch': [lunch1, lunch2], 'after': [afternoon]}})

    def test_lunch_timeslots_follow_program_order(self):
        # The order of the lunch_timeslots argument doesn't matter
        lunch1, lunch2 = fake_timeslot(self.day, 11, 1), fake_timeslot(self.day, 12, 2)

        generator = make_generator([lunch1, lunch2], [lunch2, lunch1])

        self.assertEqual(generator.days[self.day]['lunch'], [lunch1, lunch2])

    def test_each_day_starts_before_lunch(self):
        next_day = self.day + datetime.timedelta(days=1)
        lunch = fake_timeslot(self.day, 12, 1)
        evening = fake_timeslot(self.day, 18, 2)
        next_morning = fake_timeslot(next_day, 9, 3)

        generator = make_generator([lunch, evening, next_morning], [lunch])

        self.assertEqual(generator.days[self.day]['after'], [evening])
        self.assertEqual(generator.days[next_day], {'before': [next_morning], 'lunch': [], 'after': []})


class ApplyBinaryOpToListTest(SimpleTestCase):

    class TokenList:
        """ Stands in for BooleanExpression, keeping its tokens in memory. """
        def __init__(self):
            self.stack = []

        def add_token(self, token):
            self.stack.append(BooleanToken(text=token) if isinstance(token, str) else token)

    def setUp(self):
        self.generator = make_generator([])

    def test_empty_list_adds_nothing(self):
        expression = self.TokenList()

        result = self.generator.apply_binary_op_to_list(expression, 'OR', '0', [])

        self.assertIs(result, expression)
        self.assertEqual(expression.stack, [])

    def test_matches_truth_table(self):
        for operator_text, identity_value, reduce_func in [('OR', '0', any), ('AND', '1', all)]:
            for values in itertools.chain.from_iterable(itertools.product([False, True], repeat=n) for n in range(1, 6)):
                with self.subTest(operator=operator_text, values=values):
                    expression = self.TokenList()
                    tokens = [BooleanToken(text='1' if v else '0') for v in values]

                    self.generator.apply_binary_op_to_list(expression, operator_text, identity_value, tokens)
                    value, remaining = BooleanToken.evaluate(expression.stack)

                    self.assertEqual(value, reduce_func(values))
                    self.assertEqual(remaining, [])


class LunchConstraintGeneratorDBTest(CacheFlushTestCase):

    def setUp(self):
        super().setUp()
        self.program = make_program(num_timeslots=4)
        self.timeslots = list(self.program.getTimeSlots())
        self.day = self.timeslots[0].start.date()
        self.other_category = ClassCategories.objects.create(category='Other', symbol='O')

    def generate(self, lunch_timeslots, **kwargs):
        generator = LunchConstraintGenerator(self.program, lunch_timeslots, **kwargs)
        generator.generate_all_constraints()
        return generator

    def lunch_subjects(self):
        return ClassSubject.objects.filter(parent_program=self.program, category__is_lunch=True)

    def lunch_sections(self):
        return ClassSection.objects.filter(parent_class__parent_program=self.program, parent_class__category__is_lunch=True)

    def add_day(self, days_later):
        """ Copy the program's first day of timeslots onto a later day. """
        event_type = EventType.get_from_desc('Class Time Block')
        offset = datetime.timedelta(days=days_later)
        for ts in self.timeslots:
            Event.objects.create(program=self.program, event_type=event_type, start=ts.start + offset, end=ts.end + offset,
                                 short_description=ts.short_description, description=ts.description)
        return [ts for ts in self.program.getTimeSlots() if ts.start.date() == self.day + offset]

    def satisfied(self, schedule):
        """ Whether the program's only constraint accepts a {timeslot: section} schedule. """
        schedule_map = {ts.id: [] for ts in self.program.getTimeSlots()}
        for ts, section in schedule.items():
            schedule_map[ts.id].append(section)
        return ScheduleConstraint.objects.get(program=self.program).evaluate(SimpleNamespace(map=schedule_map))

    def test_creates_lunch_class_and_sections(self):
        lunch_timeslots = self.timeslots[1:3]

        self.generate(lunch_timeslots)

        subject = self.lunch_subjects().get()
        self.assertEqual(subject.title, 'Lunch Period')
        self.assertEqual(subject.status, ClassStatus.ACCEPTED)
        self.assertEqual(subject.message_for_directors, self.day.isoformat())
        self.assertEqual(subject.class_size_max, self.program.program_size_max)
        self.assertAlmostEqual(float(subject.duration), 50 / 60, places=2)
        self.assertIn(subject.category, self.program.class_categories.all())
        self.assertEqual(sorted(sec.meeting_times.get().id for sec in subject.get_sections()), [ts.id for ts in lunch_timeslots])
        self.assertTrue(all(sec.status == ClassStatus.ACCEPTED for sec in subject.get_sections()))

    def test_creates_lunch_category_if_missing(self):
        ClassCategories.objects.filter(is_lunch=True).delete()

        self.generate([self.timeslots[1]])

        category = ClassCategories.objects.get(is_lunch=True)
        self.assertIn(category, self.program.class_categories.all())

    def test_class_size_falls_back_without_program_max(self):
        self.program.program_size_max = None
        self.program.save()

        self.generate([self.timeslots[1]])

        self.assertEqual(self.lunch_subjects().get().class_size_max, 10**6)

    def test_constraint_settings(self):
        for enforce, autocorrect in [(False, False), (True, False), (True, True)]:
            with self.subTest(enforce=enforce, autocorrect=autocorrect):
                self.generate([self.timeslots[1]], enforce=enforce, autocorrect=autocorrect)

                constraint = ScheduleConstraint.objects.get(program=self.program)
                self.assertEqual((constraint.enforce, constraint.autocorrect), (enforce, autocorrect))
                self.assertEqual(constraint.requirement.label, f'choose a lunch period on {self.day.strftime("%A")}')
                self.assertEqual(constraint.condition.label, f'{self.program.niceName()} lunch constraint check for {self.day.isoformat()}')

    def test_lunch_required_between_classes(self):
        morning, lunch_ts, afternoon = self.timeslots[0], self.timeslots[1], self.timeslots[2]
        self.generate([lunch_ts])
        lunch = self.lunch_sections().get()
        other = SimpleNamespace(category=self.other_category)

        self.assertFalse(self.satisfied({morning: other, afternoon: other}))
        self.assertFalse(self.satisfied({morning: other, lunch_ts: other, afternoon: other}))
        self.assertTrue(self.satisfied({morning: other, lunch_ts: lunch, afternoon: other}))
        # Students without classes on both sides of lunch don't need one
        self.assertTrue(self.satisfied({morning: other}))
        self.assertTrue(self.satisfied({afternoon: other}))
        self.assertTrue(self.satisfied({}))

    def test_any_lunch_period_satisfies(self):
        morning, lunch1, lunch2, afternoon = self.timeslots
        self.generate([lunch1, lunch2])
        sections = {sec.meeting_times.get(): sec for sec in self.lunch_sections()}
        other = SimpleNamespace(category=self.other_category)

        self.assertTrue(self.satisfied({morning: other, lunch1: sections[lunch1], afternoon: other}))
        self.assertTrue(self.satisfied({morning: other, lunch2: sections[lunch2], afternoon: other}))
        self.assertFalse(self.satisfied({morning: other, lunch1: other, lunch2: other, afternoon: other}))

    def test_no_requirement_when_lunch_is_first_timeslot(self):
        self.generate([self.timeslots[0]])
        other = SimpleNamespace(category=self.other_category)

        self.assertTrue(self.satisfied({ts: other for ts in self.timeslots[1:]}))

    def test_lunch_always_required_without_conditions(self):
        lunch_ts = self.timeslots[1]
        self.generate([lunch_ts], include_conditions=False)

        self.assertFalse(self.satisfied({}))
        self.assertTrue(self.satisfied({lunch_ts: self.lunch_sections().get()}))

    def test_one_lunch_class_and_constraint_per_day(self):
        second_day = self.add_day(1)
        self.add_day(2)  # no lunch on the third day

        self.generate([self.timeslots[1], second_day[1]])

        days = [self.day.isoformat(), second_day[1].start.date().isoformat()]
        self.assertEqual(sorted(self.lunch_subjects().values_list('message_for_directors', flat=True)), days)
        for subject in self.lunch_subjects():
            self.assertEqual(subject.get_sections()[0].meeting_times.get().start.date().isoformat(), subject.message_for_directors)
        self.assertEqual(ScheduleConstraint.objects.filter(program=self.program).count(), 2)

    def test_does_not_generate_constraints_when_disabled(self):
        self.generate([self.timeslots[1]], generate_constraints=False)

        self.assertEqual(self.lunch_sections().count(), 1)
        self.assertFalse(ScheduleConstraint.objects.filter(program=self.program).exists())

    def test_rerunning_does_not_duplicate(self):
        self.generate([self.timeslots[1]])
        subject_id = self.lunch_subjects().get().id
        num_expressions = BooleanExpression.objects.count()

        self.generate([self.timeslots[1]])

        self.assertEqual(self.lunch_subjects().get().id, subject_id)
        self.assertEqual(self.lunch_sections().count(), 1)
        self.assertEqual(ScheduleConstraint.objects.filter(program=self.program).count(), 1)
        self.assertEqual(BooleanExpression.objects.count(), num_expressions)

    def test_moving_lunch_replaces_section(self):
        self.generate([self.timeslots[1]])

        self.generate([self.timeslots[2]])

        self.assertEqual(self.lunch_subjects().count(), 1)
        self.assertEqual(self.lunch_sections().get().meeting_times.get().id, self.timeslots[2].id)

    def test_removing_all_lunch_timeslots_clears_lunch(self):
        self.generate([self.timeslots[1]])

        generator = self.generate([])

        self.assertFalse(self.lunch_subjects().exists())
        self.assertFalse(ScheduleConstraint.objects.filter(program=self.program).exists())
        self.assertEqual(generator.undeleted_sections, [])
