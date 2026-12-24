import ast
import importlib
import json
import os
import re
from unittest.mock import patch

from django import forms
from django.apps import apps
from django.core.exceptions import ValidationError
from django.http import HttpResponse, StreamingHttpResponse
from django.test import RequestFactory, SimpleTestCase, TestCase
from django.contrib.auth.models import User
from esp.middleware.settingsbanner import PLACEHOLDER, SettingsBannerMiddleware, get_settings_used
from esp.middleware.threadlocalrequest import ThreadLocals, clear_current_request
from esp.tagdict import (
    all_global_tags,
    all_program_tags,
    initial_choices,
    join_choices,
    is_visible,
    preserve_current_choice,
    validate_page_url,
    DEFAULT_DIFFICULTY_CHOICES,
    DifficultyChoicesField,
    JSONValidatedCharField,
    MonthDayWidget,
    MultilineCharField,
)
from esp.tagdict.models import Tag
from esp.utils.widgets import bootstrap_icons
from esp.tagdict.validators import (
    ALL_HIDE_FIELDS_TAG_KEYS,
    get_valid_field_names_for_tag,
    validate_hide_fields_value,
)
from esp.program.modules.forms.admincore import StudentRegSettingsForm, TeacherRegSettingsForm
from esp.program.modules.program_settings import ClassRegModuleInfo, StudentClassRegModuleInfo
from esp.program.tests import ProgramFrameworkTest
from esp.users.models import AnonymousESPUser, Permission

# Make test-only tags not raise warnings
all_global_tags['test'] = {
    'is_boolean': False,
    'help_text': '',
    'default': None,
    'category': 'manage',
    'is_setting': True,
}
all_program_tags['test'] = {
    'is_boolean': False,
    'help_text': '',
    'default': None,
    'category': 'manage',
    'is_setting': True,
}
all_global_tags['test_bool'] = {
    'is_boolean': True,
    'help_text': '',
    'default': False,
    'category': 'manage',
    'is_setting': True,
}
all_program_tags['test_bool'] = {
    'is_boolean': True,
    'help_text': '',
    'default': False,
    'category': 'manage',
    'is_setting': True,
}

class DifficultyChoicesTest(TestCase):
    """The teacherreg_difficulty_choices tag, its default and its validation."""

    def tearDown(self):
        # Clears the tag's cached value, which outlives the test's database rollback
        Tag.unSetTag('teacherreg_difficulty_choices')

    def test_default_choices(self):
        choices = Tag.getDifficultyChoices()
        self.assertEqual([rating for rating, _ in choices], ['*', '**', '***', '****'])
        self.assertEqual(choices, [tuple(c) for c in DEFAULT_DIFFICULTY_CHOICES])
        self.assertEqual(Tag.getDifficultyDescription('**'),
                         'Should not be too difficult for most students.')

    def test_custom_choices(self):
        Tag.setTag('teacherreg_difficulty_choices', value='[[1, "Easy"], [2, "Hard"]]')
        self.assertEqual(Tag.getDifficultyChoices(), [('1', 'Easy'), ('2', 'Hard')])
        self.assertEqual(Tag.getDifficultyDescription(2), 'Hard')
        Tag.setTag('teacherreg_difficulty_choices', value='[[1.5, "Intermediate"]]')
        self.assertEqual(Tag.getDifficultyChoices(), [('1.5', 'Intermediate')])
        self.assertIsNone(Tag.getDifficultyDescription('**'))

    def test_invalid_tag_uses_default(self):
        for value in ['not json', '{"*": "Easy"}', '[]', '[["*"]]', '[' * 100000 + ']' * 100000]:
            Tag.setTag('teacherreg_difficulty_choices', value=value)
            with self.assertLogs('esp.tagdict.models', level='WARNING'):
                self.assertEqual(Tag.getDifficultyChoices(),
                                 [tuple(c) for c in DEFAULT_DIFFICULTY_CHOICES], value)

    def test_field_validation(self):
        field = DifficultyChoicesField()
        self.assertEqual(field.clean('[["*", "Easy"], [2, "Hard"]]'), '[["*", "Easy"], [2, "Hard"]]')
        self.assertEqual(field.clean('[[1.5, "Intermediate"]]'), '[[1.5, "Intermediate"]]')
        for value in ['not json', '{"*": "Easy"}', '[]', '[["*"]]', '[["*", "Easy", "x"]]',
                      '[["*", 1]]', '[[true, "Easy"]]', '[["*", "Easy"], ["*", "Hard"]]',
                      '[[NaN, "Easy"]]', '[[Infinity, "Easy"]]']:
            with self.assertRaises(ValidationError, msg=value):
                field.clean(value)


class TagTest(TestCase):
    def testTagGetSet(self):
        """
        Test that the get and set methods for tags, work.
        Note that at this time, I assume that GenericForeignKeys work
        and are invoked correctly on this class.
        """
        # Dump any existing Tag cache
        Tag._getTag.delete_all()

        self.assertFalse(bool(Tag.getTag("test")), "Retrieved a tag for key 'test' but we haven't set one yet!")
        self.assertFalse(Tag.getTag("test"), "getTag() created a retrievable value for key 'test'!")
        self.assertEqual(Tag.getTag("test", default="the default"), "the default")
        self.assertEqual(Tag.getTag("test", default="the default"), "the default")

        Tag.setTag("test", value="frobbed")
        self.assertEqual(Tag.getTag("test"), "frobbed", "Failed to set tag 'test' to value 'frobbed'!")
        self.assertEqual(Tag.getTag("test"), "frobbed", "Tag was created, but didn't stick!")
        self.assertEqual(Tag.getTag("test", default="the default"), "frobbed", "Defaulting is borked!")
        self.assertEqual(Tag.getTag("test", default="the default"), "frobbed", "Defaulting is borked!")

        Tag.unSetTag("test")

        self.assertFalse(Tag.getTag("test"), "Retrieved a tag for key 'test' but we just deleted it!")
        self.assertFalse(Tag.getTag("test"), "unSetTag() deletes don't appear to be persistent!")
        self.assertEqual(Tag.getTag("test", default="the default"), "the default")
        self.assertEqual(Tag.getTag("test", default="the default"), "the default")

        Tag.setTag("test")
        self.assertTrue(Tag.getTag("test"), "Error:  Setting a tag with an unspecified value must yield a tag whose value evaluates to True!")
        self.assertNotEqual(Tag.getTag("test", default="the default"), "the default", "If the tag is set, even to EMPTY_TAG, we shouldn't return the default.")

    def testTagCleanValidation(self):
        '''Test that Tag.save() raises ValidationError if GenericForeignKey is partial.'''
        from django.core.exceptions import ValidationError

        # Both set -> OK
        user, created = User.objects.get_or_create(username="TestUser123", email="test@example.com", password="")
        from django.contrib.contenttypes.models import ContentType
        ct = ContentType.objects.get_for_model(user)
        t1 = Tag(key="test1", value="val1", content_type=ct, object_id=user.id)
        t1.clean()  # Should not raise

        # Both null -> OK
        t2 = Tag(key="test2", value="val2", content_type=None, object_id=None)
        t2.clean()  # Should not raise

        # content_type set, object_id null -> ValidationError on save()
        t3 = Tag(key="test3", value="val3", content_type=ct, object_id=None)
        with self.assertRaisesMessage(ValidationError, "Both parts of the GenericForeignKey"):
            t3.save()

        # content_type null, object_id set -> ValidationError on save()
        t4 = Tag(key="test4", value="val4", content_type=None, object_id=user.id)
        with self.assertRaisesMessage(ValidationError, "Both parts of the GenericForeignKey"):
            t4.save()

    def testTagWithTarget(self):
        '''Test getting and setting of tags with targets.'''
        # Delete any existing tags that might interfere
        Tag.objects.filter(key="test").delete()
        # Dump any existing Tag cache
        Tag._getTag.delete_all()

        user, created = User.objects.get_or_create(username="TestUser123", email="test@example.com", password="")

        self.assertFalse(Tag.getTag("test", user), f"Retrieved a tag for key 'test' target '{user}', but we haven't set one yet!")
        Tag.setTag("test", user, "frobbed again")
        self.assertEqual(Tag.getTag("test", user), "frobbed again")
        Tag.setTag("test", user)
        self.assertEqual(Tag.getTag("test", user), Tag.EMPTY_TAG)
        Tag.unSetTag("test", user)
        self.assertFalse(Tag.getTag("test", user), "unSetTag() didn't work for per-row tags!")

    def testTagCaching(self):
        '''Test that tag values are being cached.'''
        # Delete any existing tags that might interfere
        Tag.objects.filter(key="test").delete()
        # Dump any existing Tag cache
        Tag._getTag.delete_all()

        user1, created = User.objects.get_or_create(username="TestUser1", email="test1@example.com", password="")
        user2, created = User.objects.get_or_create(username="TestUser2", email="test2@example.com", password="")

        for target in [None, user1, user2]:
            self.assertFalse(Tag.getTag("test", target=target))
            with self.assertNumQueries(0):
                self.assertFalse(Tag.getTag("test", target=target))
                self.assertFalse(Tag.getTag("test", target=target))


        Tag.setTag("test", value="tag value")

        for target in [user1, user2]:
            self.assertFalse(Tag.getTag("test", target=target)) #remove after Issue #866 is fixed
            with self.assertNumQueries(0):
                self.assertFalse(Tag.getTag("test", target=target))
                self.assertFalse(Tag.getTag("test", target=target))

        self.assertEqual(Tag.getTag("test"), "tag value")
        with self.assertNumQueries(0):
            self.assertEqual(Tag.getTag("test"), "tag value")
            self.assertEqual(Tag.getTag("test"), "tag value")

        for target in [user1, user2]:
            self.assertFalse(Tag.getTag("test", target=target)) #remove after Issue #866 is fixed
            with self.assertNumQueries(0):
                self.assertFalse(Tag.getTag("test", target=target))
                self.assertFalse(Tag.getTag("test", target=target))


        Tag.setTag("test", value="tag value 2")

        for target in [user1, user2]:
            self.assertFalse(Tag.getTag("test", target=target)) #remove after Issue #866 is fixed
            with self.assertNumQueries(0):
                self.assertFalse(Tag.getTag("test", target=target))
                self.assertFalse(Tag.getTag("test", target=target))

        self.assertEqual(Tag.getTag("test"), "tag value 2")
        with self.assertNumQueries(0):
            self.assertEqual(Tag.getTag("test"), "tag value 2")
            self.assertEqual(Tag.getTag("test"), "tag value 2")

        for target in [user1, user2]:
            self.assertFalse(Tag.getTag("test", target=target)) #remove after Issue #866 is fixed
            with self.assertNumQueries(0):
                self.assertFalse(Tag.getTag("test", target=target))
                self.assertFalse(Tag.getTag("test", target=target))


        Tag.setTag("test", target=user1, value="tag value user1")

        self.assertFalse(Tag.getTag("test", target=user2)) #remove after Issue #866 is fixed
        with self.assertNumQueries(0):
            self.assertFalse(Tag.getTag("test", target=user2))
            self.assertFalse(Tag.getTag("test", target=user2))

        self.assertEqual(Tag.getTag("test"), "tag value 2") #remove after Issue #866 is fixed
        with self.assertNumQueries(0):
            self.assertEqual(Tag.getTag("test"), "tag value 2")
            self.assertEqual(Tag.getTag("test"), "tag value 2")

        self.assertEqual(Tag.getTag("test", target=user1), "tag value user1")
        with self.assertNumQueries(0):
            self.assertEqual(Tag.getTag("test", target=user1), "tag value user1")
            self.assertEqual(Tag.getTag("test", target=user1), "tag value user1")

        self.assertEqual(Tag.getTag("test"), "tag value 2") #remove after Issue #866 is fixed
        with self.assertNumQueries(0):
            self.assertEqual(Tag.getTag("test"), "tag value 2")
            self.assertEqual(Tag.getTag("test"), "tag value 2")

        self.assertFalse(Tag.getTag("test", target=user2)) #remove after Issue #866 is fixed
        with self.assertNumQueries(0):
            self.assertFalse(Tag.getTag("test", target=user2))
            self.assertFalse(Tag.getTag("test", target=user2))


        Tag.unSetTag("test")

        self.assertEqual(Tag.getTag("test", target=user1), "tag value user1") #remove after Issue #866 is fixed
        with self.assertNumQueries(0):
            self.assertEqual(Tag.getTag("test", target=user1), "tag value user1")
            self.assertEqual(Tag.getTag("test", target=user1), "tag value user1")

        self.assertFalse(Tag.getTag("test", target=user2)) #remove after Issue #866 is fixed
        with self.assertNumQueries(0):
            self.assertFalse(Tag.getTag("test", target=user2))
            self.assertFalse(Tag.getTag("test", target=user2))

        self.assertFalse(Tag.getTag("test"))
        with self.assertNumQueries(0):
            self.assertFalse(Tag.getTag("test"))
            self.assertFalse(Tag.getTag("test"))

        self.assertEqual(Tag.getTag("test", target=user1), "tag value user1") #remove after Issue #866 is fixed
        with self.assertNumQueries(0):
            self.assertEqual(Tag.getTag("test", target=user1), "tag value user1")
            self.assertEqual(Tag.getTag("test", target=user1), "tag value user1")

        self.assertFalse(Tag.getTag("test", target=user2)) #remove after Issue #866 is fixed
        with self.assertNumQueries(0):
            self.assertFalse(Tag.getTag("test", target=user2))
            self.assertFalse(Tag.getTag("test", target=user2))

