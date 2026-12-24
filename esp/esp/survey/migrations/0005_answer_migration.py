# -*- coding: utf-8 -*-

import io
import json
import pickle

from django.db import migrations
from django.db.models import Q

LIST_TYPE = "<class 'list'>"
STR_TYPE = "<class 'str'>"
# Answers saved since Python 3 have value_type "<class 'str'>" etc.; only
# answers from before migration 0004 have the default 'str'. Converted answers
# get the modern type, so migration 0006 can tell them from ones an earlier
# version of this migration left behind.
LEGACY_TYPE = 'str'
NOT_A_PICKLE = object()


class _NoGlobalsUnpickler(pickle.Unpickler):
    """Refuses to load any class or function, so an answer can't run code when
    unpickled; the Python 2 answers only hold lists and strings."""
    def find_class(self, module, name):
        raise pickle.UnpicklingError("global '%s.%s' is not allowed" % (module, name))


def _decode(item):
    """Python 2 byte strings come back as bytes: decode each one on its own,
    as UTF-8 or else Latin-1."""
    if isinstance(item, bytes):
        try:
            return item.decode('utf-8')
        except UnicodeDecodeError:
            return item.decode('latin-1')
    return item


def unpickle_legacy(text):
    """Load the Python 2 (protocol 0) pickle text an old answer was stored as,
    or return NOT_A_PICKLE if the text isn't one."""
    try:
        data = text.encode('latin-1')
    except UnicodeEncodeError:
        return NOT_A_PICKLE
    try:
        value = _NoGlobalsUnpickler(io.BytesIO(data), encoding='bytes').load()
    except Exception:
        return NOT_A_PICKLE
    if isinstance(value, (list, tuple)):
        return [_decode(item) for item in value]
    return _decode(value)


def is_list_of_strings(value):
    """Whether value is a list of strings, as checkbox answers were."""
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def convert_legacy_pickle(answer, text):
    """Store a Python 2 pickled answer the way Answer.answer does now. Returns
    whether it was one; strings were never pickled, so those are left alone,
    as is any list that isn't a list of strings."""
    value = unpickle_legacy(text)
    if value is NOT_A_PICKLE or isinstance(value, str):
        return False
    if isinstance(value, list):
        if not is_list_of_strings(value):
            return False
        answer.value_type = LIST_TYPE
        answer.value = json.dumps(value)
    else:
        answer.value_type = STR_TYPE
        answer.value = '' if value is None else str(value)
    return True


def migrate_answers(apps, schema_editor):
    """Convert answers saved by the Python 2 code: ':' + text for strings, and
    '+' + a pickle for anything else (such as the options picked in a checkbox
    question)."""
    Answer = apps.get_model('survey', 'Answer')
    legacy = Answer.objects.filter(value_type=LEGACY_TYPE).filter(Q(value__startswith=':') | Q(value__startswith='+'))
    for answer in legacy.iterator():
        val = answer.value
        if val.startswith(':'):
            answer.value = val[1:]
            answer.value_type = STR_TYPE
            answer.save(update_fields=['value', 'value_type'])
        elif convert_legacy_pickle(answer, val[1:]):
            answer.save(update_fields=['value', 'value_type'])


class Migration(migrations.Migration):

    dependencies = [
        ('survey', '0004_answer_value_type'),
    ]

    operations = [
        migrations.RunPython(migrate_answers, migrations.RunPython.noop),
    ]
