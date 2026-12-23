"""
Tests that deleting a linked record works in a server process whose response
model is out of date because another process changed the table (#6341).
"""

from django.db import connection

from esp.customforms.DynamicModel import DynamicModelHandler
from esp.customforms.models import Form, Field, Page, Section
from esp.program.models import Program
from esp.users.models import ESPUser
from esp.tests.util import CacheFlushTestCase as TestCase


class StaleResponseModelDeleteTest(TestCase):

    def setUp(self):
        super().setUp()
        self.user = ESPUser.objects.create(username='stale_model_user')
        self.program = Program.objects.create(
            url='Stale/2026', name='Stale 2026', grade_min=7, grade_max=12)
        self.form = Form.objects.create(
            title='Stale Model Form', description='', created_by=self.user,
            link_type='Program', link_id=-1, anonymous=False, perms='',
            success_message='OK', success_url='/')
        page = Page.objects.create(form=self.form, seq=0)
        section = Section.objects.create(page=page, title='', seq=0)
        Field.objects.create(form=self.form, section=section,
                             field_type='textField', seq=0, label='Q1',
                             required=False)
        DynamicModelHandler(self.form).createTable()
        # Register the model, as a process does when it first uses the form
        self.model = DynamicModelHandler(self.form).createDynModel()

    def tearDown(self):
        try:
            DynamicModelHandler(self.form).purgeDynModel()
        finally:
            super().tearDown()

    def _alter_table_elsewhere(self, sql):
        """
        Changes the table without rebuilding this process's model, which is
        what a schema change made by another process looks like from here.
        """
        with connection.cursor() as cursor:
            # Run deferred foreign key checks, or ALTER TABLE refuses to run
            cursor.execute('SET CONSTRAINTS ALL IMMEDIATE')
            cursor.execute(sql.format(
                table=connection.ops.quote_name(self.model._meta.db_table)))

    def test_delete_program_clears_link(self):
        row = self.model.objects.create(user=self.user, link_Program=self.program)
        self.program.delete()
        row.refresh_from_db()
        self.assertIsNone(row.link_Program_id)

    def test_delete_program_after_link_column_dropped(self):
        self._alter_table_elsewhere('ALTER TABLE {table} DROP COLUMN "link_Program_id"')
        pk = self.program.pk
        self.program.delete()
        self.assertFalse(Program.objects.filter(pk=pk).exists())

    def test_delete_user_after_user_column_dropped(self):
        user = ESPUser.objects.create(username='stale_model_other')
        self._alter_table_elsewhere('ALTER TABLE {table} DROP COLUMN "user_id"')
        pk = user.pk
        user.delete()
        self.assertFalse(ESPUser.objects.filter(pk=pk).exists())

    def test_delete_program_after_table_dropped(self):
        self._alter_table_elsewhere('DROP TABLE {table}')
        pk = self.program.pk
        self.program.delete()
        self.assertFalse(Program.objects.filter(pk=pk).exists())