class ProgramTagTest(ProgramFrameworkTest):
    def testProgramTag(self):
        '''Test the logic of getProgramTag in a bunch of different conditions.'''

        # Delete any existing tags that might interfere
        Tag.objects.filter(key="test").delete()
        # Dump any existing Tag cache
        Tag._getTag.delete_all()

        #Caching is hard, so what the hell, let's run every assertion twice.
        self.assertFalse(Tag.getProgramTag("test", program=self.program))
        self.assertFalse(Tag.getProgramTag("test", program=self.program))
        self.assertFalse(Tag.getProgramTag("test", program=None))
        self.assertFalse(Tag.getProgramTag("test", program=None))
        self.assertEqual(Tag.getProgramTag("test", program=self.program, default="the default"), "the default")
        self.assertEqual(Tag.getProgramTag("test", program=self.program, default="the default"), "the default")
        self.assertEqual(Tag.getProgramTag("test", program=None, default="the default"), "the default")
        self.assertEqual(Tag.getProgramTag("test", program=None, default="the default"), "the default")


        # Set the program-specific tag
        Tag.setTag("test", target=self.program, value="program tag value")

        self.assertFalse(Tag.getProgramTag("test", program=None))
        self.assertFalse(Tag.getProgramTag("test", program=None))
        self.assertEqual(Tag.getProgramTag("test", program=None, default="the default"), "the default")
        self.assertEqual(Tag.getProgramTag("test", program=None, default="the default"), "the default")
        self.assertEqual(Tag.getProgramTag("test", program=self.program), "program tag value")
        self.assertEqual(Tag.getProgramTag("test", program=self.program), "program tag value")
        self.assertEqual(Tag.getProgramTag("test", program=self.program, default="the default"), "program tag value")
        self.assertEqual(Tag.getProgramTag("test", program=self.program, default="the default"), "program tag value")


        # Now set the general tag
        Tag.setTag("test", target=None, value="general tag value")

        self.assertEqual(Tag.getProgramTag("test", program=None), "general tag value")
        self.assertEqual(Tag.getProgramTag("test", program=None), "general tag value")
        self.assertEqual(Tag.getProgramTag("test", program=None, default="the default"), "general tag value")
        self.assertEqual(Tag.getProgramTag("test", program=None, default="the default"), "general tag value")
        self.assertEqual(Tag.getProgramTag("test", program=self.program), "program tag value")
        self.assertEqual(Tag.getProgramTag("test", program=self.program), "program tag value")
        self.assertEqual(Tag.getProgramTag("test", program=self.program, default="the default"), "program tag value")
        self.assertEqual(Tag.getProgramTag("test", program=self.program, default="the default"), "program tag value")


        # Now unset the program-specific tag
        Tag.unSetTag("test", target=self.program)

        self.assertEqual(Tag.getProgramTag("test", program=None), "general tag value")
        self.assertEqual(Tag.getProgramTag("test", program=None), "general tag value")
        self.assertEqual(Tag.getProgramTag("test", program=None, default="the default"), "general tag value")
        self.assertEqual(Tag.getProgramTag("test", program=None, default="the default"), "general tag value")
        self.assertEqual(Tag.getProgramTag("test", program=self.program), "general tag value")
        self.assertEqual(Tag.getProgramTag("test", program=self.program), "general tag value")
        self.assertEqual(Tag.getProgramTag("test", program=self.program, default="the default"), "general tag value")
        self.assertEqual(Tag.getProgramTag("test", program=self.program, default="the default"), "general tag value")

        #just to clean up
        Tag.unSetTag("test", target=None)

        self.assertFalse(Tag.getProgramTag("test", program=self.program))
        self.assertFalse(Tag.getProgramTag("test", program=self.program))
        self.assertFalse(Tag.getProgramTag("test", program=None))
        self.assertFalse(Tag.getProgramTag("test", program=None))
        self.assertEqual(Tag.getProgramTag("test", program=self.program, default="the default"), "the default")
        self.assertEqual(Tag.getProgramTag("test", program=self.program, default="the default"), "the default")
        self.assertEqual(Tag.getProgramTag("test", program=None, default="the default"), "the default")
        self.assertEqual(Tag.getProgramTag("test", program=None, default="the default"), "the default")

    def testBooleanTag(self):
        '''Test the logic of getBooleanTag in a bunch of different conditions, assuming that the underlying getProgramTag works.'''
        # Dump any existing Tag cache
        Tag._getTag.delete_all()

        self.assertFalse(Tag.getBooleanTag("test_bool"))
        self.assertFalse(Tag.getBooleanTag("test_bool"))
        self.assertFalse(Tag.getBooleanTag("test_bool", program=None))
        self.assertFalse(Tag.getBooleanTag("test_bool", program=None))
        self.assertFalse(Tag.getBooleanTag("test_bool", program=self.program))
        self.assertFalse(Tag.getBooleanTag("test_bool", program=self.program))
        for b in [True, False]:
            self.assertEqual(Tag.getBooleanTag("test_bool", default=b), b)
            self.assertEqual(Tag.getBooleanTag("test_bool", default=b), b)
            self.assertEqual(Tag.getBooleanTag("test_bool", program=None, default=b), b)
            self.assertEqual(Tag.getBooleanTag("test_bool", program=None, default=b), b)
            self.assertEqual(Tag.getBooleanTag("test_bool", program=self.program, default=b), b)
            self.assertEqual(Tag.getBooleanTag("test_bool", program=self.program, default=b), b)

        for true_val in [True, "True", "true", "1", 1]:
            Tag.setTag("test_bool", target=self.program, value=true_val)

            self.assertEqual(Tag.getBooleanTag("test_bool", program=self.program), True)
            self.assertEqual(Tag.getBooleanTag("test_bool", program=self.program), True)
            for b in [True, False]:
                self.assertEqual(Tag.getBooleanTag("test_bool", program=self.program, default=b), True)
                self.assertEqual(Tag.getBooleanTag("test_bool", program=self.program, default=b), True)

        for false_val in [False, "False", "false", "0", 0]:
            Tag.setTag("test_bool", target=self.program, value=false_val)

            self.assertEqual(Tag.getBooleanTag("test_bool", program=self.program), False)
            self.assertEqual(Tag.getBooleanTag("test_bool", program=self.program), False)
            for b in [True, False]:
                self.assertEqual(Tag.getBooleanTag("test_bool", program=self.program, default=b), False)
                self.assertEqual(Tag.getBooleanTag("test_bool", program=self.program, default=b), False)


