# -*- coding: utf-8 -*-

from importlib import import_module

from django.db import migrations

migration_0005 = import_module('esp.survey.migrations.0005_answer_migration')


def repair_answers(apps, schema_editor):
    """An earlier version of migration 0005 stripped the '+' from Python 2
    pickled answers but left the pickle text as a plain string. Convert those."""
    Answer = apps.get_model('survey', 'Answer')
    # A protocol 0 pickle always ends with '.' and has a newline before it.
    stripped = Answer.objects.filter(value_type=migration_0005.LEGACY_TYPE,
                                     value__endswith='.', value__contains='\n')
    for answer in stripped.iterator():
        if migration_0005.convert_legacy_pickle(answer, answer.value):
            answer.save(update_fields=['value', 'value_type'])


class Migration(migrations.Migration):

    dependencies = [
        ('survey', '0005_answer_migration'),
    ]

    operations = [
        migrations.RunPython(repair_answers, migrations.RunPython.noop),
    ]
