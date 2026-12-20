"""
Order of the teacher registration modules: Teacher Availability comes before
Teacher Class Registration, and Teacher Class Previewing after it, so that
"Manage Your Classes" shows first on the teacher registration main page.
"""
import importlib

from django.apps import apps

from esp.program.models import ProgramModule
from esp.program.modules.base import ProgramModuleObj
from esp.program.modules.checklist import get_checklist_context
from esp.program.tests import ProgramFrameworkTest

migration = importlib.import_module('esp.program.modules.migrations.0059_teacher_preview_after_class_reg')


class TeacherModuleOrderTest(ProgramFrameworkTest):
    def setUp(self, *args, **kwargs):
        super().setUp(*args, **kwargs)
        self.add_user_profiles()
        self.teacher = self.teachers[0]

    def pmo(self, handler):
        pm = ProgramModule.objects.get(handler=handler, module_type='teach')
        return ProgramModuleObj.getFromProgModule(self.program, pm)

    def seqs(self):
        return {handler: ProgramModuleObj.objects.get(pk=self.pmo(handler).pk).seq
                for handler in ('TeacherRegProfileModule', 'AvailabilityModule',
                                'TeacherClassRegModule', 'TeacherPreviewModule')}

    def set_seqs(self, **seqs):
        for handler, seq in seqs.items():
            ProgramModuleObj.objects.filter(pk=self.pmo(handler).pk).update(seq=seq)

    def test_default_order(self):
        seqs = self.seqs()
        self.assertLess(seqs['TeacherRegProfileModule'], seqs['AvailabilityModule'])
        self.assertLess(seqs['AvailabilityModule'], seqs['TeacherClassRegModule'])
        self.assertLess(seqs['TeacherClassRegModule'], seqs['TeacherPreviewModule'])

    def set_forced(self, forced):
        scrmi = self.program.studentclassregmoduleinfo
        scrmi.force_show_required_modules = forced
        scrmi.save()

    def test_main_page_lists_manage_classes_first(self):
        self.set_forced(False)
        self.assertTrue(self.client.login(username=self.teacher.username, password='password'))
        content = self.client.get('%steacherreg' % self.program.get_teach_url()).content.decode()
        self.assertLess(content.index('Manage Your Classes'), content.index('Classes Already Registered'))

    def test_main_page_order_when_forcing_required_modules(self):
        # The main page lists the checklist's modules; with required modules forced first,
        # class registration (optional) must still come before class previewing.
        self.set_forced(True)
        handlers = [type(m).__name__ for m in
                    get_checklist_context(self.teacher, self.program, 'teach')['modules']]
        self.assertLess(handlers.index('TeacherClassRegModule'), handlers.index('TeacherPreviewModule'))
        self.assertLess(handlers.index('AvailabilityModule'), handlers.index('TeacherClassRegModule'))

    def test_migration_moves_preview_after_class_reg(self):
        self.set_seqs(TeacherRegProfileModule=0, AvailabilityModule=1,
                      TeacherClassRegModule=10, TeacherPreviewModule=-10)
        migration.order_teacher_modules(apps, None)
        self.assertEqual(self.seqs(), {'TeacherRegProfileModule': 0, 'AvailabilityModule': 1,
                                       'TeacherClassRegModule': 10, 'TeacherPreviewModule': 20})

    def test_migration_moves_availability_before_class_reg(self):
        self.set_seqs(TeacherRegProfileModule=0, AvailabilityModule=40,
                      TeacherClassRegModule=30, TeacherPreviewModule=-10)
        migration.order_teacher_modules(apps, None)
        self.assertEqual(self.seqs(), {'TeacherRegProfileModule': 0, 'AvailabilityModule': 29,
                                       'TeacherClassRegModule': 30, 'TeacherPreviewModule': 40})

    def test_migration_keeps_availability_after_profile(self):
        self.set_seqs(TeacherRegProfileModule=0, AvailabilityModule=1,
                      TeacherClassRegModule=1, TeacherPreviewModule=-10)
        migration.order_teacher_modules(apps, None)
        self.assertEqual(self.seqs(), {'TeacherRegProfileModule': 0, 'AvailabilityModule': 1,
                                       'TeacherClassRegModule': 2, 'TeacherPreviewModule': 20})

    def test_migration_handles_class_reg_row_created_later(self):
        """Class registration enabled without its per-program row yet: the row created
        after the migration still comes before previewing."""
        self.set_seqs(TeacherPreviewModule=-10)
        ProgramModuleObj.objects.filter(program=self.program, module__handler='TeacherClassRegModule').delete()
        migration.order_teacher_modules(apps, None)
        seqs = self.seqs()  # recreates the class registration row at its default seq
        self.assertLess(seqs['TeacherClassRegModule'], seqs['TeacherPreviewModule'])

    def test_migration_leaves_correct_order_alone(self):
        self.set_seqs(TeacherRegProfileModule=0, AvailabilityModule=5,
                      TeacherClassRegModule=30, TeacherPreviewModule=50)
        migration.order_teacher_modules(apps, None)
        self.assertEqual(self.seqs(), {'TeacherRegProfileModule': 0, 'AvailabilityModule': 5,
                                       'TeacherClassRegModule': 30, 'TeacherPreviewModule': 50})