class GetCustomizedTagsTest(ProgramFrameworkTest):
    """Tests for Tag.get_customized()."""

    def setUp(self):
        super().setUp()
        Tag.objects.filter(key__in=["test", "test_bool"]).delete()
        for tags in (all_global_tags, all_program_tags):
            patcher = patch.dict(tags['test_bool'], {'default': False})
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_unset_tags_are_not_customized(self):
        self.assertEqual(Tag.get_customized({"test", "test_bool"}), {})
        self.assertEqual(Tag.get_customized({"test", "test_bool"}, self.program), {})

    def test_global_value(self):
        Tag.setTag("test", value="hello")
        self.assertEqual(Tag.get_customized({"test"}), {"test": "global"})

    def test_program_value(self):
        Tag.setTag("test", target=self.program, value="hello")
        self.assertEqual(Tag.get_customized({"test"}, self.program), {"test": "program"})
        self.assertEqual(Tag.get_customized({"test"}), {})

    def test_program_inherits_global_value(self):
        Tag.setTag("test_bool", value="True")
        self.assertEqual(Tag.get_customized({"test_bool"}, self.program), {"test_bool": "global"})

    def test_program_value_overrides_global_value(self):
        """A program set back to the default isn't customized, whatever the global value is."""
        Tag.setTag("test_bool", value="True")
        Tag.setTag("test_bool", target=self.program, value="False")
        self.assertEqual(Tag.get_customized({"test_bool"}, self.program), {})

    def test_default_value_is_not_customized(self):
        Tag.setTag("test_bool", value="False")
        self.assertEqual(Tag.get_customized({"test_bool"}), {})

    def test_other_tags_and_targets_are_ignored(self):
        Tag.setTag("test_bool", value="True")
        Tag.setTag("test", target=self.admins[0], value="hello")
        self.assertEqual(Tag.get_customized({"test"}, self.program), {})


class TagAccessRecordingTest(ProgramFrameworkTest):
    """Tests that reading a tag records it on the current request."""

    def setUp(self):
        super().setUp()
        Tag.objects.filter(key="test").delete()
        self.request = RequestFactory().get('/')
        ThreadLocals(lambda request: None).process_request(self.request)
        self.addCleanup(clear_current_request)

    def test_get_tag_records_global_access(self):
        Tag.getTag("test")
        self.assertEqual(self.request._active_global_tag_keys, {"test"})
        self.assertEqual(self.request._active_program_tag_keys, set())

    def test_get_program_tag_records_program_access(self):
        Tag.setTag("test", target=self.program, value="hello")
        Tag.getProgramTag("test", program=self.program)
        self.assertEqual(self.request._active_program_tag_keys, {"test"})
        self.assertEqual(self.request._active_global_tag_keys, set())

    def test_get_program_tag_fallback_records_both(self):
        Tag.getProgramTag("test", program=self.program)
        self.assertEqual(self.request._active_program_tag_keys, {"test"})
        self.assertEqual(self.request._active_global_tag_keys, {"test"})

    def test_registration_setting_reads_are_recorded(self):
        """Including reads by the model's own methods."""
        crmi = ClassRegModuleInfo.objects.get(program=self.program)
        self.request._active_registration_settings.clear()
        crmi.getClassSizes()
        reads = self.request._active_registration_settings
        self.assertIn((ClassRegModuleInfo, self.program.id, 'class_max_size'), reads)
        self.assertNotIn((ClassRegModuleInfo, self.program.id, 'ask_for_room'), reads)

    def test_registration_settings_can_be_read_without_a_request(self):
        clear_current_request()
        self.assertIsNotNone(ClassRegModuleInfo.objects.get(program=self.program).ask_for_room)


class SettingsUsedTest(ProgramFrameworkTest):
    """Tests for which settings the banner lists, and where they link to."""

    def setUp(self):
        super().setUp()
        Tag.objects.filter(key__in=["test", "test_bool"]).delete()

    def _groups(self, program_keys=(), global_keys=(), reads=(), user=None, program=True):
        request = RequestFactory().get('/')
        request.user = user or self.admins[0]
        if program:
            request.program = self.program
        request._active_program_tag_keys = set(program_keys)
        request._active_global_tag_keys = set(global_keys)
        request._active_registration_settings = set(reads)
        return get_settings_used(request)

    def _keys(self, *args, **kwargs):
        return [s['key'] for group in self._groups(*args, **kwargs) for s in group['settings']]

    def _program_admin(self):
        user = self.teachers[0]
        Permission.objects.create(user=user, permission_type="Administer", program=self.program)
        return user

    def test_default_settings_are_listed(self):
        [group] = self._groups(global_keys=["test"])
        self.assertEqual(group['url'], '/manage/tags/manage')
        self.assertEqual([s['key'] for s in group['settings']], ["test"])
        self.assertIsNone(group['settings'][0]['customized'])

    def test_program_setting_is_listed_once(self):
        """getProgramTag records both kinds when it falls back to the global value."""
        [group] = self._groups(program_keys=["test"], global_keys=["test"])
        self.assertEqual(group['url'], '/manage/%s/tags/manage' % self.program.url)
        self.assertEqual(len(group['settings']), 1)

    def test_customized_settings_come_first(self):
        Tag.setTag("test_bool", value="True")
        self.assertEqual(self._keys(global_keys=["test", "test_bool"]), ["test_bool", "test"])

    def test_non_settings_are_excluded(self):
        self.assertEqual(self._keys(program_keys=["student_lottery_run"], global_keys=["current_theme_version"]), [])

    def test_unregistered_tags_are_excluded(self):
        self.assertEqual(self._keys(program_keys=["no_such_tag"], global_keys=["no_such_tag"]), [])

    def test_settings_that_do_not_apply_are_excluded(self):
        with patch.dict(all_global_tags['test'], {'visible_if': lambda key, program: False}):
            self.assertEqual(self._keys(global_keys=["test"]), [])

    def test_program_settings_need_a_program(self):
        """Without a program in the URL there is no program settings page to link to."""
        self.assertEqual(self._keys(program_keys=["sibling_discount", "teacherreg_hide_fields"], program=False), [])

    def test_only_settings_the_user_can_change_are_listed(self):
        keys = {'program_keys': ["test"], 'global_keys': ["test_bool"]}
        self.assertEqual(self._keys(user=self.students[0], **keys), [])
        self.assertEqual(self._keys(user=AnonymousESPUser(), **keys), [])
        self.assertEqual(self._keys(user=self._program_admin(), **keys), ["test"])

    def test_registration_settings(self):
        ClassRegModuleInfo.objects.filter(program=self.program).update(ask_for_room=False, set_prereqs=True)
        [group] = self._groups(reads=[(ClassRegModuleInfo, self.program.id, name)
                                      for name in ('set_prereqs', 'ask_for_room', 'program', 'getClassSizes')])
        self.assertEqual(group['url'], '/manage/%s/settings/crmi' % self.program.url)
        self.assertEqual([(s['anchor'], s['customized']) for s in group['settings']],
                         [('setting-crmi-ask_for_room', 'program'), ('setting-crmi-set_prereqs', None)])

    def test_unchanged_registration_settings_are_not_customized(self):
        for model, form in ((ClassRegModuleInfo, TeacherRegSettingsForm), (StudentClassRegModuleInfo, StudentRegSettingsForm)):
            model.objects.filter(program=self.program).delete()
            model.objects.create(program=self.program)
            names = [name for _, options in form.Meta.fieldsets for name in options['fields']]
            [group] = self._groups(reads=[(model, self.program.id, name) for name in names])
            self.assertEqual(len(group['settings']), len(names))
            self.assertEqual([s['key'] for s in group['settings'] if s['customized']], [])

    def test_registration_settings_of_other_programs_are_excluded(self):
        self.assertEqual(self._keys(reads=[(ClassRegModuleInfo, self.program.id + 1, 'ask_for_room')]), [])

    def test_registration_settings_need_a_program_admin(self):
        reads = [(ClassRegModuleInfo, self.program.id, 'ask_for_room')]
        self.assertEqual(self._keys(reads=reads, user=self.students[0]), [])
        self.assertEqual(self._keys(reads=reads, program=False), [])
        self.assertEqual(self._keys(reads=reads, user=self._program_admin()), ['ask_for_room'])


