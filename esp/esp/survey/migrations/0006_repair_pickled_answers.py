# -*- coding: utf-8 -*-

import json
from importlib import import_module

from django.db import migrations

migration_0005 = import_module('esp.survey.migrations.0005_answer_migration')


def repair_answers(apps, schema_editor):
    """An earlier version of migration 0005 stripped the '+' from Python 2
    pickled answers but left the pickle text as a plain string. Convert those."""
    Answer = apps.get_model('survey', 'Answer')
    # The old code only pickled the list a checkbox question gives when several
    # boxes are checked, so only those answers can hold pickle text; free text
    # elsewhere that happens to parse as a pickle is left alone.
    stripped = Answer.objects.filter(value_type=migration_0005.LEGACY_TYPE, value__endswith='.',
                                     question__question_type__name__iexact='checkboxes')
    for answer in stripped.iterator():
        value = migration_0005.unpickle_legacy(answer.value)
        if isinstance(value, list):
            answer.value_type = migration_0005.LIST_TYPE
            answer.value = json.dumps(value)
            answer.save(update_fields=['value', 'value_type'])


class Migration(migrations.Migration):

    dependencies = [
        ('survey', '0005_answer_migration'),
    ]

    operations = [
        migrations.RunPython(repair_answers, migrations.RunPython.noop),
    ]
