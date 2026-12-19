"""Tests for TeacherClassRegModule.teachers() and dashboard teacher/mod stats.

Verifies that computing full / nearly-full teacher sets does not materialise
the full class catalog, and that dashboard stats (teacher_nums + mod_nums)
compute teacher class-fullness at most once per request.
"""

from unittest.mock import patch

from esp.program.class_status import ClassStatus
from esp.program.models import ClassSection, ClassSubject
from esp.program.modules.handlers.jsondatamodule import JSONDataModule
from esp.program.modules.handlers.teacherclassregmodule import TeacherClassRegModule
from esp.program.tests import ProgramFrameworkTest


class TeacherNumsCatalogWalkTest(ProgramFrameworkTest):
    """Dashboard teacher_nums and mod_nums must not walk the catalog repeatedly."""

    def setUp(self):
        super().setUp(num_students=4, num_teachers=3, classes_per_teacher=1,
                      sections_per_class=1)
        self.classes = list(
            ClassSubject.objects.filter(parent_program=self.program).order_by('id')
        )
        for cls in self.classes:
            cls.status = ClassStatus.ACCEPTED
            cls.save()
            for sec in cls.sections.all():
                sec.status = ClassStatus.ACCEPTED
                sec.max_class_capacity = 4
                sec.save()
                if not sec.meeting_times.exists():
                    sec.meeting_times.add(self.timeslots[0])

    def test_teacher_nums_and_mod_nums_do_not_call_catalog(self):
        """teacher_nums() and mod_nums() must not call ClassSubject.objects.catalog(),
        and TeacherClassRegModule.teachers() must be invoked at most once across both."""
        orig_teachers = TeacherClassRegModule.teachers
        tcr_call_count = 0

        def tracked_teachers(mod_self, *args, **kwargs):
            nonlocal tcr_call_count
            tcr_call_count += 1
            return orig_teachers(mod_self, *args, **kwargs)

        with patch.object(
            ClassSubject.objects, 'catalog', wraps=ClassSubject.objects.catalog
        ) as mock_catalog, patch.object(
            TeacherClassRegModule, 'teachers', tracked_teachers
        ):
            JSONDataModule.teacher_nums(self.program, use_cache=False)
            JSONDataModule.mod_nums(self.program, use_cache=False)

        self.assertEqual(
            mock_catalog.call_count, 0,
            "teacher_nums/mod_nums should not materialise ClassSubject.objects.catalog()",
        )
        self.assertEqual(
            tcr_call_count, 1,
            "TeacherClassRegModule.teachers() should be called at most once across teacher_nums and mod_nums",
        )

    def test_full_and_nearly_full_match_model_methods(self):
        """_get_full_and_nearly_full_class_ids() must match isFull() and is_nearly_full()."""
        # Class 0: full (4 / 4 enrolled)
        sec0 = self.classes[0].sections.first()
        ClassSection.objects.filter(pk=sec0.pk).update(enrolled_students=4)

        # Class 1: nearly full (4 > 0.75 * 5 -> enrolled 4, cap 5)
        sec1 = self.classes[1].sections.first()
        sec1.max_class_capacity = 5
        sec1.save()
        ClassSection.objects.filter(pk=sec1.pk).update(enrolled_students=4)

        # Class 2: not nearly full, not full (1 / 4 enrolled)
        sec2 = self.classes[2].sections.first()
        ClassSection.objects.filter(pk=sec2.pk).update(enrolled_students=1)

        tcr = self.program.getModule('TeacherClassRegModule')
        nearly_full_ids, full_ids = tcr._get_full_and_nearly_full_class_ids()

        catalog = ClassSubject.objects.catalog(self.program, use_cache=False)
        capacity_factor = ClassSubject.get_capacity_factor()
        expected_nearly_full = {c.id for c in catalog if c.is_nearly_full(capacity_factor)}
        expected_full = {c.id for c in catalog if c.isFull()}

        self.assertEqual(nearly_full_ids, expected_nearly_full)
        self.assertEqual(full_ids, expected_full)
        self.assertIn(self.classes[0].id, full_ids)
        self.assertIn(self.classes[0].id, nearly_full_ids)
        self.assertNotIn(self.classes[1].id, full_ids)
        self.assertIn(self.classes[1].id, nearly_full_ids)
        self.assertNotIn(self.classes[2].id, full_ids)
        self.assertNotIn(self.classes[2].id, nearly_full_ids)

    def test_unscheduled_and_zero_capacity_edge_cases(self):
        """Unscheduled sections count as full; scheduled 0/0 sections do not."""
        # Class 0: unscheduled (0 meeting_times) -> full
        sec0 = self.classes[0].sections.first()
        sec0.meeting_times.clear()

        # Class 1: scheduled, capacity=0, enrolled=0 -> not full
        sec1 = self.classes[1].sections.first()
        sec1.max_class_capacity = 0
        sec1.save()
        ClassSection.objects.filter(pk=sec1.pk).update(enrolled_students=0)

        # Class 2: rejected -> excluded
        self.classes[2].status = ClassStatus.REJECTED
        self.classes[2].save()

        tcr = self.program.getModule('TeacherClassRegModule')
        nearly_full_ids, full_ids = tcr._get_full_and_nearly_full_class_ids()

        self.assertIn(self.classes[0].id, full_ids)
        self.assertNotIn(self.classes[1].id, full_ids)
        self.assertNotIn(self.classes[2].id, full_ids)
        self.assertNotIn(self.classes[2].id, nearly_full_ids)