class SettingsBannerMiddlewareTest(TestCase):
    """Tests for which responses get the banner."""

    class ForbiddenUser:
        """Fails if the middleware reads the user (and so the session)."""
        @property
        def is_authenticated(self):
            raise AssertionError("request.user was read")

    def _process(self, response, groups=()):
        request = RequestFactory().get('/')
        with patch('esp.middleware.settingsbanner.get_settings_used', return_value=list(groups)) as used:
            SettingsBannerMiddleware(lambda request: response)(request)
        return used

    def _response(self, cache_control=None, **kwargs):
        response = HttpResponse(PLACEHOLDER + b'content', **kwargs)
        if cache_control:
            response['Cache-Control'] = cache_control
        return response

    GROUPS = [{'legend': 'Section', 'url': '/manage/tags/manage', 'program': None,
               'settings': [{'key': 'test', 'anchor': 'setting-test', 'label': 'Test', 'help_text': '<b>Help</b> "me"', 'customized': None}]}]

    def test_banner_replaces_placeholder(self):
        response = self._response()
        self._process(response, self.GROUPS)
        self.assertNotContains(response, PLACEHOLDER.decode())
        self.assertContains(response, 'href="/manage/tags/manage#setting-test"')
        self.assertContains(response, 'title="Help &quot;me&quot;"')
        self.assertTrue(response.content.endswith(b'content'))

    def test_no_settings_no_banner(self):
        response = self._response()
        self._process(response)
        self.assertNotContains(response, 'id="settings-banner"')

    def test_cacheable_responses_are_skipped(self):
        for header in ('public, max-age=3600', 'max-age=180', 's-maxage=60, max-age=0'):
            with self.subTest(header=header):
                self._process(self._response(header), self.GROUPS).assert_not_called()

    def test_cacheable_responses_do_not_read_the_user(self):
        request = RequestFactory().get('/')
        request.user = self.ForbiddenUser()
        with self.assertNoLogs('esp.middleware.settingsbanner'):
            SettingsBannerMiddleware(lambda request: self._response('public, max-age=3600'))(request)

    def test_uncacheable_responses_are_not_skipped(self):
        for header in ('no-store', 'private, max-age=60', 'max-age=0, no-cache'):
            with self.subTest(header=header):
                self._process(self._response(header), self.GROUPS).assert_called_once()

    def test_other_responses_are_skipped(self):
        for response in (self._response(status=404), self._response(content_type='application/json'),
                         HttpResponse('no placeholder'), StreamingHttpResponse([PLACEHOLDER])):
            self._process(response, self.GROUPS).assert_not_called()

    def test_errors_do_not_break_the_page(self):
        response = self._response()
        with patch('esp.middleware.settingsbanner.get_settings_used', side_effect=ValueError), \
                self.assertLogs('esp.middleware.settingsbanner', 'ERROR'):
            result = SettingsBannerMiddleware(lambda request: response)(RequestFactory().get('/'))
        self.assertContains(result, 'content')


class SettingsBannerPageTest(ProgramFrameworkTest):
    """Tests of the banner on real pages."""

    def setUp(self):
        super().setUp()
        self.add_user_profiles()
        self.login(self.admins[0])

    def login(self, user):
        self.client.logout()
        self.assertTrue(self.client.login(username=user.username, password='password'))

    def test_program_form(self):
        """Lists the class registration form's settings, including ones at their defaults."""
        Tag.setTag('teacherreg_label_title', self.program, 'Name of class')
        response = self.client.get('/teach/%s/makeaclass' % self.program.url)
        url = '/manage/%s/tags/class#setting-' % self.program.url
        self.assertContains(response, 'id="settings-banner"', count=1)
        self.assertContains(response, url + 'teacherreg_label_title"')
        self.assertContains(response, url + 'teacherreg_hide_fields"')
        self.assertContains(response, 'href="/manage/%s/settings/crmi#setting-crmi-ask_for_room"' % self.program.url)

    def test_page_outside_a_program(self):
        response = self.client.get('/myesp/profile')
        self.assertContains(response, 'href="/manage/tags/learn#setting-request_student_phonenum"')

    def test_page_without_settings(self):
        """Tags read by every page don't bring up the banner on their own."""
        response = self.client.get('/manage/programs/')
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'id="settings-banner"')

    def test_publicly_cached_page(self):
        response = self.client.get('/learn/%s/catalog' % self.program.url)
        self.assertIn('public', response['Cache-Control'])
        self.assertNotIn('Vary', response)
        self.assertNotContains(response, 'id="settings-banner"')

    def test_program_settings_page(self):
        """This reads every registration setting, so it has no banner, but has what it links to."""
        response = self.client.get('/manage/%s/settings/crmi' % self.program.url)
        self.assertNotContains(response, 'id="settings-banner"')
        for section in ('crmi', 'scrmi'):
            self.assertContains(response, 'id="setting-%s-show_checklist"' % section, count=1)

    def test_hidden_from_non_admins(self):
        self.login(self.teachers[0])
        response = self.client.get('/teach/%s/makeaclass' % self.program.url)
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'id="settings-banner"')

    def test_tag_settings_pages(self):
        """These read every tag, so they have no banner, but have what it links to."""
        for url, key in (('/manage/tags/teach', 'nearly_full_threshold'),
                         ('/manage/%s/tags/class' % self.program.url, 'teacherreg_hide_fields')):
            response = self.client.get(url)
            self.assertNotContains(response, 'id="settings-banner"')
            self.assertContains(response, 'id="setting-%s"' % key, count=1)


class TagRegistrationTest(SimpleTestCase):
    """
    Statically scan the codebase for Tag.getTag(), Tag.getProgramTag(), and
    Tag.getBooleanTag() calls and verify that every string-literal tag key
    is registered in all_global_tags or all_program_tags.
    """

    # Paths (relative to the esp/ root) to skip when scanning, because they
    # use test-only tags that are registered in the test module itself.
    _skip_paths = [
        os.path.join('esp', 'tagdict', 'tests.py'),
    ]

    # The set of all valid tag names from tagdict/__init__.py
    _all_known_tags = (set(all_global_tags.keys()) | set(all_program_tags.keys())) - {
        'test',
        'test_bool',
    }

    # ---- helpers for scanning Python files ----

    class _TagCallVisitor(ast.NodeVisitor):
        """AST visitor that collects string-literal first arguments to
        Tag.getTag(), Tag.getProgramTag(), and Tag.getBooleanTag()."""

        TARGET_METHODS = {'getTag', 'getProgramTag', 'getBooleanTag'}

        def __init__(self):
            self.found = []  # list of (tag_key, lineno)

        def visit_Call(self, node):
            if self._is_tag_call(node) and node.args:
                first_arg = node.args[0]
                tag_key = None
                if isinstance(first_arg, ast.Str):  # legacy AST node compat
                    tag_key = first_arg.s
                elif isinstance(first_arg, ast.Constant) and isinstance(first_arg.value, str):  # modern AST node compat
                    tag_key = first_arg.value
                if tag_key is not None:
                    self.found.append((tag_key, node.lineno))
            self.generic_visit(node)

        @classmethod
        def _is_tag_call(cls, node):
            """Return True if *node* looks like Tag.<method>(...)."""
            func = node.func
            if isinstance(func, ast.Attribute) and func.attr in cls.TARGET_METHODS:
                if isinstance(func.value, ast.Name) and func.value.id == 'Tag':
                    return True
            return False

    @classmethod
    def _scan_python_file(cls, filepath):
        """Return [(tag_key, lineno), ...] found in *filepath*."""
        with open(filepath, 'r', encoding='utf-8', errors='replace') as fh:
            source = fh.read()
        try:
            tree = ast.parse(source, filename=filepath)
        except SyntaxError:
            return []
        visitor = cls._TagCallVisitor()
        visitor.visit(tree)
        return visitor.found

    # ---- helpers for scanning Django template files ----

    # Matches filter syntax:  "tag_name"|getBooleanTag, "tag_name"|getProgramTag, or "tag_name"|getTag
    _TEMPLATE_FILTER_RE = re.compile(
        r"""["']([A-Za-z_][A-Za-z0-9_]*)["']\s*\|\s*(?:getBooleanTag|getProgramTag|getTag)"""
    )

    # Matches tag syntax:  {% getProgramTag "tag_name" ... %}, {% getBooleanTag "tag_name" ... %}, or {% getTag "tag_name" ... %}
    _TEMPLATE_TAG_RE = re.compile(
        r"""\{%\s*(?:getProgramTag|getBooleanTag|getTag)\s+["']([A-Za-z_][A-Za-z0-9_]*)["']"""
    )

    @classmethod
    def _scan_template_file(cls, filepath):
        """Return [(tag_key, lineno), ...] found in *filepath*."""
        results = []
        with open(filepath, 'r', encoding='utf-8', errors='replace') as fh:
            for lineno, line in enumerate(fh, start=1):
                for m in cls._TEMPLATE_FILTER_RE.finditer(line):
                    results.append((m.group(1), lineno))
                for m in cls._TEMPLATE_TAG_RE.finditer(line):
                    results.append((m.group(1), lineno))
        return results

    # ---- the actual test ----

    def test_all_tags_are_registered(self):
        """Every tag key used in the codebase must exist in tagdict."""
        esp_root = os.path.dirname(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__)
        )))  # …/esp

        undefined_tags = []  # [(filepath, lineno, tag_key), ...]

        for dirpath, _dirnames, filenames in os.walk(esp_root):
            for fname in filenames:
                filepath = os.path.join(dirpath, fname)
                relpath = os.path.relpath(filepath, esp_root)

                # Skip files in the exclusion list
                if relpath in self._skip_paths:
                    continue

                if fname.endswith('.py'):
                    for tag_key, lineno in self._scan_python_file(filepath):
                        if tag_key not in self._all_known_tags:
                            undefined_tags.append((relpath, lineno, tag_key))

                elif fname.endswith('.html'):
                    for tag_key, lineno in self._scan_template_file(filepath):
                        if tag_key not in self._all_known_tags:
                            undefined_tags.append((relpath, lineno, tag_key))

        if undefined_tags:
            tag_list = "\n".join(
                "  %s (line %d): %s" % (fp, ln, key)
                for fp, ln, key in sorted(undefined_tags)
            )
            self.fail(
                "The following tag(s) are used in code but not defined in "
                "esp.tagdict.__init__ (all_global_tags or all_program_tags):\n"
                + tag_list
            )


