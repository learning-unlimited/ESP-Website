# -*- coding: utf-8 -*-

import json
from importlib import import_module

from django.db import migrations
from django.db.models import Q

migration_0005 = import_module('esp.survey.migrations.0005_answer_migration')


def repair_answers(apps, schema_editor):
    """An earlier version of migration 0005 stripped the '+' from Python 2
    pickled answers but left the pickle text as a plain string. Convert those.
    The current 0005 gives every answer it converts the modern value_type, so
    this only finds answers that earlier version left behind."""
    Answer = apps.get_model('survey', 'Answer')
    # The old code only pickled the list a checkbox input gives when several
    # boxes are checked (Checkboxes and Favorite Class questions), so only
    # those answers can hold pickle text; free text elsewhere that happens to
    # parse as a pickle is left alone.
    stripped = Answer.objects.filter(
        Q(question__question_type__name__iexact='checkboxes') | Q(question__question_type__name__iexact='favorite class'),
        value_type=migration_0005.LEGACY_TYPE, value__endswith='.').select_related('question')
    for answer in stripped.iterator():
        # One checked box was saved as its label, so an answer that is exactly one
        # of the question's options is a label even if it parses as a pickle
        if answer.value in answer.question._param_values.strip().split('|'):
            continue
        value = migration_0005.unpickle_legacy(answer.value)
        # A pickled answer always had two or more checked boxes (one was saved as
        # plain text), so a shorter list is a label that happens to parse as one
        if migration_0005.is_list_of_strings(value) and len(value) >= 2:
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