class HideFieldsValidatorTest(SimpleTestCase):
    """Tests for the hide_fields tag validation utilities."""

    def test_non_hide_fields_tag_returns_none(self):
        """Tags that are not hide_fields tags should return None."""
        self.assertIsNone(validate_hide_fields_value('some_other_tag', 'value'))
        self.assertIsNone(get_valid_field_names_for_tag('some_other_tag'))

    def test_all_hide_fields_tags_return_valid_fields(self):
        """Every recognised hide_fields tag key should return a non-empty set of valid field names."""
        for tag_key in ALL_HIDE_FIELDS_TAG_KEYS:
            valid_fields = get_valid_field_names_for_tag(tag_key)
            self.assertIsNotNone(valid_fields, f"{tag_key} should be recognised")
            self.assertIsInstance(valid_fields, set)
            self.assertTrue(len(valid_fields) > 0, f"{tag_key} should have at least one valid field")

    def test_empty_value_is_valid(self):
        """An empty tag value should be accepted without errors."""
        for tag_key in ALL_HIDE_FIELDS_TAG_KEYS:
            valid, invalid, _valid_set = validate_hide_fields_value(tag_key, '')
            self.assertEqual(valid, [])
            self.assertEqual(invalid, [])

    def test_whitespace_only_value_is_valid(self):
        """A whitespace-only tag value should be accepted without errors."""
        for tag_key in ALL_HIDE_FIELDS_TAG_KEYS:
            valid, invalid, _valid_set = validate_hide_fields_value(tag_key, '   ')
            self.assertEqual(valid, [])
            self.assertEqual(invalid, [])

    def test_valid_field_names_are_accepted(self):
        """Known field names should appear in the valid list."""
        for tag_key in ALL_HIDE_FIELDS_TAG_KEYS:
            all_fields = get_valid_field_names_for_tag(tag_key)
            # Pick one field to test
            sample_field = sorted(all_fields)[0]
            valid, invalid, _valid_set = validate_hide_fields_value(tag_key, sample_field)
            self.assertIn(sample_field, valid)
            self.assertEqual(invalid, [])

    def test_invalid_field_names_are_rejected(self):
        """Non-existent field names should appear in the invalid list."""
        for tag_key in ALL_HIDE_FIELDS_TAG_KEYS:
            valid, invalid, _valid_set = validate_hide_fields_value(tag_key, 'not_a_real_field')
            self.assertEqual(valid, [])
            self.assertIn('not_a_real_field', invalid)

    def test_mixed_valid_and_invalid_fields(self):
        """A mix of valid and invalid field names should be split correctly."""
        for tag_key in ALL_HIDE_FIELDS_TAG_KEYS:
            all_fields = get_valid_field_names_for_tag(tag_key)
            sample_field = sorted(all_fields)[0]
            value = '%s,not_a_real_field' % sample_field
            valid, invalid, _valid_set = validate_hide_fields_value(tag_key, value)
            self.assertIn(sample_field, valid)
            self.assertIn('not_a_real_field', invalid)

    def test_whitespace_around_field_names_is_stripped(self):
        """Leading/trailing whitespace around field names should be ignored."""
        for tag_key in ALL_HIDE_FIELDS_TAG_KEYS:
            all_fields = get_valid_field_names_for_tag(tag_key)
            sample_field = sorted(all_fields)[0]
            value = '  %s , not_a_real_field  ' % sample_field
            valid, invalid, _valid_set = validate_hide_fields_value(tag_key, value)
            self.assertIn(sample_field, valid)
            self.assertIn('not_a_real_field', invalid)

    def test_trailing_comma_does_not_create_empty_entry(self):
        """A trailing comma should not produce an empty invalid field name."""
        for tag_key in ALL_HIDE_FIELDS_TAG_KEYS:
            all_fields = get_valid_field_names_for_tag(tag_key)
            sample_field = sorted(all_fields)[0]
            valid, invalid, _valid_set = validate_hide_fields_value(tag_key, sample_field + ',')
            self.assertIn(sample_field, valid)
            self.assertEqual(invalid, [])

    def test_case_insensitivity(self):
        """Field name matching should be case-insensitive (values are lowered)."""
        for tag_key in ALL_HIDE_FIELDS_TAG_KEYS:
            all_fields = get_valid_field_names_for_tag(tag_key)
            sample_field = sorted(all_fields)[0]
            # All declared field names are already lowercase in Django,
            # so an uppercased version should still resolve correctly
            # after the value is lowered by the validator.
            valid, invalid, _valid_set = validate_hide_fields_value(tag_key, sample_field.upper())
            self.assertIn(sample_field, valid)
            self.assertEqual(invalid, [])


class TagAdminFormValidationTest(TestCase):
    """Tests for the TagAdminForm used in the Django admin."""

    def test_admin_form_rejects_invalid_hide_fields(self):
        """Submitting an invalid field name via the admin form should fail validation."""
        from esp.tagdict.admin import TagAdminForm

        form = TagAdminForm(data={
            'key': 'student_profile_hide_fields',
            'value': 'not_a_real_field',
        })
        self.assertFalse(form.is_valid())
        # The error should mention the invalid field name
        error_text = str(form.errors)
        self.assertIn('not_a_real_field', error_text)

    def test_admin_form_accepts_valid_hide_fields(self):
        """Submitting valid field names via the admin form should pass validation."""
        from esp.tagdict.admin import TagAdminForm
        from esp.users.forms.user_profile import StudentProfileForm

        sample_field = sorted(StudentProfileForm.declared_fields.keys())[0]
        form = TagAdminForm(data={
            'key': 'student_profile_hide_fields',
            'value': sample_field,
        })
        self.assertTrue(form.is_valid(), form.errors)

    def test_admin_form_accepts_empty_hide_fields(self):
        """An empty value for a hide_fields tag should be accepted."""
        from esp.tagdict.admin import TagAdminForm

        form = TagAdminForm(data={
            'key': 'student_profile_hide_fields',
            'value': '',
        })
        self.assertTrue(form.is_valid(), form.errors)

    def test_admin_form_accepts_non_hide_fields_tags(self):
        """Non-hide-fields tags should not be affected by the validation."""
        from esp.tagdict.admin import TagAdminForm

        form = TagAdminForm(data={
            'key': 'some_random_tag',
            'value': 'any_value',
        })
        self.assertTrue(form.is_valid(), form.errors)

    def test_admin_form_error_lists_valid_options(self):
        """The validation error should list the valid field names."""
        from esp.tagdict.admin import TagAdminForm
        from esp.users.forms.user_profile import TeacherProfileForm

        form = TagAdminForm(data={
            'key': 'teacher_profile_hide_fields',
            'value': 'bogus_field',
        })
        self.assertFalse(form.is_valid())
        error_text = str(form.errors)
        self.assertIn('bogus_field', error_text)
        # Should mention at least one valid field
        any_valid = sorted(TeacherProfileForm.declared_fields.keys())[0]
        self.assertIn(any_valid, error_text)


class TagSearchMarkupTest(ProgramFrameworkTest):
    """
    Tests the markup the tag settings search box relies on.

    The filtering itself is client side, so these tests only check that the
    template renders the hooks tag_search.js needs.
    """

    def setUp(self):
        super().setUp()
        self.assertTrue(
            self.client.login(username=self.admins[0].username, password='password'),
            'Could not login as %s' % self.admins[0].username)

    def _get_page(self, url):
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200, 'GET %s' % url)
        return str(response.content, encoding='UTF-8')

    def _urls(self):
        return ['/manage/tags/', '/manage/%s/tags/' % self.program.getUrlBase()]

    def _search_text_by_tag(self, content):
        """Map each search row's tag name to its full data-search-text value."""
        rows = re.findall(r'<tr class="tag-row" data-search-text="([^"]*)"', content)
        return {row.split(' ')[0]: row for row in rows}

    def _rendered_fields(self, form):
        """The fields the template actually renders, in fieldset order."""
        for fieldset in form.fieldsets:
            if fieldset.name in form.categories:
                for field in fieldset:
                    yield field

    def _program_form(self):
        from esp.program.modules.forms.admincore import ProgramTagSettingsForm
        return ProgramTagSettingsForm(program=self.program)

    def test_search_box_is_rendered_with_a_label(self):
        """Both tag pages get a labelled search input and a status region."""
        for url in self._urls():
            content = self._get_page(url)
            self.assertIn('id="tag-search-input"', content)
            self.assertIn('for="tag-search-input"', content)
            self.assertIn('id="tag-search-status"', content)

    def test_search_scripts_are_loaded(self):
        for url in self._urls():
            content = self._get_page(url)
            self.assertIn('id="tag-list"', content)
            self.assertIn('/media/scripts/utils/search_filter.js', content)
            self.assertIn('/media/scripts/tag_search.js', content)

    def test_categories_are_bootstrap_accordion_items(self):
        """tag_search.js finds each category's button and panel via its .accordion-item."""
        for url in self._urls():
            content = self._get_page(url)
            self.assertIn('class="accordion mb-3"', content)
            self.assertIn('class="accordion-item"', content)
            self.assertIn('class="accordion-header"', content)
            self.assertIn('class="accordion-body"', content)
            self.assertNotIn('dsphead', content)
            self.assertNotIn('expand_display', content)

    def test_rows_are_searchable_by_tag_name(self):
        """Each visible setting is a search row keyed by its raw tag name.

        The rendered label is a prettified version of the tag name, so the tag
        name has to come from data-search-text for admins to be able to search
        for the key they see in the documentation.
        """
        content = self._get_page('/manage/%s/tags/' % self.program.getUrlBase())
        rows = self._search_text_by_tag(content)
        self.assertTrue(rows, 'No searchable tag rows were rendered')

        for field in self._rendered_fields(self._program_form()):
            if field.is_hidden:
                # Hidden settings show no text, so they must not be matchable.
                self.assertNotIn(field.name, rows)
            else:
                self.assertIn(field.name, rows)

    def test_help_text_is_searchable_without_markup(self):
        """Help text is searchable, with any HTML markup stripped out of it."""
        from django.utils.html import escape, strip_tags

        content = self._get_page('/manage/%s/tags/' % self.program.getUrlBase())
        rows = self._search_text_by_tag(content)

        checked = 0
        for field in self._rendered_fields(self._program_form()):
            if field.is_hidden or not field.help_text:
                continue
            self.assertIn(escape(strip_tags(field.help_text)), rows[field.name])
            checked += 1
        self.assertTrue(checked, 'No tags with help text were rendered')


class JSONTagFieldTest(SimpleTestCase):
    """
    Tests the form field used for tags whose values are JSON.

    Consumers of these tags json.loads() the value, so a malformed value should
    be caught on the tag settings page rather than at the point of use.
    """

    def _json_tags(self):
        """Every setting whose default value is a JSON object or list."""
        for tags in (all_global_tags, all_program_tags):
            for key, info in tags.items():
                if not info.get('is_setting', False):
                    continue
                default = info.get('default')
                if isinstance(default, str) and default[:1] in ('{', '['):
                    yield key, info

    def test_json_tags_are_validated(self):
        checked = 0
        for key, info in self._json_tags():
            self.assertIsInstance(
                info.get('field'), JSONValidatedCharField,
                "Tag '%s' holds JSON but is not validated as JSON" % key)
            checked += 1
        self.assertTrue(checked, 'No JSON tags were found')

    def test_json_fields_are_multiline(self):
        checked = 0
        for tags in (all_global_tags, all_program_tags):
            for key, info in tags.items():
                if isinstance(info.get('field'), JSONValidatedCharField):
                    self.assertIsInstance(
                        info['field'].widget, forms.Textarea,
                        "Tag '%s' should not show JSON in a one-line input" % key)
                    checked += 1
        self.assertTrue(checked, 'No JSON fields were found')

    def test_malformed_json_is_rejected(self):
        field = JSONValidatedCharField(required=False)
        for value in ('{"unclosed": 1', "{'single': 'quotes'}", 'not json'):
            with self.assertRaises(ValidationError, msg=value):
                field.clean(value)

    def test_valid_json_is_accepted(self):
        field = JSONValidatedCharField(required=False)
        for value in ('{}', '[]', '{"a": [1, 2]}'):
            self.assertEqual(field.clean(value), value)

    def test_blank_value_is_accepted(self):
        """Tags are optional, so an empty value must not be validated as JSON."""
        self.assertEqual(JSONValidatedCharField(required=False).clean(''), '')


class ProseTagFieldTest(SimpleTestCase):
    """
    Tests the form fields used for tags whose values are prose.

    These hold sentences or paragraphs (help text overrides, notes shown in the
    webapps), which do not fit in a single-line input.
    """

    EXTRA_PROSE_TAGS = ('teacher_onsite_checkin_note', 'student_onsite_checkin_note',
                        'already_paid_extracosts_text')

    def _prose_tags(self):
        for tags in (all_global_tags, all_program_tags):
            for key, info in tags.items():
                if '_help_text_' in key or key in self.EXTRA_PROSE_TAGS:
                    yield key, info

    def test_prose_tags_are_multiline(self):
        checked = 0
        for key, info in self._prose_tags():
            self.assertIsInstance(
                info.get('field'), MultilineCharField,
                "Tag '%s' holds prose and should not be a one-line input" % key)
            checked += 1
        self.assertTrue(checked, 'No prose tags were found')

    def test_prose_values_have_no_runs_of_spaces(self):
        """A textarea shows whitespace as typed, and the tag search matches
        help text without collapsing it, so neither may be padded out."""
        import re as _re

        checked = 0
        for tags in (all_global_tags, all_program_tags):
            for key, info in tags.items():
                if not info.get('is_setting', False):
                    continue
                for attr in ('default', 'help_text'):
                    value = info.get(attr)
                    if isinstance(value, str):
                        self.assertIsNone(
                            _re.search(r'  +', value),
                            "The %s of '%s' has a run of spaces in it" % (attr, key))
                        checked += 1
        self.assertTrue(checked, 'No tag text was checked')

    def test_label_tags_stay_single_line(self):
        """Label overrides are a few words, so they keep the default input."""
        checked = 0
        for key, info in all_program_tags.items():
            if '_label_' in key:
                self.assertNotIsInstance(info.get('field'), MultilineCharField, key)
                checked += 1
        self.assertTrue(checked, 'No label tags were found')


class TagSettingsFormFieldTest(ProgramFrameworkTest):
    """
    Tests how the tag settings forms use the fields declared in the tag dict.
    """

    def test_form_does_not_mutate_the_declared_fields(self):
        """Each form must work on its own copy of the declared field.

        The program form swaps in a HiddenInput for class registration tags
        whose field is not in the teacher registration form.  The tag dict's
        field instances are shared by every form, so mutating one in place
        would hide that tag for every program from then on.
        """
        from esp.program.modules.forms.admincore import ProgramTagSettingsForm

        form = ProgramTagSettingsForm(program=self.program)
        hidden = [key for key, field in form.fields.items()
                  if isinstance(field.widget, forms.HiddenInput)]
        self.assertTrue(hidden, 'No class registration tags were hidden')

        declared = [key for key in hidden
                    if all_program_tags[key].get('field') is not None]
        self.assertTrue(declared, 'No hidden tag declares its own field')
        for key in declared:
            self.assertIsNot(form.fields[key], all_program_tags[key]['field'], key)
            self.assertNotIsInstance(
                all_program_tags[key]['field'].widget, forms.HiddenInput,
                "Hiding tag '%s' leaked into the tag dict" % key)


class ChoiceValueHelperTest(SimpleTestCase):
    """Tests the conversion between a stored tag value and a list of choices."""

    def test_comma_separated_values_are_split(self):
        self.assertEqual(initial_choices('a,b'), ['a', 'b'])

    def test_surrounding_whitespace_and_blanks_are_dropped(self):
        self.assertEqual(initial_choices(' a , ,b '), ['a', 'b'])

    def test_json_values_are_parsed(self):
        self.assertEqual(initial_choices('["a", "b"]', json_list=True), ['a', 'b'])

    def test_malformed_json_gives_no_choices(self):
        self.assertEqual(initial_choices('not json', json_list=True), [])
        self.assertEqual(initial_choices('{"a": 1}', json_list=True), [])

    def test_values_are_joined_the_way_they_are_read(self):
        for json_list in (False, True):
            values = ['a', 'b']
            self.assertEqual(
                initial_choices(join_choices(values, json_list), json_list), values)

    def test_an_empty_selection_clears_the_tag(self):
        """The forms unset a tag whose value is empty, so don't store '[]'."""
        self.assertEqual(join_choices([], json_list=True), '')
        self.assertEqual(join_choices([]), '')

    def test_a_stored_value_stays_selectable(self):
        field = forms.MultipleChoiceField(choices=[('a', 'a')])
        preserve_current_choice(field, ['a', 'gone'])
        self.assertEqual(list(field.choices),
                         [('a', 'a'), ('gone', 'gone (current value)')])

    def test_offered_values_are_not_duplicated(self):
        field = forms.ChoiceField(choices=[('a', 'a')])
        preserve_current_choice(field, 'a')
        self.assertEqual(list(field.choices), [('a', 'a')])

    def test_non_choice_fields_are_left_alone(self):
        field = forms.CharField()
        preserve_current_choice(field, 'anything')
        self.assertFalse(hasattr(field, 'choices'))


class ChoiceTagFieldTest(ProgramFrameworkTest):
    """
    Tests the settings whose values are picked from a list rather than typed.

    Their choices come from the database or from another form, so the tag dict
    declares a callable that the settings forms call while building the form.
    """

    PROGRAM_CHOICE_TAGS = (
        'teacherreg_hide_fields', 'student_reg_records', 'teacher_reg_records',
        'survey_teacher_filter', 'survey_student_filter', 'open_class_category',
        'creditcard_required_for_extracosts', 'display_registration_names',
    )
    GLOBAL_CHOICE_TAGS = (
        'teacher_profile_hide_fields', 'student_profile_hide_fields',
        'volunteer_profile_hide_fields', 'educator_profile_hide_fields',
        'guardian_profile_hide_fields', 'finaid_form_fields',
        'show_studentrep_application',
    )

    def _program_form(self, data=None):
        from esp.program.modules.forms.admincore import ProgramTagSettingsForm
        return ProgramTagSettingsForm(data, program=self.program)

    def _global_form(self, data=None):
        from esp.program.forms import TagSettingsForm
        return TagSettingsForm(data)

    def test_tags_offer_choices(self):
        for form, keys in ((self._program_form(), self.PROGRAM_CHOICE_TAGS),
                           (self._global_form(), self.GLOBAL_CHOICE_TAGS)):
            for key in keys:
                field = form.fields[key]
                self.assertIsInstance(field, forms.ChoiceField, key)
                self.assertTrue(list(field.choices), key)

    def test_survey_filters_offer_the_sets_the_modules_define(self):
        """The stored value has to be a key of program.students()/teachers()."""
        form = self._program_form()
        for key, user_type in (('survey_student_filter', 'students'),
                               ('survey_teacher_filter', 'teachers')):
            offered = {choice[0] for choice in form.fields[key].choices}
            self.assertEqual(offered, set(getattr(self.program, user_type)(True)))
            self.assertIn(all_program_tags[key]['default'], offered,
                          "The default for '%s' is not offered" % key)

    def test_open_class_category_offers_category_ids(self):
        """The tag stores the category's ID, so that has to be the value."""
        from esp.program.models import ClassCategories

        category = ClassCategories.objects.all()[0]
        offered = dict(self._program_form().fields['open_class_category'].choices)
        self.assertIn(str(category.id), offered)
        self.assertIn(category.category, offered[str(category.id)])
        self.assertIn('', offered, 'There is no way to leave the tag unset')

    def test_any_extra_cost_item_overrides_the_named_ones(self):
        """'*' means any item, so it cannot be combined with item names."""
        field = self._program_form().fields['creditcard_required_for_extracosts']
        field.choices = list(field.choices) + [('T-Shirt', 'T-Shirt')]
        self.assertEqual(field.clean(['*', 'T-Shirt']), ['*'])
        self.assertEqual(field.clean(['T-Shirt']), ['T-Shirt'])

    def test_a_selection_is_saved_and_read_back(self):
        form = self._program_form()
        choices = [choice[0] for choice in form.fields['student_reg_records'].choices]
        selected = choices[:2]

        data = {'student_reg_records': selected}
        save_form = self._program_form(data)
        self.assertTrue(save_form.is_valid(), save_form.errors)
        save_form.save()

        self.assertEqual(Tag.getProgramTag('student_reg_records', self.program),
                         ','.join(selected))
        self.assertEqual(self._program_form().fields['student_reg_records'].initial,
                         selected)

    def test_registration_types_offer_the_all_sentinel(self):
        """RegistrationTypeController expands 'All' to every type, so an admin
        has to be able to pick it (see getVisibleRegistrationTypeNames)."""
        from esp.program.models import RegistrationType

        RegistrationType.objects.get_or_create(name='Applied')
        field = self._program_form().fields['display_registration_names']
        self.assertIn('All', dict(field.choices))
        self.assertIn('Applied', dict(field.choices))
        # 'All' covers the named ones, so it replaces them
        self.assertEqual(field.clean(['All', 'Applied']), ['All'])
        self.assertEqual(field.clean(['Applied']), ['Applied'])

    def test_the_all_sentinel_is_saved_as_json(self):
        save_form = self._program_form({'display_registration_names': ['All']})
        self.assertTrue(save_form.is_valid(), save_form.errors)
        save_form.save()
        self.assertEqual(
            Tag.getProgramTag('display_registration_names', self.program), '["All"]')

    def test_a_json_list_selection_is_saved_as_json(self):
        from esp.program.models import RegistrationType

        RegistrationType.objects.get_or_create(name='Applied')
        form = self._program_form()
        field = form.fields['display_registration_names']
        self.assertIsInstance(field, forms.MultipleChoiceField)
        self.assertNotIn('Enrolled', dict(field.choices),
                         "'Enrolled' is always included, so don't offer it")

        save_form = self._program_form({'display_registration_names': ['Applied']})
        self.assertTrue(save_form.is_valid(), save_form.errors)
        save_form.save()

        self.assertEqual(
            Tag.getProgramTag('display_registration_names', self.program), '["Applied"]')
        self.assertEqual(
            self._program_form().fields['display_registration_names'].initial, ['Applied'])

    def test_a_value_that_is_no_longer_offered_is_kept(self):
        """A stored value must survive the next save even if it is now unknown."""
        Tag.setTag('student_reg_records', self.program, 'no_such_record')
        form = self._program_form()
        self.assertIn('no_such_record',
                      dict(form.fields['student_reg_records'].choices))

        save_form = self._program_form({'student_reg_records': ['no_such_record']})
        self.assertTrue(save_form.is_valid(), save_form.errors)
        save_form.save()
        self.assertEqual(Tag.getProgramTag('student_reg_records', self.program),
                         'no_such_record')

    def test_catalog_sort_fields_rejects_unsortable_fields(self):
        from esp.program.models.class_ import CATALOG_UNSORTABLE_FIELDS

        unsortable = sorted(CATALOG_UNSORTABLE_FIELDS)[0]
        form = self._program_form({'catalog_sort_fields': 'category__symbol,-%s' % unsortable})
        self.assertFalse(form.is_valid())
        self.assertIn('catalog_sort_fields', form.errors)

        form = self._program_form({'catalog_sort_fields': 'category__symbol,-id'})
        self.assertTrue(form.is_valid(), form.errors)

    def test_catalog_sort_fields_rejects_fields_that_do_not_exist(self):
        for value in ('category__symbol, no_such_field', 'category__no_such_field', '--id'):
            with self.subTest(catalog_sort_fields=value):
                form = self._program_form({'catalog_sort_fields': value})
                self.assertFalse(form.is_valid())
                self.assertIn('catalog_sort_fields', form.errors)

        form = self._program_form({'catalog_sort_fields':
                                   'category, -category__symbol, timeblock, -earliest_start, _num_students, id'})
        self.assertTrue(form.is_valid(), form.errors)


class FormattedTagValueTest(SimpleTestCase):
    """
    Tests the settings whose value has to be in a particular format.

    Their consumers either fall back silently or log a warning when the value
    does not parse, so the format is checked on the settings form instead.
    """

    def _field(self, tags, key):
        return tags[key]['field']

    def test_switch_time_takes_a_24_hour_time(self):
        field = self._field(all_program_tags, 'switch_time_program_attendance')
        for value in ('00:00', '9:05', '13:30', '23:59'):
            field.clean(value)
        for value in ('24:00', '13:60', '1:30 pm', '13:30:00', 'noon'):
            with self.assertRaises(ValidationError, msg=value):
                field.clean(value)

    def test_switch_time_uses_a_time_input(self):
        field = self._field(all_program_tags, 'switch_time_program_attendance')
        self.assertEqual(field.widget.input_type, 'time')

    def test_switch_time_pads_the_hour(self):
        """A time input shows nothing unless the hour is zero padded, so a
        value saved before this was a picker still has to appear in it."""
        field = self._field(all_program_tags, 'switch_time_program_attendance')
        self.assertEqual(field.prepare_value('9:05'), '09:05')
        self.assertEqual(field.clean('9:05'), '09:05')
        for value in ('13:30', '', None):
            self.assertEqual(field.prepare_value(value), value)

    def test_home_pages_take_a_path_or_a_url(self):
        for value in ('/learn/index.html', '/', '/a/b?c=d#e',
                      'https://example.com/page', 'http://example.com'):
            validate_page_url(value)

    def test_home_pages_reject_values_that_would_not_redirect(self):
        # The value is put in an href, so it cannot carry spaces or markup
        for value in ('learn/index.html', 'www.example.com', 'javascript:alert(1)',
                      '/a b', '/a" onmouseover="x'):
            with self.assertRaises(ValidationError, msg=value):
                validate_page_url(value)

    def test_home_pages_reject_paths_that_lead_off_site(self):
        """A browser reads a second leading slash or backslash as a host."""
        for value in ('//attacker.example', '/\\attacker.example', '/a\\b'):
            with self.assertRaises(ValidationError, msg=value):
                validate_page_url(value)

    def test_all_three_home_page_tags_are_validated(self):
        for key in ('admin_home_page', 'teacher_home_page', 'student_home_page'):
            field = self._field(all_global_tags, key)
            with self.assertRaises(ValidationError, msg=key):
                field.clean('somewhere')
            self.assertEqual(field.clean(all_global_tags[key]['default'] or '/'),
                             all_global_tags[key]['default'] or '/')

    def test_analytics_id_takes_a_prefixed_measurement_id(self):
        field = self._field(all_global_tags, 'google_analytics_id')
        for value in ('G-PSW1MY7HB4', 'UA-123456-1', 'AW-12345'):
            field.clean(value)
        for value in ('PSW1MY7HB4', 'G PSW1MY7HB4',
                      '<script async src="https://www.googletagmanager.com">'):
            with self.assertRaises(ValidationError, msg=value):
                field.clean(value)


class MonthDayWidgetTest(TestCase):
    """
    Tests the widget for grade_increment_date.

    Its consumer parses the stored value as a full date and then replaces the
    year (see ESPUser.current_schoolyear), so the year is stored but not asked
    for.
    """

    def _field(self):
        return all_global_tags['grade_increment_date']['field']

    def test_the_year_is_not_offered(self):
        html = self._field().widget.render('grade_increment_date', None)
        self.assertIn('name="grade_increment_date_month"', html)
        self.assertIn('name="grade_increment_date_day"', html)
        self.assertNotIn('name="grade_increment_date_year"', html)

    def test_a_month_and_day_still_make_a_full_date(self):
        """The stored value has to be one strptime('%Y-%m-%d') can read."""
        import datetime

        field = self._field()
        value = field.widget.value_from_datadict(
            {'grade_increment_date_month': '7', 'grade_increment_date_day': '31'},
            {}, 'grade_increment_date')
        cleaned = field.clean(value)
        self.assertEqual((cleaned.month, cleaned.day), (7, 31))
        self.assertEqual(
            datetime.datetime.strptime(str(cleaned), '%Y-%m-%d').date(), cleaned)

    def test_a_submitted_querydict_is_read(self):
        """A real POST is a QueryDict, whose values are stored as lists."""
        from django.http import QueryDict

        field = self._field()
        data = QueryDict(
            'grade_increment_date_month=7&grade_increment_date_day=31')
        cleaned = field.clean(field.widget.value_from_datadict(
            data, {}, 'grade_increment_date'))
        self.assertEqual((cleaned.month, cleaned.day), (7, 31))

    def test_a_saved_date_is_stored_the_way_its_consumer_reads_it(self):
        from esp.program.forms import TagSettingsForm
        import datetime

        form = TagSettingsForm({'grade_increment_date_month': '8',
                                'grade_increment_date_day': '1'})
        self.assertTrue(form.is_valid(), form.errors)
        form.save()

        stored = Tag.getTag('grade_increment_date')
        self.assertEqual(
            datetime.datetime.strptime(stored, '%Y-%m-%d').date(),
            datetime.date(MonthDayWidget().year, 8, 1))

    def test_the_year_matches_the_default(self):
        """So that saving an unchanged value still counts as the default."""
        self.assertEqual(MonthDayWidget().year,
                         all_global_tags['grade_increment_date']['default'].year)


class HiddenTagRowTest(ProgramFrameworkTest):
    """
    Tests the rows for tags the program tag form hides.

    Class registration tags whose field is not in the teacher registration form
    get a HiddenInput, which still has to submit the tag's current value, but
    must not leave a blank row in the table.
    """

    def setUp(self):
        super().setUp()
        self.assertTrue(
            self.client.login(username=self.admins[0].username, password='password'),
            'Could not login as %s' % self.admins[0].username)

    def _page(self):
        url = '/manage/%s/tags/' % self.program.getUrlBase()
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200, 'GET %s' % url)
        return str(response.content, encoding='UTF-8')

    def test_hidden_tags_are_still_submitted(self):
        """Dropping the input would make the next save clear the tag."""
        from esp.program.modules.forms.admincore import ProgramTagSettingsForm

        form = ProgramTagSettingsForm(program=self.program)
        hidden = [key for key, field in form.fields.items()
                  if isinstance(field.widget, forms.HiddenInput)]
        self.assertTrue(hidden, 'No class registration tags were hidden')

        content = self._page()
        for key in hidden:
            self.assertIn('name="%s"' % key, content)

    def test_hidden_tags_do_not_leave_a_blank_row(self):
        rows = re.findall(r'<tr([^>]*)>\s*<td[^>]*>\s*<input type="hidden"', self._page())
        self.assertTrue(rows, 'No hidden tag rows were rendered')
        for attrs in rows:
            self.assertIn('d-none', attrs)


class HideFieldsSelectorTest(ProgramFrameworkTest):
    """
    Tests the two-column selector for the *_hide_fields settings.

    It is the admin's FilteredSelectMultiple, which only works if the page
    serves the JS and CSS it expects, none of which the admin site is doing
    for us out here.
    """

    PROFILE_TAGS = (
        'teacher_profile_hide_fields', 'student_profile_hide_fields',
        'volunteer_profile_hide_fields', 'educator_profile_hide_fields',
        'guardian_profile_hide_fields',
    )

    def setUp(self):
        super().setUp()
        self.assertTrue(
            self.client.login(username=self.admins[0].username, password='password'),
            'Could not login as %s' % self.admins[0].username)

    def _page(self, url):
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200, 'GET %s' % url)
        return str(response.content, encoding='UTF-8')

    def test_hide_fields_tags_use_the_two_column_selector(self):
        from django.contrib.admin.widgets import FilteredSelectMultiple
        from esp.program.forms import TagSettingsForm
        from esp.program.modules.forms.admincore import ProgramTagSettingsForm

        checks = [(TagSettingsForm(), self.PROFILE_TAGS),
                  (ProgramTagSettingsForm(program=self.program), ('teacherreg_hide_fields',))]
        for form, keys in checks:
            for key in keys:
                self.assertIsInstance(form.fields[key].widget, FilteredSelectMultiple, key)

    def test_the_pages_serve_what_the_widget_needs(self):
        """Without any one of these the selector silently stays a plain select."""
        for url in ('/manage/tags/', '/manage/%s/tags/' % self.program.getUrlBase()):
            content = self._page(url)
            for asset in ('admin/js/SelectFilter2.js',   # from {{ form.media }}
                          'admin/css/widgets.css',
                          '/media/styles/admin_selector.css',
                          '/jsi18n/'):                   # gettext() and interpolate()
                self.assertIn(asset, content, '%s is missing from %s' % (asset, url))

    def test_the_selector_is_rendered(self):
        content = self._page('/manage/tags/')
        for key in self.PROFILE_TAGS:
            self.assertRegex(
                content, r'<select[^>]*name="%s"[^>]*class="selectfilter"' % key)


class VisibleIfTest(TestCase):
    """
    Tests the 'visible_if' tag entry, which leaves a setting off the page when
    it does not currently apply.

    fruitsalad_sounds is the only user-facing tag in the theme category, so
    hiding it hides that section of the page.
    """

    KEY = 'fruitsalad_sounds'

    def _global_form(self, data=None):
        from esp.program.forms import TagSettingsForm
        return TagSettingsForm(data)

    def _set_theme(self, name):
        Tag.setTag('current_theme_name', value=name)

    def test_the_setting_is_offered_on_its_own_theme(self):
        self._set_theme('fruitsalad')
        form = self._global_form()
        self.assertIn(self.KEY, form.fields)
        self.assertIn('theme', form.categories)

    def test_the_setting_and_its_section_are_gone_on_another_theme(self):
        self._set_theme('bigpicture')
        form = self._global_form()
        self.assertNotIn(self.KEY, form.fields)
        self.assertNotIn('theme', form.categories,
                         'The theme section has nothing left to show')

    def test_a_hidden_tag_keeps_its_value_when_the_page_is_saved(self):
        """A tag that is not on the page is not submitted, so saving the page
        must leave it alone rather than read it as empty and unset it."""
        self._set_theme('fruitsalad')
        save_form = self._global_form({self.KEY: 'on'})
        self.assertTrue(save_form.is_valid(), save_form.errors)
        save_form.save()
        self.assertTrue(Tag.getBooleanTag(self.KEY))

        self._set_theme('bigpicture')
        save_form = self._global_form({})
        self.assertTrue(save_form.is_valid(), save_form.errors)
        save_form.save()
        self.assertTrue(Tag.getBooleanTag(self.KEY),
                        'Saving the page cleared a tag it does not show')

    def test_a_tag_without_the_entry_is_always_visible(self):
        self.assertTrue(is_visible(all_global_tags['full_group_name'],
                                   'full_group_name'))

    def test_the_entry_decides_visibility(self):
        self.assertFalse(is_visible({'visible_if': lambda key, program: False},
                                    'whatever'))
        self.assertTrue(is_visible({'visible_if': lambda key, program: True},
                                   'whatever'))


class NavIconsToBootstrapIconsMigrationTest(TestCase):
    """The data migration that converts saved Glyphicon nav icons."""

    def setUp(self):
        self.migration = importlib.import_module(
            'esp.tagdict.migrations.0002_nav_icons_to_bootstrap_icons')

    def _convert(self, value):
        Tag.objects.filter(key='theme_template_control').delete()
        Tag.objects.create(key='theme_template_control', value=value)
        self.migration.convert_nav_icons(apps, None)
        return Tag.objects.get(key='theme_template_control').value

    def test_converts_glyphicons_and_keeps_the_rest(self):
        links = [{'text': t, 'link': '/', 'icon': icon} for t, icon in [
            ('renamed', 'home'), ('pair', 'star'), ('pair', 'star-empty'),
            ('same name', 'menu-down'), ('shared', 'envelope'), ('unmatched', 'king'),
            ('none', '')]]
        data = {'full_group_name': 'Splash', 'nav_structure': [
            {'header': 'Learn', 'header_link': '/learn', 'links': links}]}
        result = json.loads(self._convert(json.dumps(data)))
        self.assertEqual(result['full_group_name'], 'Splash')
        self.assertEqual([link['icon'] for link in result['nav_structure'][0]['links']],
                         ['house', 'star-fill', 'star', 'chevron-down', 'envelope', 'king', ''])

    def test_leaves_unexpected_values_alone(self):
        for value in ['not json', '{}', '{"nav_structure": "oops"}',
                      '{"nav_structure": [{"header": "x"}]}']:
            self.assertEqual(self._convert(value), value)

    def test_skips_non_string_icons(self):
        links = [{'text': 'list', 'link': '/', 'icon': []},
                 {'text': 'dict', 'link': '/', 'icon': {}},
                 {'text': 'renamed', 'link': '/', 'icon': 'home'}]
        result = json.loads(self._convert(json.dumps({'nav_structure': [
            {'header': 'Learn', 'header_link': '/learn', 'links': links}]})))
        self.assertEqual([link['icon'] for link in result['nav_structure'][0]['links']],
                         [[], {}, 'house'])

    def test_every_target_is_a_bootstrap_icon(self):
        icons = bootstrap_icons()
        self.assertTrue(icons, 'bootstrap-icons npm package is not installed')
        missing = sorted(set(self.migration.GLYPHICON_TO_BOOTSTRAP_ICON.values()) - set(icons))
        self.assertEqual(missing, [])
