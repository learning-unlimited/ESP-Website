import datetime
import importlib
import json
import re
from unittest import mock

from django import forms
from django.core import mail
from django.contrib.auth import logout, login, authenticate
from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import Group
from django.db.models import Q
from django.test.client import Client, RequestFactory
from django.http import HttpRequest
from django.conf import settings
from django.urls import reverse
from django.utils.encoding import force_bytes, force_str
from django.utils.functional import SimpleLazyObject
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode

from esp.middleware import ESPError
from esp.program.models import RegistrationProfile, Program
from esp.program.tests import ProgramFrameworkTest
from esp.tagdict.models import Tag
from esp.tests.util import CacheFlushTestCase as TestCase, user_role_setup
from esp.users.controllers.merge import merge_users
from esp.users.forms.password_reset import PasswordResetForm
from esp.users.forms.user_reg import AwaitingActivationEmailForm, ValidHostEmailField
from esp.users.models import (
    User,
    ESPUser,
    AnonymousESPUser,
    UserForwarder,
    StudentInfo,
    Permission,
    Record,
    RecordType,
    PersistentQueryFilter,
    DBList,
    PendingActivation,
)
from esp.users.forms.user_profile import StudentProfileForm
from esp.users.tokens import account_activation_token

class ESPUserTest(TestCase):
    def setUp(self):
        self.factory = RequestFactory()
        user_role_setup()

    def testDelete(self):
        # Create a user and a permission
        self.user, created = ESPUser.objects.get_or_create(username='forgetful')
        self.permission, created = Permission.objects.get_or_create(user=self.user, permission_type='Administer')
        # Save the ID and then delete the user
        uid = self.user.id
        self.user.delete()
        # Make sure it's gone.
        self.assertTrue( User.objects.filter(id=uid).count() == 0 )
        self.assertTrue( ESPUser.objects.filter(id=uid).count() == 0 )
        self.assertTrue( Permission.objects.filter(user=uid).count() == 0 )

    def testMorph(self):
        class scratchDict(dict):
            def cycle_key(self):
                pass
            def flush(self):
                keys = list(self.keys())
                for i in keys:
                    del self[i]

        # Make up a fake request object
        request = self.factory.get('/')
        request.session = scratchDict()
        request.backend = 'esp.utils.auth_backend.ESPAuthBackend'
        request.user = None

        # Create a couple users and give them roles
        self.user, created = ESPUser.objects.get_or_create(username='forgetful')
        self.user.makeRole('Administrator')

        self.basic_user, created = ESPUser.objects.get_or_create(username='simple_student')
        self.basic_user.makeRole('Student')

        self.user.backend = request.backend
        self.basic_user.backend = request.backend

        login(request, self.user)
        self.assertEqual(request.user, self.user, f"Failed to log in as '{self.user}'")

        request.user.switch_to_user(request, self.basic_user, None, None)
        self.assertEqual(request.user, self.basic_user, f"Failed to morph into '{self.basic_user}'")

        request.user.switch_back(request)
        self.assertEqual(request.user, self.user, f"Failed to morph back into '{self.user}'")

        blocked_illegal_morph = True
        try:
            request.user.switch_to_user(request, self.basic_user, None, None)
            self.assertEqual(request.user, self.basic_user, f"Failed to morph into '{self.basic_user}'")
        except ESPError():
            blocked_illegal_morph = True

        self.assertTrue(blocked_illegal_morph, "User '%s' was allowed to morph into an admin!")

    def testGradeChange(self):
        # Create the admin user
        adminUser, c1 = ESPUser.objects.get_or_create(username='admin')
        adminUser.set_password('password')
        adminUser.makeAdmin()
        # Create the student user
        studentUser, c2 = ESPUser.objects.get_or_create(username='student')
        # Make it a student
        studentUser.makeRole("Student")
        # Give it a starting grade
        student_studentinfo = StudentInfo(user=studentUser, graduation_year=ESPUser.YOGFromGrade(9))
        student_studentinfo.save()
        student_regprofile = RegistrationProfile(user=studentUser, student_info=student_studentinfo, most_recent_profile=True)
        student_regprofile.save()
        # Check that the grade starts at 9
        self.assertTrue(studentUser.getGrade() == 9)

        # Login the admin
        self.assertTrue(self.client.login(username="admin", password="password"))

        testGrade = 11
        curYear = ESPUser.current_schoolyear()
        gradYear = curYear + (12 - testGrade)
        self.client.post("/manage/userview", {"username": "student", "graduation_year": gradYear})
        self.assertTrue(studentUser.getGrade() == testGrade, f"Grades don't match: {studentUser.getGrade()} {testGrade}")

        # Clean up
        if (c1):
            adminUser.delete()
        if (c2):
            studentUser.delete()

    def testUnsubscribe(self):
        """Test that unsubscribe links work for usernames with special characters."""
        test_usernames = [
            'testuser',       # Alpha
            'test:user',      # Colon (the original breaker)
            'test user',      # Space
            'test!user',      # Exclamation
            'test.user@ext',  # Dot/At/Plus (common in email-y usernames)
            'test+user'
        ]

        for username in test_usernames:
            user = ESPUser.objects.create(username=username)
            try:
                link = user.unsubscribe_link()
                self.assertTrue(link.startswith('/myesp/unsubscribe/') or link.startswith('/unsubscribe/'))

                # Extract token and verify it works
                # URL pattern is ^unsubscribe/(?P<username>[^/]+)/(?P<token>[\w.:\-_=]+)/$
                # So link ends with /token/
                parts = [p for p in link.split('/') if p]
                token = parts[-1]

                self.assertTrue(user.check_token(token),
                                f"Token check failed for username: {username}")
            finally:
                user.delete()

    def test_db_list_count_cache_invalidated_on_user_save(self):
        ESPUser.objects.create(username='dblist_before_1')
        ESPUser.objects.create(username='dblist_before_2')

        baseline = DBList(key='all-users', QObject=Q(id__gt=0)).count()

        ESPUser.objects.create(username='dblist_after_3')

        # Use a fresh DBList instance so the result must come from cache or DB.
        refreshed = DBList(key='all-users', QObject=Q(id__gt=0)).count()

        self.assertEqual(refreshed, baseline + 1)

    def test_sort_key_normal_user_greater_than_anon(self):
        anon_user = AnonymousESPUser()
        user = ESPUser(username="t", first_name="Smith", last_name="Michael")
        self.assertGreater(user, anon_user)

    def test_sort_key_alphabetical_order(self):
        user_m = ESPUser(username="t1", first_name="Smith", last_name="Michael")
        user_z = ESPUser(username="t2", first_name="Adam", last_name="Zebra")
        self.assertLess(user_m, user_z)

    def test_sort_key_same_last_name(self):
        user_s = ESPUser(username="t1", first_name="Smith", last_name="Michael")
        user_a = ESPUser(username="t2", first_name="Adam", last_name="Michael")
        self.assertLess(user_a, user_s)

    def test_sort_key_none_name_same_sort_position(self):
        user1 = ESPUser(username="t1", first_name=None, last_name=None)
        user2 = ESPUser(username="t2", first_name="", last_name="")
        self.assertFalse(user1 < user2)
        self.assertFalse(user2 < user1)

    def test_sort_key_case_insensitive_same_sort_position(self):
        user_lower = ESPUser(username="t1", first_name="smith", last_name="michael")
        user_upper = ESPUser(username="t2", first_name="Smith", last_name="Michael")
        self.assertFalse(user_lower < user_upper)
        self.assertFalse(user_upper < user_lower)

    def test_sort_key_compare_with_non_user(self):
        user = ESPUser(username="t", first_name="Smith", last_name="Michael")
        self.assertFalse(user == "string") # Django Model.__eq__ returns False, does not raise
        with self.assertRaises(TypeError): # ordering operators raise TypeError for non-BaseESPUser
            _ = user > "string"
        with self.assertRaises(TypeError):
            _ = user < "string"

class UnsubscribeViewTest(TestCase):
    """Unsubscribing must be authorized before the account is deactivated."""

    def setUp(self):
        super().setUp()
        user_role_setup()
        self.user = ESPUser.objects.create(username='unsubme', email='unsubme@example.com')
        self.user.set_password('password')
        self.user.save()
        # the token is the part of the unsubscribe link after the username
        self.token = [part for part in self.user.unsubscribe_link().split('/') if part][-1]
        self.bad_token = 'not-a-real-token'

    def oneclick_url(self, token):
        return reverse('unsubscribe_oneclick', kwargs={'username': self.user.username, 'token': token})

    def confirm_url(self, token):
        return reverse('unsubscribe', kwargs={'username': self.user.username, 'token': token})

    def login_as_someone_else(self):
        other = ESPUser.objects.create(username='someoneelse')
        other.set_password('password')
        other.save()
        self.assertTrue(self.client.login(username='someoneelse', password='password'))

    def assertStillActive(self):
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_active)

    def test_oneclick_with_invalid_token_does_not_deactivate(self):
        response = self.client.post(self.oneclick_url(self.bad_token),
                                    {'List-Unsubscribe': 'One-Click'})
        # ESPError returns 500
        self.assertEqual(response.status_code, 500)
        self.assertStillActive()

    def test_oneclick_ignores_the_session_of_a_logged_in_user(self):
        # the one-click endpoint is CSRF-exempt, so a session must not
        # authorize it -- any website could forge that POST
        self.assertTrue(self.client.login(username='unsubme', password='password'))
        response = self.client.post(self.oneclick_url(self.bad_token),
                                    {'List-Unsubscribe': 'One-Click'})
        self.assertEqual(response.status_code, 500)
        self.assertStillActive()

    def test_oneclick_without_the_one_click_body_does_not_deactivate(self):
        response = self.client.post(self.oneclick_url(self.token))
        self.assertEqual(response.status_code, 500)
        self.assertStillActive()

    def test_oneclick_with_valid_token_deactivates(self):
        response = self.client.post(self.oneclick_url(self.token),
                                    {'List-Unsubscribe': 'One-Click'})
        self.assertEqual(response.status_code, 200)
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)

        # the token stays valid for its lifetime, but a deactivated account
        # can't be unsubscribed again
        response = self.client.post(self.oneclick_url(self.token),
                                    {'List-Unsubscribe': 'One-Click'})
        self.assertEqual(response.status_code, 500)

    def test_confirm_post_with_invalid_token_does_not_deactivate(self):
        response = self.client.post(self.confirm_url(self.bad_token),
                                    {'List-Unsubscribe': 'One-Click'})
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse('login'), response['Location'])
        self.assertStillActive()

    def test_confirm_post_by_a_different_user_does_not_deactivate(self):
        self.login_as_someone_else()
        response = self.client.post(self.confirm_url(self.bad_token),
                                    {'List-Unsubscribe': 'One-Click'})
        self.assertEqual(response.status_code, 500)
        self.assertStillActive()

    def test_a_different_user_cannot_spend_someone_elses_token(self):
        # they are told to log out rather than handed a confirmation page for
        # an account that isn't theirs
        self.login_as_someone_else()
        response = self.client.post(self.confirm_url(self.token),
                                    {'List-Unsubscribe': 'One-Click'})
        self.assertEqual(response.status_code, 500)
        self.assertStillActive()

    def test_valid_token_shows_confirmation_page_without_deactivating(self):
        response = self.client.get(self.confirm_url(self.token))
        self.assertEqual(response.status_code, 200)
        self.assertStillActive()

    def test_confirm_post_with_valid_token_deactivates(self):
        response = self.client.post(self.confirm_url(self.token),
                                    {'List-Unsubscribe': 'One-Click'})
        self.assertEqual(response.status_code, 200)
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)

    def test_logged_in_user_can_confirm_without_a_token(self):
        self.assertTrue(self.client.login(username='unsubme', password='password'))
        response = self.client.post(self.confirm_url(self.bad_token),
                                    {'List-Unsubscribe': 'One-Click'})
        self.assertEqual(response.status_code, 200)
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)

class PasswordRecoveryTest(TestCase):
    """Test password recovery using Django's built-in token generator.

    Tokens are computed via HMAC from user data and are never stored in the
    database.
    """
    @classmethod
    def setUpTestData(cls):
        cls.user, _ = ESPUser.objects.get_or_create(username='forgetful')
        cls.user.set_password('forgotten_pw')
        cls.user.save()
        cls.other, _ = ESPUser.objects.get_or_create(username='innocent')
        cls.other.set_password('remembered_pw')
        cls.other.save()

    def setUp(self):
        # Refresh so tests that modify user/other don't affect the shared instances
        self.user.refresh_from_db()
        self.other.refresh_from_db()

    def test_run(self):
        from django.contrib.auth.tokens import default_token_generator
        from django.utils.http import urlsafe_base64_encode, urlsafe_base64_decode
        from django.utils.encoding import force_bytes

        # Both users can log in
        self.assertTrue(self.client.login(username='forgetful', password='forgotten_pw'),
                        "User forgetful cannot login")
        self.assertTrue(self.client.login(username='innocent', password='remembered_pw'),
                        "User innocent cannot login")

        # Generate a token for the user
        token = default_token_generator.make_token(self.user)
        uid = urlsafe_base64_encode(force_bytes(self.user.pk))

        # Token should be valid for the correct user
        self.assertTrue(default_token_generator.check_token(self.user, token),
                        "Token should be valid for the user it was generated for")

        # Token should NOT be valid for a different user
        self.assertFalse(default_token_generator.check_token(self.other, token),
                         "Token should not be valid for a different user")

        # Use the token to reset the password via the view
        reset_url = '/myesp/resetpassword/%s/%s/' % (uid, token)
        response = self.client.get(reset_url)
        # Django's PasswordResetConfirmView redirects to set-password URL
        # after validating the token on GET
        self.assertIn(response.status_code, [200, 302],
                      "Password reset confirm page should load successfully")

        # After password change, old token should be invalid
        self.user.set_password('new_pw')
        self.user.save()
        self.assertFalse(default_token_generator.check_token(self.user, token),
                         "Token should be invalid after password change")

        # New password works
        self.assertTrue(self.client.login(username='forgetful', password='new_pw'),
                        "User forgetful cannot login with new password")

        # Other user's password is unaffected
        self.assertTrue(self.client.login(username='innocent', password='remembered_pw'),
                        "User innocent's old password no longer works")


class PasswordResetFormTest(TestCase):
    """Validation errors shown by the 'forgot your password' request form."""
    @classmethod
    def setUpTestData(cls):
        cls.user, _ = ESPUser.objects.get_or_create(
            username='forgetful', defaults={'email': 'forgetful@example.org'})

    def test_blank_form_asks_for_something(self):
        form = PasswordResetForm(data={'email': '', 'username': ''})
        self.assertFalse(form.is_valid())
        self.assertEqual(form.non_field_errors(), ["You need to specify something."])
        self.assertNotIn('email', form.errors)
        self.assertNotIn('username', form.errors)

    def test_unknown_email_shows_only_email_error(self):
        form = PasswordResetForm(data={'email': 'nobody@example.org', 'username': ''})
        self.assertFalse(form.is_valid())
        self.assertEqual(form.errors['email'], ['No user has email nobody@example.org'])
        self.assertNotIn('username', form.errors)
        self.assertEqual(form.non_field_errors(), [])

    def test_unknown_username_shows_only_username_error(self):
        form = PasswordResetForm(data={'email': '', 'username': 'nobody'})
        self.assertFalse(form.is_valid())
        self.assertEqual(form.errors['username'], ["User 'nobody' does not exist."])
        self.assertNotIn('email', form.errors)
        self.assertEqual(form.non_field_errors(), [])

    def test_malformed_email_does_not_ask_for_something(self):
        form = PasswordResetForm(data={'email': 'not-an-email', 'username': ''})
        self.assertFalse(form.is_valid())
        self.assertIn('email', form.errors)
        self.assertEqual(form.non_field_errors(), [])

    def test_known_email_is_valid(self):
        form = PasswordResetForm(data={'email': 'FORGETFUL@example.org', 'username': ''})
        self.assertTrue(form.is_valid())
        self.assertEqual(form.cleaned_data['username'], '')

    def test_known_username_is_valid(self):
        form = PasswordResetForm(data={'email': '', 'username': 'forgetful'})
        self.assertTrue(form.is_valid())
        self.assertEqual(form.cleaned_data['username'], 'forgetful')

    def test_view_does_not_show_contradictory_errors(self):
        response = self.client.post('/myesp/passwdrecover/',
                                    {'email': 'nobody@example.org', 'username': ''})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'No user has email nobody@example.org')
        self.assertNotContains(response, 'You need to specify something.')

class TeacherInfo__validationtest(TestCase):
    def setUp(self):
        Tag.setTag('teacher_shirt_sizes', value='XS, S, M, L, XL, XXL')
        Tag.setTag('student_shirt_sizes', value='XS, S, M, L, XL, XXL')
        Tag.setTag('volunteer_shirt_sizes', value='XS, S, M, L, XL, XXL')
        Tag.setTag('shirt_types', value='Straight cut, Fitted cut')
        self.user, created = ESPUser.objects.get_or_create(username='teacherinfo_teacher')
        self.user.profile = self.user.getLastProfile()
        self.info_data = {
            'graduation_year': '2000',
            'major': 'Underwater Basket Weaving',
            'shirt_size': 'XXL',
            'shirt_type': 'Straight cut'
        }

    def useData(self, data):
        from esp.users.models import TeacherInfo
        from esp.users.forms.user_profile import TeacherInfoForm
        # Stuff data into the form and check validation.
        tif = TeacherInfoForm(data)
        self.assertTrue(tif.is_valid())
        # Check that form data copies correctly into the model
        ti = TeacherInfo.addOrUpdate(self.user, self.user.getLastProfile(), tif.cleaned_data)

        def is_int(i):
            try:
                int(i)
                return True
            except (ValueError, TypeError):
                return False

        # There's some data-cleaning going on here, so
        # ti.graduation_year may have been edited to drop
        # invalid values.
        self.assertTrue(ti.graduation_year.strip() == tif.cleaned_data['graduation_year'].strip()
                        or (ti.graduation_year.strip() == "N/A"
                            and not (is_int(tif.cleaned_data['graduation_year'].strip())
                                 or tif.cleaned_data['graduation_year'].strip() == 'G')))

        # Check that model data copies correctly back to the form
        tifnew = TeacherInfoForm(ti.updateForm({}))

        # split values from dropdown widget of affiliation
        affiliation_dropdown_widget = tifnew.fields['affiliation'].widget
        affiliation_values = affiliation_dropdown_widget.decompress(tifnew.data['affiliation'])
        tifnew.data['affiliation_0'] = affiliation_values[0]
        tifnew.data['affiliation_1'] = affiliation_values[1]
        del tifnew.data['affiliation']

        self.assertTrue(tifnew.is_valid())

        # This one should be an exact match
        self.assertTrue(tifnew.cleaned_data['graduation_year'] == ti.graduation_year)

    def testUndergrad(self):
        self.info_data['graduation_year'] = '2000'
        self.info_data['affiliation_0'] = 'Undergrad'
        self.info_data['affiliation_1'] = ''
        self.useData( self.info_data )
    def testGrad(self):
        self.info_data['graduation_year'] = ' G'
        self.info_data['affiliation_0'] = 'Grad'
        self.info_data['affiliation_1'] = ''
        self.useData( self.info_data )
    def testPostdoc(self):
        self.info_data['graduation_year'] = ''
        self.info_data['affiliation_0'] = 'Postdoc'
        self.info_data['affiliation_1'] = ''
        self.useData(self.info_data)
    def testOther(self):
        self.info_data['graduation_year'] = ''
        self.info_data['affiliation_0'] = 'Other'
        self.info_data['affiliation_1'] = 'Professor'
        self.useData( self.info_data )
        self.info_data['graduation_year'] = 'N/A'
        self.info_data['affiliation_0'] = 'None'
        self.info_data['affiliation_1'] = 'other school'
        self.useData( self.info_data )

class ValidHostEmailFieldTest(TestCase):
    def testCleaningKnownDomains(self):
        # Hardcoding 'esp.mit.edu' here might be a bad idea
        # But at least it verifies that A records work in place of MX
        for domain in [ 'esp.mit.edu', 'gmail.com', 'yahoo.com' ]:
            self.assertTrue( ValidHostEmailField().clean( f'fakeaddress@{domain}' ) == f'fakeaddress@{domain}' )
    def testFakeDomain(self):
        # If we have an internet connection, bad domains raise ValidationError.
        # This should be the *only* kind of error we ever raise!
        try:
            ValidHostEmailField().clean( 'fakeaddress@idontex.ist' )
        except forms.ValidationError:
            pass

class UserForwarderTest(TestCase):
    def setUp(self):
        self.ua, created = ESPUser.objects.get_or_create(username='forward_a')
        self.ub, created = ESPUser.objects.get_or_create(username='forward_b')
        self.uc, created = ESPUser.objects.get_or_create(username='forward_c')
        self.users = [self.ua, self.ub, self.uc]
    def test_run(self):
        def fwd_info(user):
            return f'{user.username} forwards by: {UserForwarder._get_forwarder(user)}'
        # Ensure that users have no forwarders by default
        for user in self.users:
            self.assertTrue(UserForwarder.follow(user) == (user, False), fwd_info(user))
        # Try forwarding B --> C
        # Expect (A), (B --> C)
        UserForwarder.forward(self.ub, self.uc)
        self.assertTrue(UserForwarder.follow(self.ua) == (self.ua, False), fwd_info(self.ua))
        self.assertTrue(UserForwarder.follow(self.ub) == (self.uc, True), fwd_info(self.ub))
        self.assertTrue(UserForwarder.follow(self.uc) == (self.uc, False), fwd_info(self.uc))
        # Try forwarding A --> B
        # Expect (A --> C), (B --> C)
        UserForwarder.forward(self.ua, self.ub)
        self.assertTrue(UserForwarder.follow(self.ua) == (self.uc, True), fwd_info(self.ua))
        self.assertTrue(UserForwarder.follow(self.ub) == (self.uc, True), fwd_info(self.ub))
        self.assertTrue(UserForwarder.follow(self.uc) == (self.uc, False), fwd_info(self.uc))
        # Try forwarding C --> B
        # Expect (A --> B), (C --> B)
        UserForwarder.forward(self.uc, self.ub)
        self.assertTrue(UserForwarder.follow(self.ua) == (self.ub, True), fwd_info(self.ua))
        self.assertTrue(UserForwarder.follow(self.ub) == (self.ub, False), fwd_info(self.ub))
        self.assertTrue(UserForwarder.follow(self.uc) == (self.ub, True), fwd_info(self.uc))
    def test_merge_users(self):
        # Merge A (which forwards to C) into B; A must still end up forwarded.
        UserForwarder.forward(self.ua, self.uc)
        merge_users(self.ub, self.ua)
        ua = ESPUser.objects.get(pk=self.ua.pk)
        self.assertEqual(UserForwarder.follow(ua), (self.uc, True))

    def test_merge_self_raises(self):
        with self.assertRaises(ValueError):
            merge_users(self.ua, self.ua)


class MergeAccountsTest(TestCase):
    def setUp(self):
        user_role_setup()
        self.admin, _ = ESPUser.objects.get_or_create(username='merge_admin')
        self.admin.set_password('password')
        self.admin.save()
        self.admin.makeAdmin()
        self.target, _ = ESPUser.objects.get_or_create(username='merge_target')

    def test_self_merge_rejected_by_form(self):
        from esp.users.forms.merge import UserMergeForm
        form = UserMergeForm({
            'absorber': str(self.target.id),
            'absorbee': str(self.target.id),
            'forward': True,
            'deactivate': False,
        })
        self.assertFalse(form.is_valid())
        self.assertIn('Source and target accounts cannot be the same.', form.non_field_errors())

    def test_self_merge_rejected_by_view(self):
        self.assertTrue(self.client.login(username=self.admin.username, password='password'))
        response = self.client.post('/manage/mergeaccounts/', {
            'absorber': str(self.target.id),
            'absorbee': str(self.target.id),
            'forward': 'on',
        })
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'users/merge_accounts.html')
        self.assertTemplateNotUsed(response, 'users/merge_success.html')
        self.assertContains(response, 'Source and target accounts cannot be the same.')
        self.assertTrue(ESPUser.objects.get(pk=self.target.pk).is_active)

class MakeAdminTest(TestCase):
    def setUp(self):
        self.user, created = ESPUser.objects.get_or_create(username='admin_test')
        self.user.is_staff = False
        self.user.is_superuser = False
        self.target_user, created2 = ESPUser.objects.get_or_create(username='target_user')
        self.target_user.is_staff = False
        self.target_user.is_superuser = False
        user_role_setup()

    def test_run(self):
        # Make sure user starts off with no administrator privileges
        self.assertFalse(self.user.is_staff)
        self.assertFalse(self.user.is_superuser)
        self.assertFalse(self.user.groups.filter(name="Administrator").exists())

        # Now make admin_test into an admin using make_admin
        self.user.makeAdmin()

        # Make sure user now has administrator privileges
        self.assertTrue(self.user.is_staff)
        self.assertTrue(self.user.is_superuser)
        self.assertTrue(self.user.groups.filter(name="Administrator").exists())

        # Make sure that an unprivileged access to /myesp/makeadmin/ returns a redirect to the login page
        response = self.client.get('/myesp/makeadmin/')
        self.assertRedirects(response, '/accounts/login/?next=/myesp/makeadmin/')

        # Test the view using an admin user
        self.user.set_password('password')
        self.user.save()
        self.assertTrue(self.client.login(username=self.user.username, password='password'))
        # Test valid submission
        response = self.client.post('/myesp/makeadmin/', {'target_user': self.target_user.id})
        self.assertEqual(response.status_code, 200)
        # Check that it renders the same make_admin.html template (not the success template)
        self.assertTemplateUsed(response, 'users/make_admin.html')
        # Check that added_user is in the context
        self.assertEqual(response.context['added_user'], self.target_user)
        # Check that the banner text appears in the response
        self.assertContains(response, 'successfully made into an administrator')
        # Check that the form given back is clean
        self.assertIn('form', response.context)
        self.assertFalse(response.context['form'].is_bound)
        # Check that the target_user is actually an admin now
        self.assertTrue(ESPUser.objects.get(id=self.target_user.id).is_staff)
        self.assertTrue(ESPUser.objects.get(id=self.target_user.id).is_superuser)

class AjaxExistenceChecker(TestCase):
    """ Check that an Ajax view is there by trying to retrieve it and checking for the desired keys
        in the response.
    """
    def test_run(self):
        #   Quit if path and keys are not provided.  This ensures nothing will
        #   break if this is invoked without those attributes.
        if (not hasattr(self, 'path')) or (not hasattr(self, 'keys')):
            return

        response = self.client.get(self.path)
        for key in self.keys:
            self.assertContains(response, key, msg_prefix=f"Key {key} missing from Ajax response to {self.path}", status_code=200)

class AjaxScheduleExistenceTest(AjaxExistenceChecker, ProgramFrameworkTest):
    def test_run(self):
        self.path = f'/learn/{self.program.getUrlBase()}/ajax_schedule'
        self.keys = ['student_schedule_html']
        user=self.students[0]
        self.assertTrue(self.client.login(username=user.username, password='password'))
        super().test_run()

class AjaxScheduleNoScriptTest(ProgramFrameworkTest):
    """ The ajax_schedule view describes how to update the page with data;
        it must never return JavaScript for the browser to execute.
    """
    def test_payload_is_data_only(self):
        user = self.students[0]
        self.assertTrue(self.client.login(username=user.username, password='password'))
        response = self.client.get(f'/learn/{self.program.getUrlBase()}/ajax_schedule')
        self.assertEqual(response.status_code, 200)
        data = json.loads(response.content)

        self.assertNotIn('script', data)
        self.assertIn('student_schedule_html', data)
        self.assertIsInstance(data['links'], list)
        self.assertEqual([callback['name'] for callback in data['callbacks']],
                         ['student_schedule'])
        for link in data['links']:
            self.assertEqual(sorted(link.keys()), ['id', 'url'])

class AccountCreationTest(TestCase):

    def setUp(self):
        user_role_setup()

    def test_phase_1(self):
        #There's a tag that affects phase 1 so we put the tests into a function
        #and call it twice here
        Tag.setTag('ask_about_duplicate_accounts', value='true')
        self.phase_1()
        Tag.setTag('ask_about_duplicate_accounts', value='false')
        self.phase_1()


    def phase_1(self):
        """Testing the phase 1 of registration, the email address page"""
        #first try an email that shouldn't have an account
        #first without follow, to see that it redirects correctly
        response1 = self.client.post("/myesp/register/", data={"email":"tsutton125@gmail.com", "confirm_email":"tsutton125@gmail.com", "initial_role":"Teacher"})
        if not Tag.getBooleanTag('ask_about_duplicate_accounts'):
            self.assertTemplateUsed(response1, "registration/newuser.html")
            return

        self.assertRedirects(response1, "/myesp/register/information?email=tsutton125%40gmail.com&initial_role=Teacher")

        #next, make a user with that email and same initial role and try the same
        u=ESPUser.objects.create(email="tsutton125@gmail.com")
        u.makeRole("Teacher")
        response2 = self.client.post("/myesp/register/", data={"email":"tsutton125@gmail.com", "confirm_email":"tsutton125@gmail.com", "initial_role":"Teacher"}, follow=True)
        self.assertTemplateUsed(response2, 'registration/newuser_phase1.html')
        self.assertContains(response2, "do_reg_no_really")

        #test duplicate account detection with differing casing
        response2_case = self.client.post("/myesp/register/", data={"email":"TSUTTON125@GMAIL.COM", "confirm_email":"TSUTTON125@GMAIL.COM", "initial_role":"Teacher"}, follow=True)
        self.assertTemplateUsed(response2_case, 'registration/newuser_phase1.html')
        self.assertContains(response2_case, "do_reg_no_really")

        #check when there's a user awaiting activation
        #(the account is inactive with an outstanding PendingActivation row,
        #which is what registration leaves behind before the user clicks the
        #link in their activation email)
        u.is_active = False
        u.save()
        PendingActivation.objects.create(user=u)

        response3 = self.client.post("/myesp/register/", data={"email":"tsutton125@gmail.com", "confirm_email":"tsutton125@gmail.com", "initial_role":"Teacher"}, follow=True)
        self.assertTemplateUsed(response3, 'registration/newuser_phase1.html')
        self.assertContains(response3, "do_reg_no_really")

        #check awaiting activation duplicate detection with differing casing
        response3_case = self.client.post("/myesp/register/", data={"email":"TSUTTON125@GMAIL.COM", "confirm_email":"TSUTTON125@GMAIL.COM", "initial_role":"Teacher"}, follow=True)
        self.assertTemplateUsed(response3_case, 'registration/newuser_phase1.html')
        self.assertContains(response3_case, "do_reg_no_really")

        #check when you send do_reg_no_really it proceeds
        response4 = self.client.post("/myesp/register/", data={"email":"tsutton125@gmail.com", "confirm_email":"tsutton125@gmail.com", "initial_role":"Teacher", "do_reg_no_really":""}, follow=False)
        self.assertRedirects(response4, "/myesp/register/information?email=tsutton125%40gmail.com&initial_role=Teacher")
        response4 = self.client.post("/myesp/register/", data={"email":"tsutton125@gmail.com", "confirm_email":"tsutton125@gmail.com", "initial_role":"Teacher", "do_reg_no_really":""}, follow=True)
        self.assertContains(response4, "tsutton125@gmail.com")

    def test_phase_2(self):
        #similarly to phase_1, call helper function twice with tag settings
        Tag.setTag('require_email_validation', value='True')
        self.phase_2()
        Tag.setTag('require_email_validation', value='False')
        self.phase_2()

    def phase_2(self):
        """Testing phase 2, where user provides info, and we make the account"""

        url = "/myesp/register/"
        if Tag.getBooleanTag("ask_about_duplicate_accounts"):
            url+="information/"
        response = self.client.post(url,
                                   data={"username":"username",
                                         "password":"Str0ng!Pass",
                                         "confirm_password":"Str0ng!Pass",
                                         "first_name":"first",
                                         "last_name":"last",
                                         "email":"tsutton125@gmail.com",
                                         "confirm_email":"tsutton125@gmail.com",
                                         "initial_role":"Teacher"})

        #test that the user was created properly
        try:
            u=ESPUser.objects.get(username="username",
                                  first_name="first",
                                  last_name="last",
                                  email="tsutton125@gmail.com")
        except (ESPUser.DoesNotExist, ESPUser.MultipleObjectsReturned):
            self.fail("User not created correctly or created multiple times")

        if not Tag.getBooleanTag('require_email_validation'):
            return

        self.assertFalse(u.is_active)
        #the activation token is an HMAC and is never written to the database
        self.assertIsNone(re.search(r"_\d+$", u.password))
        self.assertTrue(PendingActivation.objects.filter(user=u).exists())

        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(len(mail.outbox[0].to), 1)
        self.assertEqual(mail.outbox[0].to[0], u.email)
        #note: will break if the activation email is changed too much
        match = re.search(r"/myesp/activate/(?P<uid>[0-9A-Za-z_\-]+)/(?P<token>[0-9A-Za-z\-]+)/",
                          mail.outbox[0].body)
        self.assertIsNotNone(match, "activation email is missing the uid/token link")
        self.assertEqual(force_str(urlsafe_base64_decode(match.group("uid"))), str(u.pk))
        self.assertTrue(account_activation_token.check_token(u, match.group("token")))

    def test_live_email_validation_endpoint(self):
        original_ask_about_duplicates = Tag._getTag('ask_about_duplicate_accounts')
        try:
            Tag.setTag('ask_about_duplicate_accounts', value='true')

            user = ESPUser.objects.create(username='livecheck', email='livecheck@example.com')
            user.makeRole('Teacher')

            taken_response = self.client.get('/myesp/register/check-email/', {
                'email': 'livecheck@example.com',
                'initial_role': 'Teacher',
            })
            self.assertEqual(taken_response.status_code, 200)
            taken_payload = json.loads(taken_response.content.decode('utf-8'))
            self.assertTrue(taken_payload['valid'])
            self.assertFalse(taken_payload['available'])
            self.assertTrue(taken_payload['message'])

            # Case-insensitive check for existing active account
            taken_case_response = self.client.get('/myesp/register/check-email/', {
                'email': 'LiveCheck@EXAMPLE.com',
                'initial_role': 'Teacher',
            })
            self.assertEqual(taken_case_response.status_code, 200)
            taken_case_payload = json.loads(taken_case_response.content.decode('utf-8'))
            self.assertTrue(taken_case_payload['valid'])
            self.assertFalse(taken_case_payload['available'])
            self.assertTrue(taken_case_payload['message'])

            # Case-insensitive check for pending account awaiting activation
            pending_user = ESPUser.objects.create(username='pendingcheck', email='pendingcheck@example.com', is_active=False)
            pending_user.makeRole('Teacher')
            PendingActivation.objects.create(user=pending_user)

            pending_case_response = self.client.get('/myesp/register/check-email/', {
                'email': 'PendingCheck@EXAMPLE.com',
                'initial_role': 'Teacher',
            })
            self.assertEqual(pending_case_response.status_code, 200)
            pending_case_payload = json.loads(pending_case_response.content.decode('utf-8'))
            self.assertTrue(pending_case_payload['valid'])
            self.assertFalse(pending_case_payload['available'])
            self.assertTrue(pending_case_payload['message'])

            no_role_response = self.client.get('/myesp/register/check-email/', {
                'email': 'newaddress@example.com',
                'initial_role': '',
            })
            self.assertEqual(no_role_response.status_code, 200)
            no_role_payload = json.loads(no_role_response.content.decode('utf-8'))
            self.assertTrue(no_role_payload['valid'])
            self.assertIsNone(no_role_payload['available'])
            self.assertEqual(no_role_payload['message'], '')

            invalid_response = self.client.get('/myesp/register/check-email/', {
                'email': 'invalid-email',
                'initial_role': 'Teacher',
            })
            self.assertEqual(invalid_response.status_code, 200)
            invalid_payload = json.loads(invalid_response.content.decode('utf-8'))
            self.assertFalse(invalid_payload['valid'])
            self.assertIsNone(invalid_payload['available'])

            free_response = self.client.get('/myesp/register/check-email/', {
                'email': 'newaddress@example.com',
                'initial_role': 'Teacher',
            })
            self.assertEqual(free_response.status_code, 200)
            free_payload = json.loads(free_response.content.decode('utf-8'))
            self.assertTrue(free_payload['valid'])
            self.assertTrue(free_payload['available'])
            self.assertEqual(free_payload['message'], '')
        finally:
            if original_ask_about_duplicates is None:
                Tag.unSetTag('ask_about_duplicate_accounts')
            else:
                Tag.setTag('ask_about_duplicate_accounts', value=original_ask_about_duplicates)

    def test_live_username_validation_endpoint(self):
        ESPUser.objects.create(username='AlreadyTaken123', password='password')

        taken_response = self.client.get('/myesp/register/check-username/', {
            'username': 'AlreadyTaken123',
        })
        self.assertEqual(taken_response.status_code, 200)
        taken_payload = json.loads(taken_response.content.decode('utf-8'))
        self.assertTrue(taken_payload['valid'])
        self.assertFalse(taken_payload['available'])
        self.assertTrue(taken_payload['message'])

        invalid_response = self.client.get('/myesp/register/check-username/', {
            'username': 'bad*name',
        })
        self.assertEqual(invalid_response.status_code, 200)
        invalid_payload = json.loads(invalid_response.content.decode('utf-8'))
        self.assertFalse(invalid_payload['valid'])
        self.assertIsNone(invalid_payload['available'])

        free_response = self.client.get('/myesp/register/check-username/', {
            'username': 'FreeName123',
        })
        self.assertEqual(free_response.status_code, 200)
        free_payload = json.loads(free_response.content.decode('utf-8'))
        self.assertTrue(free_payload['valid'])
        self.assertTrue(free_payload['available'])
        self.assertEqual(free_payload['message'], '')

    def test_live_password_validation_endpoint(self):
        invalid_response = self.client.get('/myesp/register/check-password/', {
            'password': 'short',
            'username': 'PasswordUser',
            'first_name': 'Test',
            'last_name': 'User',
        })
        self.assertEqual(invalid_response.status_code, 200)
        invalid_payload = json.loads(invalid_response.content.decode('utf-8'))
        self.assertFalse(invalid_payload['valid'])
        self.assertIsNone(invalid_payload['available'])
        self.assertTrue(invalid_payload['message'])

        valid_response = self.client.get('/myesp/register/check-password/', {
            'password': 'Str0ng!Pass',
            'username': 'PasswordUser',
            'first_name': 'Test',
            'last_name': 'User',
        })
        self.assertEqual(valid_response.status_code, 200)
        valid_payload = json.loads(valid_response.content.decode('utf-8'))
        self.assertTrue(valid_payload['valid'])
        self.assertTrue(valid_payload['available'])
        self.assertEqual(valid_payload['message'], '')

    def test_email_only_account_upgrade_case_insensitive(self):
        email_user = ESPUser.objects.create(
            username='email_user_upgrade',
            email='EmailOnlyUser@example.com',
            password='emailuser'
        )
        email_user.makeRole('Teacher')
        initial_user_count = ESPUser.objects.count()

        Tag.setTag('ask_about_duplicate_accounts', value='false')
        Tag.setTag('require_email_validation', value='false')

        response = self.client.post('/myesp/register/', data={
            'username': 'upgradeduser',
            'password': 'Str0ng!Pass',
            'confirm_password': 'Str0ng!Pass',
            'first_name': 'Upgraded',
            'last_name': 'User',
            'email': 'emailonlyuser@example.com',
            'confirm_email': 'emailonlyuser@example.com',
            'initial_role': 'Teacher'
        })
        self.assertEqual(response.status_code, 302)

        # Confirm no duplicate user was created and the original user was upgraded
        self.assertEqual(ESPUser.objects.count(), initial_user_count)
        email_user.refresh_from_db()
        self.assertEqual(email_user.username, 'upgradeduser')
        self.assertEqual(email_user.email, 'emailonlyuser@example.com')
        self.assertNotEqual(email_user.password, 'emailuser')
        self.assertTrue(email_user.check_password('Str0ng!Pass'))

    def test_email_only_account_upgrade_ambiguous_casing(self):
        user_upper = ESPUser.objects.create(
            username='legacy_upper',
            email='AmbiguousUser@example.com',
            password='emailuser'
        )
        user_upper.makeRole('Teacher')
        user_lower = ESPUser.objects.create(
            username='legacy_lower',
            email='ambiguoususer@example.com',
            password='emailuser'
        )
        user_lower.makeRole('Teacher')
        initial_user_count = ESPUser.objects.count()

        Tag.setTag('ask_about_duplicate_accounts', value='false')
        Tag.setTag('require_email_validation', value='false')

        response = self.client.post('/myesp/register/', data={
            'username': 'upgradedambiguous',
            'password': 'Str0ng!Pass',
            'confirm_password': 'Str0ng!Pass',
            'first_name': 'Ambiguous',
            'last_name': 'User',
            'email': 'ambiguoususer@example.com',
            'confirm_email': 'ambiguoususer@example.com',
            'initial_role': 'Teacher'
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(ESPUser.objects.count(), initial_user_count)

        user_lower.refresh_from_db()
        self.assertEqual(user_lower.username, 'upgradedambiguous')
        self.assertNotEqual(user_lower.password, 'emailuser')

        user_upper.refresh_from_db()
        self.assertEqual(user_upper.username, 'legacy_upper')
        self.assertEqual(user_upper.password, 'emailuser')

from esp.users.models import GradeChangeRequest


class TestChangeRequestModel(TestCase):

    def _create_change_request(self):
        student = ESPUser.objects.create_user('bobdobbs', first_name='bob', last_name='dobbs')
        change_request = GradeChangeRequest.objects.create(claimed_grade=12, grade_before_request=8,
                                                           reason="hello", requesting_student=student)
        return change_request

    def test_acknowledged_time_set(self):
        """ Tests assignment of current time to acknowledged_time when
        request approval flag is set"""
        change_request = self._create_change_request()
        self.assertIsNone(change_request.acknowledged_time)

        change_request.approved = True
        change_request.save()

        self.assertIsInstance(change_request.acknowledged_time, datetime.datetime)

    def test_acknowledged_time_not_set(self):
        """ Tests acknowledged_time not set if approved is None """
        change_request = self._create_change_request()
        change_request.acknowledged_time = None
        change_request.approved = None
        change_request.save()

        self.assertIsNone(change_request.acknowledged_time)

    def test_confirmation_email_content(self):
        """Verifies content in confirmation email"""
        change_request = self._create_change_request()
        student = change_request.requesting_student
        subject, message  = change_request._confirmation_email_content()

        self.assertIn(student.first_name, message)
        self.assertIn(student.last_name, message)
        self.assertIn('Grade Change Request Update', subject)


    def test_request_email_content(self):
        """Verifies content in request email"""
        change_request = self._create_change_request()
        student = change_request.requesting_student
        subject, message  = change_request._request_email_content()

        self.assertIn(student.first_name, message)
        self.assertIn(student.last_name, message)
        self.assertIn(student.name(), subject)

    def test_confirmation_email_sender_with_full_group_name(self):
        """Verifies that send_confirmation_email includes email address when full_group_name is set."""
        Tag.setTag('full_group_name', value='MIT Educational Studies Program')
        student = ESPUser.objects.create_user(
            'student_bob', email='student@example.com', first_name='bob', last_name='dobbs'
        )
        change_request = GradeChangeRequest.objects.create(
            claimed_grade=12,
            grade_before_request=8,
            reason="hello",
            requesting_student=student,
        )
        mail.outbox = []
        change_request.send_confirmation_email()
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(
            mail.outbox[0].from_email,
            f'MIT Educational Studies Program <info@{settings.SITE_INFO[1]}>',
        )


class TestChangeRequestView(TestCase):

    def setUp(self):
        import random

        """ Set up a bunch of user accounts to play with """
        self.password = "pass1234"

        #   May fail once in a while, but it's not critical.
        self.unique_name = f'Test_UNIQUE{random.randint(0, 999999):06d}'
        self.user, created = ESPUser.objects.get_or_create(first_name=self.unique_name, last_name="User", username="testuser123543", email="server@esp.mit.edu")
        if created:
            self.user.set_password(self.password)
            self.user.save()

    def test_send_request_view_submission_invalid(self):
        c = Client()
        c.login(username=self.user.username, password=self.password)

        response = c.post("/myesp/grade_change_request", { "reason": '', 'claimed_grade': 483 })

        self.assertFormError(response.context['form'], 'reason', 'This field is required.')
        self.assertFormError(response.context['form'], 'claimed_grade', 'Value 483 is not a valid choice.')

    def test_send_request_email(self):
        c = Client()
        c.login(username=self.user.username, password=self.password)

        #   Submit a valid grade change request
        response = c.post("/myesp/grade_change_request", { "reason": 'I should not get this email', 'claimed_grade': 10 })

        #   Check that an email was sent with the right from/to
        self.assertEqual(len(mail.outbox), 1)
        msg = mail.outbox[0]
        self.assertEqual(msg.to, [settings.DEFAULT_EMAIL_ADDRESSES['default']])
        self.assertEqual(msg.from_email, settings.SERVER_EMAIL)

class RecordTest(TestCase):
    def setUp(self):
        super().setUp()
        self.past     = datetime.datetime(1970, 1, 1)
        self.future   = datetime.datetime.max
        self.user     = ESPUser.objects.create(username='RecordTest')
        self.event    = "student_survey"
        self.program1 = Program.objects.create(grade_min=7, grade_max=12, url='Splash/Program1')
        self.program2 = Program.objects.create(grade_min=7, grade_max=12, url='Splash/Program2')

    def tearDown(self):
        Record.filter(self.user, event = self.event, when=self.future).delete()
        self.user.delete()
        self.program1.delete()
        self.program2.delete()

    def test_run(self):
        # Run the tests for Records with two different programs, and without
        # a specific program.
        # If all iterations run successfully, this means that the Record
        # methods properly filter by program.
        for program in [None, self.program1, self.program2]:
            # Aliases so full set of args don't need to be typed each time.
            def user_completed(when=None, only_today=False):
                return Record.user_completed(self.user, self.event, program,
                                             when, only_today)
            def filter(when=None, only_today=False):
                return Record.filter(self.user, self.event, program,
                                     when, only_today)
            def create(when=None):
                kwargs = {'event'   : RecordType.objects.get(name=self.event),
                          'program' : program,
                          'user'    : self.user}
                if when is not None:
                    kwargs['time'] = when
                return Record.objects.create(**kwargs)

            # Create Record without time, test that it was created for now,
            # and that the event is complete, both in general and for the
            # current day.
            before = datetime.datetime.now()
            nowRecord = create()
            after = datetime.datetime.now()
            self.assertTrue(before <= nowRecord.time <= after)
            self.assertTrue(user_completed())
            # Below, we must explicitly pass time, instead of relying on
            # default.  Otherwise, the test would fail if the date rolled
            # over while running the test.
            self.assertTrue(user_completed(nowRecord.time, only_today=True))

            # Clear Records, test that event is incomplete at all times.
            nowRecord.delete()
            del nowRecord
            filter(self.future).delete()
            self.assertFalse(user_completed())
            self.assertFalse(user_completed(self.past))
            self.assertFalse(user_completed(self.future))

            # Create future Record, test that event is incomplete in the
            # present and past but complete in the future.
            create(self.future)
            self.assertFalse(user_completed())
            self.assertFalse(user_completed(self.past))
            self.assertTrue(user_completed(self.future))

            # Create past Record, test that event is complete at all times.
            # Furthermore, the past and the present only recognize this new
            # Record, whereas the future recognizes both the new and the
            # previous Record.
            create(self.past)
            self.assertTrue(user_completed())
            self.assertTrue(user_completed(self.past))
            self.assertTrue(user_completed(self.future))
            self.assertEqual(1, filter().count())
            self.assertEqual(1, filter(self.past).count())
            self.assertEqual(2, filter(self.future).count())

            # Test that event is complete for the past and future days, but
            # is incomplete for today. Furthermore, when filtering by day,
            # the future recognizes only one Record instead of two.
            self.assertTrue(user_completed(self.past, only_today=True))
            self.assertTrue(user_completed(self.future, only_today=True))
            self.assertFalse(user_completed(only_today=True))
            self.assertEqual(1, filter(self.future, only_today=True).count())

class PermissionTestCase(TestCase):

    def setUp(self):
        super().setUp()
        self.role = Group.objects.create(name='group')
        self.user = ESPUser.objects.create(username='user')
        self.user.makeRole(self.role)
        self.program = Program.objects.create(grade_min=7, grade_max=12, url='Splash/Program1')

    def create_perm(self, name, user_or_role, **kwargs):
        """Create Permission object of type `name`.

        If user_or_role is 'user', sets user=self.user.

        If user_or_role is 'role', sets role=self.role.
        """
        kwargs.update({user_or_role: getattr(self, user_or_role)})
        return Permission.objects.create(permission_type=name, **kwargs)

    def create_user_perm(self, name, **kwargs):
        """Creates Permission object with user=self.user."""
        return self.create_perm(name, user_or_role='user', **kwargs)

    def create_user_perm_for_program(self, name, **kwargs):
        """Creates Permission object with user=self.user and program=self.program."""
        return self.create_user_perm(name, program=self.program, **kwargs)

    def create_role_perm(self, name, **kwargs):
        """Creates Permission object with role=self.role."""
        return self.create_perm(name, user_or_role='role', **kwargs)

    def create_role_perm_for_program(self, name, **kwargs):
        """Creates Permission object with role=self.role and program=self.program."""
        return self.create_role_perm(name, program=self.program, **kwargs)

    def user_has_perm(self, name, *args, **kwargs):
        """Checks for Permission object with user=self.user."""
        return Permission.user_has_perm(self.user, name, *args, **kwargs)

    def user_has_perm_for_program(self, name, *args, **kwargs):
        """Checks for Permission object for self.program with user=self.user."""
        return self.user_has_perm(name, program=self.program, *args, **kwargs)

    def testUserAdministerProgram(self):
        self.create_user_perm_for_program('Administer')
        self.assertTrue(self.user_has_perm_for_program('test'))

    def testRoleAdministerProgram(self):
        self.create_role_perm_for_program('Administer')
        self.assertTrue(self.user_has_perm_for_program('test'))

    def testUserAdministerAll(self):
        self.create_user_perm('Administer')
        self.assertTrue(self.user_has_perm_for_program('test'))
        self.assertTrue(self.user_has_perm('test'))

    def testRoleAdministerAll(self):
        self.create_role_perm('Administer')
        self.assertTrue(self.user_has_perm_for_program('test'))
        self.assertTrue(self.user_has_perm('test'))

    def testAdministratorAlwaysHasPerm(self):
        self.user.makeRole('Administrator')
        self.assertTrue(self.user_has_perm_for_program('test'))
        self.assertTrue(self.user_has_perm('test'))

    def testImplications(self):
        for base, implications in Permission.implications.items():
            perm = self.create_role_perm_for_program(base)
            for implication in implications:
                self.assertTrue(self.user_has_perm_for_program(implication))
            perm.delete()

    def testUserPerm(self):
        perm = 'Student/MainPage'
        other_user = ESPUser.objects.create(username='other')
        self.create_user_perm_for_program(perm)
        self.assertTrue(self.user_has_perm_for_program(perm))
        self.assertFalse(Permission.user_has_perm(other_user, perm, program=self.program))

    def testRolePerm(self):
        perm = 'Student/MainPage'
        other_user = ESPUser.objects.create(username='other')
        self.create_role_perm_for_program(perm)
        self.assertTrue(self.user_has_perm_for_program(perm))
        self.assertFalse(Permission.user_has_perm(other_user, perm, program=self.program))

    def testProgramPerm(self):
        perm = 'Student/MainPage'
        other_program = Program.objects.create(grade_min=7, grade_max=12, url='Splash/Program2')
        self.create_role_perm_for_program(perm)
        self.assertTrue(self.user_has_perm_for_program(perm))
        self.assertFalse(self.user_has_perm(perm))
        self.assertFalse(Permission.user_has_perm(self.user, perm, program=other_program))

    def testProgramIsNonePerm(self):
        perm = 'Student/MainPage'
        self.create_role_perm(perm)
        self.assertFalse(self.user_has_perm_for_program(perm))
        self.assertTrue(self.user_has_perm(perm))

    def testProgramIsNoneImpliesAllPerm(self):
        perm = 'Onsite'
        self.create_role_perm(perm)
        self.assertTrue(self.user_has_perm_for_program(perm, program_is_none_implies_all=True))

    def testTeacherClassesCreateImpliesTeacherClassesCreateClass(self):
        """Test that Teacher/Classes/Create implies Teacher/Classes/Create/Class.

        Ensure that old Teacher/Classes/Create Permissions, which were
        intended to give permission to create standard classes, are forward
        compatible and still grant this permission, which is now
        Teacher/Classes/Create/Class.
        """
        old_name = 'Teacher/Classes/Create'
        new_name = 'Teacher/Classes/Create/Class'

        self.create_user_perm_for_program(old_name)
        self.assertTrue(self.user_has_perm_for_program(new_name))

    def testOtherTeacherClassesCreateImplications(self):
        """Test the other Teacher/Classes/Create implications.

        - Ensure that Teacher/Classes/Create implies
          Teacher/Classes/Create/OpenClass.
        """
        name = 'Teacher/Classes/Create'
        implications = ['Teacher/Classes/Create/OpenClass']
        self.create_user_perm_for_program(name)
        self.assertTrue(all(map(self.user_has_perm_for_program, implications)))

    def testUserCanEditQSDTeacherFix(self):
        """Test that teachers can edit their class QSD pages, ensuring .html suffixes are correctly stripped."""
        from esp.program.models import ClassSubject, ClassCategories
        from esp.users.models import Permission

        # Create a test teacher account
        teacher = ESPUser.objects.create(username='qsd_edit_teacher')

        # Setup the program and class categories required by the regex matcher
        cat = ClassCategories.objects.create(category='TestCategory', symbol='T')
        test_prog = Program.objects.create(grade_min=7, grade_max=12, url='Splash/Program3')
        test_class = ClassSubject.objects.create(
            parent_program=test_prog,
            category=cat,
            grade_min=7,
            grade_max=12,
            title='Test Class',
        )

        # Assign the teacher to the class
        test_class.teachers.add(teacher)

        # Generate a test URL matching what the QSD parser expects: "section/Splash/Program3/Classes/T<id>/file.html"
        test_url = "section/%s/Classes/T%d/welcome.html" % (test_prog.url, test_class.id)

        self.assertTrue(Permission.user_can_edit_qsd(teacher, test_url))

    def testFilterPermissionAppliesToMatchingUsers(self):
        perm_name = 'Student/MainPage'
        # Create a filter that matches self.user only
        from django.db.models import Q
        filter_q = Q(id=self.user.pk)
        pqf = PersistentQueryFilter.getFilterFromQ(filter_q, ESPUser, description='Only self.user')

        Permission.objects.create(
            permission_type=perm_name,
            program=self.program,
            user_filter=pqf,
        )

        other_user = ESPUser.objects.create(username='other_for_filter')
        self.assertTrue(self.user_has_perm_for_program(perm_name))
        self.assertFalse(Permission.user_has_perm(other_user, perm_name, program=self.program))

    def testFilterPermissionControlsDeadline(self):
        perm_name = 'Student/MainPage'
        from django.db.models import Q
        filter_q = Q(id=self.user.pk)
        pqf = PersistentQueryFilter.getFilterFromQ(filter_q, ESPUser, description='Only self.user')

        start = datetime.datetime.now() - datetime.timedelta(days=1)
        end = datetime.datetime.now() + datetime.timedelta(days=1)
        Permission.objects.create(
            permission_type=perm_name,
            program=self.program,
            user_filter=pqf,
            start_date=start,
            end_date=end,
        )

        self.assertEqual(
            Permission.user_deadline_when(self.user, perm_name, program=self.program),
            end,
        )

    def _role_perm_for_member_only(self, name, **kwargs):
        """A permission for self.role that also has a user filter matching only another member of the role."""
        from django.db.models import Q
        member = ESPUser.objects.create(username='role_and_filter_member')
        member.makeRole(self.role)
        pqf = PersistentQueryFilter.getFilterFromQ(Q(id=member.pk), ESPUser, description='Only the member')
        self.create_role_perm(name, user_filter=pqf, **kwargs)
        return member

    def testRoleAndFilterPermissionAppliesOnlyToFilterMembers(self):
        member = self._role_perm_for_member_only('Student/MainPage', program=self.program)
        self.assertFalse(self.user_has_perm_for_program('Student/MainPage'))
        self.assertTrue(Permission.user_has_perm(member, 'Student/MainPage', program=self.program))
        self.assertNotIn(self.program, Permission.program_by_perm(self.user, 'Student/MainPage'))
        self.assertIn(self.program, Permission.program_by_perm(member, 'Student/MainPage'))
        self.assertFalse(Permission.null_user_has_perm('Student/MainPage', self.program))

    def testRoleAndFilterDeadlineAppliesOnlyToFilterMembers(self):
        end = datetime.datetime.now() + datetime.timedelta(days=1)
        member = self._role_perm_for_member_only('Student/MainPage', program=self.program, end_date=end)
        self.assertIsNone(Permission.user_deadline_when(self.user, 'Student/MainPage', program=self.program))
        self.assertEqual(Permission.user_deadline_when(member, 'Student/MainPage', program=self.program), end)

    def testRoleAndFilterAdministerFollowsFilterMembership(self):
        """Joining or leaving the filter takes effect even though the filter's data isn't watched by the admin cache."""
        attended, _ = RecordType.objects.get_or_create(name='filter_test_event', defaults={'description': 'Filter test event'})
        pqf = PersistentQueryFilter.getFilterFromQ(Q(record__event=attended, record__program=self.program), ESPUser)
        self.create_role_perm('Administer', program=self.program, user_filter=pqf)
        self.assertFalse(ESPUser.objects.get(id=self.user.id).isAdministrator(program=self.program))
        record = Record.objects.create(user=self.user, event=attended, program=self.program)
        self.assertTrue(ESPUser.objects.get(id=self.user.id).isAdministrator(program=self.program))
        record.delete()
        self.assertFalse(ESPUser.objects.get(id=self.user.id).isAdministrator(program=self.program))

    def testRevokedRoleAndFilterAdministerStopsApplying(self):
        member = self._role_perm_for_member_only('Administer', program=self.program)
        self.assertTrue(member.isAdministrator(program=self.program))
        for perm in Permission.objects.filter(permission_type='Administer', program=self.program):
            perm.delete()
        self.assertFalse(member.isAdministrator(program=self.program))
        self.assertFalse(Permission.user_has_perm(member, 'Administer', program=self.program))

    def testInvalidFilterMatchesNoOne(self):
        pqf = PersistentQueryFilter.create_from_Q('Program', Q(id=self.program.id))
        self.assertFalse(Permission.matches_filter(self.user, pqf))

    def testFilterWithMissingFieldMatchesNoOne(self):
        pqf = PersistentQueryFilter.create_from_Q(ESPUser, Q(no_such_field=1))
        self.assertFalse(Permission.matches_filter(self.user, pqf))
        Permission.objects.create(permission_type='Student/MainPage', program=self.program, user_filter=pqf)
        self.assertFalse(self.user_has_perm_for_program('Student/MainPage'))

    def testFilterMembershipIsRecheckedOnEachCall(self):
        event, _ = RecordType.objects.get_or_create(name='filter_test_event', defaults={'description': 'Filter test event'})
        pqf = PersistentQueryFilter.getFilterFromQ(Q(record__event=event, record__program=self.program), ESPUser)
        Permission.objects.create(permission_type='Student/MainPage', program=self.program, user_filter=pqf)
        self.assertFalse(self.user_has_perm_for_program('Student/MainPage'))
        record = Record.objects.create(user=self.user, event=event, program=self.program)
        self.assertTrue(self.user_has_perm_for_program('Student/MainPage'))
        record.delete()
        self.assertFalse(self.user_has_perm_for_program('Student/MainPage'))

    def testRoleAndFilterAdministerAppliesOnlyToFilterMembers(self):
        member = self._role_perm_for_member_only('Administer', program=self.program)
        self.assertFalse(self.user.isAdministrator(program=self.program))
        self.assertTrue(member.isAdministrator(program=self.program))


class PersistentQueryFilterHashTest(TestCase):
    """ The sha1_hash column stores a SHA-256 digest (the column name is
        historical).  These tests pin down that every code path agrees on the
        same digest, so that identical filters are deduplicated rather than
        piling up duplicate rows. """

    def _expected_hash(self, q_filter):
        import hashlib
        import pickle
        return hashlib.sha256(pickle.dumps(q_filter)).hexdigest()

    def testCreateFromQUsesSha256(self):
        q_filter = Q(username='hash_test_user')
        pqf = PersistentQueryFilter.create_from_Q(ESPUser, q_filter)
        self.assertEqual(pqf.sha1_hash, self._expected_hash(q_filter))

    def testSetQUsesSha256(self):
        pqf = PersistentQueryFilter.create_from_Q(ESPUser, Q(username='before'))
        new_filter = Q(username='after')
        pqf.set_Q(new_filter, restrict_to_active=False)
        self.assertEqual(pqf.sha1_hash, self._expected_hash(new_filter))

    def testGetFilterFromQIsIdempotent(self):
        """ Looking up the same Q twice must reuse the stored row, which only
            works if the lookup and the write use the same algorithm. """
        q_filter = Q(username='hash_test_user')
        first = PersistentQueryFilter.getFilterFromQ(q_filter, ESPUser)
        second = PersistentQueryFilter.getFilterFromQ(q_filter, ESPUser)
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(
            PersistentQueryFilter.objects.filter(sha1_hash=first.sha1_hash).count(),
            1,
        )

class AjaxAutocompleteViewTest(TestCase):
    def setUp(self):
        user_role_setup()
        self.client = Client()

        self.staff_user, _ = ESPUser.objects.get_or_create(username='staff_autocomplete')
        self.staff_user.set_password('password')
        self.staff_user.is_staff = True
        self.staff_user.is_superuser = True
        self.staff_user.save()

        self.nonstaff_user, _ = ESPUser.objects.get_or_create(username='student_autocomplete')
        self.nonstaff_user.set_password('password')
        self.nonstaff_user.save()
        self.nonstaff_user.makeRole('Student')

        from esp.users.models import K12School
        self.school = K12School.objects.create(name='Springfield Academy')
        self.target_user = ESPUser.objects.create(
            username='target_autocomplete',
            first_name='Alice',
            last_name='Target',
            email='target@example.com',
        )

    def _call(self, **kwargs):
        params = {
            'model_module': 'esp.users.models',
            'model_name': 'K12School',
            'ajax_data': 'Spring',
            'prog': '',
        }
        params.update(kwargs)
        return self.client.get('/admin/ajax_autocomplete/', params)

    def test_requires_login(self):
        response = self._call()
        self.assertEqual(response.status_code, 302)

    def test_returns_bad_request_on_malformed_input(self):
        self.assertTrue(self.client.login(username='staff_autocomplete', password='password'))
        response = self.client.get('/admin/ajax_autocomplete/', {'model_name': 'K12School'})
        self.assertEqual(response.status_code, 400)

    def test_nonstaff_can_autocomplete_allowed_model(self):
        self.assertTrue(self.client.login(username='student_autocomplete', password='password'))
        response = self._call()
        self.assertEqual(response.status_code, 200)
        payload = json.loads(response.content.decode('utf-8'))
        self.assertEqual(len(payload['result']), 1)
        self.assertEqual(payload['result'][0]['id'], self.school.id)
        self.assertIn('Springfield Academy', payload['result'][0]['ajax_str'])

    def test_nonstaff_cannot_autocomplete_restricted_model(self):
        self.assertTrue(self.client.login(username='student_autocomplete', password='password'))
        response = self._call(
            model_name='ESPUser',
            ajax_func='ajax_autocomplete',
            ajax_data='target',
        )
        self.assertEqual(response.status_code, 200)
        payload = json.loads(response.content.decode('utf-8'))
        self.assertEqual(payload['result'], [])

    def test_staff_can_autocomplete_restricted_model(self):
        self.assertTrue(self.client.login(username='staff_autocomplete', password='password'))
        response = self._call(
            model_name='ESPUser',
            ajax_func='ajax_autocomplete',
            ajax_data='target_autocomplete',
        )
        self.assertEqual(response.status_code, 200)
        payload = json.loads(response.content.decode('utf-8'))
        self.assertEqual(len(payload['result']), 1)
        self.assertEqual(payload['result'][0]['id'], self.target_user.id)

class StudentInfoFormGradeTest(TestCase):
    """Registration Profile grade validation.

    Ensures that when a student fills out the Registration Profile without
    selecting a grade / graduation year, the form is invalid and no profile
    is saved.
    """

    def setUp(self):
        user_role_setup()

        # StudentInfoForm.__init__ calls Tag.getTag(...).split(',') for
        # these three keys unconditionally, so they must exist.
        Tag.setTag('student_shirt_sizes', value='XS, S, M, L, XL, XXL')
        Tag.setTag('shirt_types',         value='Straight cut, Fitted cut')
        Tag.setTag('food_choices',        value='Vegetarian, Vegan, None')

        self.student, _created = ESPUser.objects.get_or_create(
            username='student_grade_test_224'
        )
        self.student.makeRole('Student')

        # A date of birth accepted by the SplitDateWidget (passed as a
        # date object so value_from_datadict returns it without parsing).
        self.valid_dob = datetime.date(2010, 6, 15)

        # A valid graduation year corresponding to grade 9.
        self.valid_grad_year = str(ESPUser.YOGFromGrade(9))

    def _make_form(self, data):
        from esp.users.forms.user_profile import StudentInfoForm
        return StudentInfoForm(user=self.student, data=data)

    def test_missing_grade_makes_form_invalid(self):
        """Blank graduation_year must make the form invalid."""
        form = self._make_form({
            'graduation_year': '',
            'dob': self.valid_dob,
        })
        self.assertFalse(form.is_valid())
        self.assertIn('graduation_year', form.errors)

    def test_missing_grade_triggers_required_error(self):
        """Blank graduation_year must raise the 'required' validation error."""
        form = self._make_form({
            'graduation_year': '',
            'dob': self.valid_dob,
        })
        form.is_valid()
        errors = form.errors.get('graduation_year', [])
        self.assertTrue(
            any('required' in e.lower() for e in errors),
            f"Expected a 'required' error for graduation_year, got: {errors}",
        )

    def test_no_auto_default_to_lowest_grade(self):
        """The first choice must be a blank sentinel, not a real grade.

        Previously the form auto-selected the lowest grade when the field
        was left empty.  The blank sentinel '' ensures no default is chosen.
        """
        form = self._make_form({})
        first_value = form.fields['graduation_year'].choices[0][0]
        self.assertEqual(
            first_value, '',
            "First choice must be the blank sentinel '', not a real grade."
        )

    def test_valid_grade_clears_graduation_year_error(self):
        """Supplying a real grade year must clear the graduation_year error."""
        form = self._make_form({
            'graduation_year': self.valid_grad_year,
            'dob': self.valid_dob,
        })
        form.is_valid()
        self.assertNotIn('graduation_year', form.errors)

    def test_profile_not_saved_when_grade_missing(self):
        """No StudentInfo row is written when graduation_year is omitted.

        The view only calls StudentInfo.addOrUpdate() after form.is_valid()
        returns True.  This test mirrors that guard by checking that an
        invalid form leaves StudentInfo untouched in the database.

        Scope: only StudentInfo is asserted here.  RegistrationProfile
        persistence is only triggered by regProf.save() inside the view,
        which is outside the scope of this unit test on form validation.
        """
        initial_si_count = StudentInfo.objects.filter(user=self.student).count()

        form = self._make_form({
            'graduation_year': '',
            'dob': self.valid_dob,
        })

        # Simulate the view guard: only persist when the form is valid.
        # If this branch is ever reached (bug regression), the assertion
        # below will correctly catch the unexpected DB write.
        if form.is_valid():
            StudentInfo.addOrUpdate(
                self.student,
                self.student.getLastProfile(),
                form.cleaned_data,
            )

        self.assertEqual(
            StudentInfo.objects.filter(user=self.student).count(),
            initial_si_count,
            "StudentInfo must NOT be saved when graduation_year is missing.",
        )

class StudentProfileForm__emailvalidationtest(TestCase):
    """Tests for StudentProfileForm email validation.

    Verifies that a student's own email cannot match the emergency
    contact or parent/guardian email address.
    """
    def setUp(self):
        user_role_setup()
        # Tags required by StudentInfoForm.__init__ (call .split() on the value)
        Tag.setTag('student_shirt_sizes', value='S, M, L')
        Tag.setTag('shirt_types', value='Straight cut')
        Tag.setTag('food_choices', value='No preference')
        Tag.setTag('student_profile_hide_fields', value='')
        # Disable optional-field requirements to keep test data minimal
        Tag.setTag('allow_change_grade_level', value='True')
        Tag.setTag('require_school_field', value='False')

        self.user, created = ESPUser.objects.get_or_create(username='emailtest_student')
        self.user.makeRole('Student')

    def _base_data(self, student_email='student@example.com',
                   emerg_email='parent@example.com',
                   guard_email='guardian@example.com'):
        """Return a minimal valid data dict for StudentProfileForm."""
        return {
            # UserContactForm
            'first_name': 'Test',
            'last_name': 'Student',
            'e_mail': student_email,
            'phone_day': '+12015550100',
            'phone_cell': '+12015550100',
            'address_street': '84 Massachusetts Ave',
            'address_city': 'Cambridge',
            'address_state': 'MA',
            'address_zip': '02139',
            # EmergContactForm
            'emerg_first_name': 'Emergency',
            'emerg_last_name': 'Contact',
            'emerg_e_mail': emerg_email,
            'emerg_phone_day': '+12015550101',
            'emerg_address_street': '84 Massachusetts Ave',
            'emerg_address_city': 'Cambridge',
            'emerg_address_state': 'MA',
            'emerg_address_zip': '02139',
            # GuardContactForm
            'guard_first_name': 'Parent',
            'guard_last_name': 'Guardian',
            'guard_e_mail': guard_email,
            'guard_phone_day': '+12015550102',
            # StudentInfoForm
            'graduation_year': str(ESPUser.YOGFromGrade(12)),
            'dob': '2008-01-01',
        }

    def testDistinctEmails(self):
        """All three emails different: form should be valid."""
        form = StudentProfileForm(user=self.user, data=self._base_data())
        self.assertTrue(form.is_valid(), form.errors)

    def testStudentMatchesEmergency(self):
        """Student email == emergency contact email: form should be invalid."""
        data = self._base_data(student_email='same@example.com',
                               emerg_email='same@example.com')
        form = StudentProfileForm(user=self.user, data=data)
        self.assertFalse(form.is_valid())
        self.assertIn(
            "Your emergency contact email address cannot be the same as your own email address.",
            form.non_field_errors()
        )

    def testStudentMatchesGuardian(self):
        """Student email == guardian email: form should be invalid."""
        data = self._base_data(student_email='same@example.com',
                               guard_email='same@example.com')
        form = StudentProfileForm(user=self.user, data=data)
        self.assertFalse(form.is_valid())
        self.assertIn(
            "Your parent/guardian email address cannot be the same as your own email address.",
            form.non_field_errors()
        )

    def testCaseInsensitiveEmergency(self):
        """Email comparison should be case-insensitive (emergency)."""
        data = self._base_data(student_email='Test@Example.COM',
                               emerg_email='test@example.com')
        form = StudentProfileForm(user=self.user, data=data)
        self.assertFalse(form.is_valid())
        self.assertIn(
            "Your emergency contact email address cannot be the same as your own email address.",
            form.non_field_errors()
        )

    def testCaseInsensitiveGuardian(self):
        """Email comparison should be case-insensitive (guardian)."""
        data = self._base_data(student_email='Test@Example.COM',
                               guard_email='test@example.com')
        form = StudentProfileForm(user=self.user, data=data)
        self.assertFalse(form.is_valid())
        self.assertIn(
            "Your parent/guardian email address cannot be the same as your own email address.",
            form.non_field_errors()
        )

    def testEmptyEmergencyEmail(self):
        """Empty emergency email should not trigger the validation error."""
        data = self._base_data(emerg_email='')
        form = StudentProfileForm(user=self.user, data=data)
        # emerg_e_mail is optional; no email-match error should appear
        email_errors = [e for e in form.non_field_errors()
                        if 'email' in e.lower()]
        self.assertEqual(email_errors, [])

    def testEmptyGuardianEmail(self):
        """Empty guardian email should not trigger the validation error."""
        data = self._base_data(guard_email='')
        form = StudentProfileForm(user=self.user, data=data)
        # guard_e_mail is optional; no email-match error should appear
        email_errors = [e for e in form.non_field_errors()
                        if 'email' in e.lower()]
        self.assertEqual(email_errors, [])


class ActivateAccountLegacyTest(TestCase):
    """The pre-HMAC "?username=&key=" route no longer activates anything.

    Migration 0048 stripped the "_<key>" suffixes those links were checked
    against, so the route only exists to explain itself to anyone still
    holding an old email.
    """

    def setUp(self):
        user_role_setup()
        self.user = ESPUser.objects.create_user(
            username='testactivate',
            email='testactivate@example.com',
            password='testpassword',
        )
        self.user.is_active = False
        self.user.save()
        PendingActivation.objects.create(user=self.user)
        self.url = reverse('activate_account_legacy')

    def test_legacy_link_does_not_activate(self):
        response = self.client.get(
            self.url, {'username': 'testactivate', 'key': '123456'})
        self.assertEqual(response.status_code, 500)
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)
        #   The account stays eligible for a fresh link.
        self.assertTrue(PendingActivation.objects.filter(user=self.user).exists())

    def test_legacy_link_without_parameters_does_not_crash(self):
        self.assertEqual(self.client.get(self.url).status_code, 500)


class LegacyActivationSuffixTest(TestCase):
    """Migration 0048 strips "_<key>" from password hashes; check it is safe.

    The guarantee is structural rather than statistical: after the first "$"
    a Django hash contains only a salt ([a-zA-Z0-9]) and a digest (base64 or
    hex), and none of those alphabets includes an underscore, so an anchored
    "_<digits>" cannot match an untouched hash.  These samples are a
    regression guard in case a future hasher breaks that assumption.
    """

    HASHERS = [
        'django.contrib.auth.hashers.PBKDF2PasswordHasher',
        'django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher',
        'django.contrib.auth.hashers.MD5PasswordHasher',
    ]

    def setUp(self):
        migration = importlib.import_module(
            'esp.users.migrations.0048_pendingactivation')
        self.pattern = migration.LEGACY_SUFFIX_REGEX

    def test_strips_a_legacy_suffix(self):
        hashed = make_password('testpassword')
        self.assertEqual(re.sub(self.pattern, '', hashed + '_1234567890'), hashed)

    def test_leaves_real_hashes_alone(self):
        #   pbkdf2 is deliberately slow, so sample it lightly and lean on the
        #   cheap hasher for volume.
        for algorithm, samples in (('pbkdf2_sha256', 5),
                                   ('pbkdf2_sha1', 5),
                                   ('md5', 50)):
            with self.settings(PASSWORD_HASHERS=self.HASHERS):
                for i in range(samples):
                    hashed = make_password(f'password{i}', hasher=algorithm)
                    self.assertIsNone(
                        re.search(self.pattern, hashed),
                        f'{algorithm} produced a hash the strip would damage: {hashed}')


class ActivateAccountTokenTest(TestCase):
    """Tests for the HMAC-token activate_account view."""

    def setUp(self):
        user_role_setup()
        self.user = ESPUser.objects.create_user(
            username='testtoken',
            email='testtoken@example.com',
            password='testpassword',
        )
        self.user.is_active = False
        self.user.save()
        PendingActivation.objects.create(user=self.user)

    def activation_url(self, user=None, token=None):
        user = user or self.user
        if token is None:
            token = account_activation_token.make_token(user)
        return reverse('activate_account', kwargs={
            'uidb64': urlsafe_base64_encode(force_bytes(user.pk)),
            'token': token,
        })

    def test_valid_token_activates_user(self):
        """A valid token activates the account and clears the pending row."""
        response = self.client.get(self.activation_url())
        self.assertRedirects(response, reverse('myesp_profile'),
                             fetch_redirect_response=False)
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_active)
        self.assertFalse(PendingActivation.objects.filter(user=self.user).exists())

    def test_token_is_single_use(self):
        """Replaying a link that already activated the account is rejected."""
        url = self.activation_url()
        self.client.get(url)
        self.user.refresh_from_db()
        self.user.is_active = False   # as if an admin later disabled the account
        self.user.save()

        response = self.client.get(url)
        self.assertEqual(response.status_code, 500)
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)

    def test_token_rejected_for_deliberately_disabled_account(self):
        """A disabled account with no pending row cannot be activated."""
        token = account_activation_token.make_token(self.user)
        PendingActivation.objects.filter(user=self.user).delete()

        response = self.client.get(self.activation_url(token=token))
        self.assertEqual(response.status_code, 500)
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)

    def test_expired_token_raises_error(self):
        """A token older than PASSWORD_RESET_TIMEOUT is rejected."""
        stale = (datetime.datetime.now()
                 - datetime.timedelta(seconds=settings.PASSWORD_RESET_TIMEOUT + 60))
        with mock.patch.object(type(account_activation_token), '_now',
                               return_value=stale):
            token = account_activation_token.make_token(self.user)

        response = self.client.get(self.activation_url(token=token))
        self.assertEqual(response.status_code, 500)
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)

    def test_wrong_token_raises_error(self):
        """A token that does not verify is rejected."""
        response = self.client.get(self.activation_url(token='1a2b3c-deadbeef'))
        self.assertEqual(response.status_code, 500)
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)

    def test_unknown_uid_raises_error(self):
        """A uid that decodes to no user is rejected."""
        url = reverse('activate_account', kwargs={
            'uidb64': urlsafe_base64_encode(force_bytes(self.user.pk + 10000)),
            'token': account_activation_token.make_token(self.user),
        })
        self.assertEqual(self.client.get(url).status_code, 500)

    def test_undecodable_uid_raises_error(self):
        """A uid that is not valid base64 is rejected rather than crashing."""
        url = reverse('activate_account', kwargs={
            'uidb64': 'not-base64',
            'token': account_activation_token.make_token(self.user),
        })
        self.assertEqual(self.client.get(url).status_code, 500)

    def test_already_active_user_raises_error(self):
        """Activating an already active account is rejected."""
        self.user.is_active = True
        self.user.save()
        self.assertEqual(self.client.get(self.activation_url()).status_code, 500)

    def test_password_change_invalidates_outstanding_token(self):
        """Registering again over a pending account supersedes the old link."""
        stale_url = self.activation_url()
        self.user.set_password('adifferentpassword')
        self.user.save()

        response = self.client.get(stale_url)
        self.assertEqual(response.status_code, 500)
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)

        #   ...and a freshly issued link still works.
        self.assertRedirects(self.client.get(self.activation_url()),
                             reverse('myesp_profile'),
                             fetch_redirect_response=False)
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_active)


class AwaitingActivationTest(TestCase):
    """Tests for what counts as "awaiting activation".

    is_active=False on its own is not enough: it also covers accounts that
    were disabled on purpose, and those must not be able to request an
    activation email or have their username treated as re-registerable.
    """

    def setUp(self):
        user_role_setup()
        self.pending = ESPUser.objects.create_user(
            username='pendinguser',
            email='pendinguser@example.com',
            password='testpassword',
        )
        self.pending.is_active = False
        self.pending.save()
        PendingActivation.objects.create(user=self.pending)

        #   Disabled on purpose and never logged in, so last_login IS NULL.
        #   Without the explicit PendingActivation row this is
        #   indistinguishable from an account awaiting activation.
        self.disabled = ESPUser.objects.create_user(
            username='disableduser',
            email='disableduser@example.com',
            password='testpassword',
        )
        self.disabled.is_active = False
        self.disabled.save()

    def test_predicate_matches_only_pending_accounts(self):
        matched = ESPUser.objects.filter(ESPUser.awaiting_activation_Q())
        self.assertIn(self.pending, matched)
        self.assertNotIn(self.disabled, matched)

    def test_resend_form_accepts_pending_account(self):
        form = AwaitingActivationEmailForm({'username': 'pendinguser'})
        self.assertTrue(form.is_valid(), form.errors)

    def test_resend_form_is_case_insensitive(self):
        form = AwaitingActivationEmailForm({'username': 'PendingUser'})
        self.assertTrue(form.is_valid(), form.errors)

    def test_resend_form_rejects_disabled_account(self):
        """A deliberately disabled account cannot request an activation email."""
        form = AwaitingActivationEmailForm({'username': 'disableduser'})
        self.assertFalse(form.is_valid())
        self.assertIn('username', form.errors)

    def test_resend_view_sends_token_link(self):
        response = self.client.post('/myesp/resend/', {'username': 'PendingUser'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(mail.outbox), 1)

        match = re.search(r"/myesp/activate/(?P<uid>[0-9A-Za-z_\-]+)/(?P<token>[0-9A-Za-z\-]+)/",
                          mail.outbox[0].body)
        self.assertIsNotNone(match, "resent activation email is missing the uid/token link")
        self.assertEqual(force_str(urlsafe_base64_decode(match.group("uid"))),
                         str(self.pending.pk))
        self.assertTrue(account_activation_token.check_token(self.pending,
                                                            match.group("token")))

    def test_resend_view_refuses_disabled_account(self):
        response = self.client.post('/myesp/resend/', {'username': 'disableduser'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(mail.outbox), 0)

    def test_pending_username_is_still_available(self):
        """A user who never activated can re-register the same username.

        user_registration_validate reuses the existing inactive row, so the
        username must not be reported as taken.
        """
        payload = json.loads(self.client.get(
            '/myesp/register/check-username/', {'username': 'pendinguser'},
        ).content.decode('utf-8'))
        self.assertTrue(payload['valid'])
        self.assertTrue(payload['available'])

    def test_disabled_username_is_not_available(self):
        payload = json.loads(self.client.get(
            '/myesp/register/check-username/', {'username': 'disableduser'},
        ).content.decode('utf-8'))
        self.assertFalse(payload['available'])


class PasswordValidationTest(TestCase):
    """Ensure password strength rules are enforced on registration and password change."""

    REG_BASE = {
        'first_name': 'Test',
        'last_name': 'User',
        'username': 'testpwuser',
        'initial_role': 'Student',
        'email': 'test@example.com',
        'confirm_email': 'test@example.com',
    }

    @classmethod
    def setUpTestData(cls):
        cls.user, _ = ESPUser.objects.get_or_create(username='pwchangeuser')
        cls.user.set_password('ValidPass1!')
        cls.user.save()

    def _reg_form(self, password, confirm=None):
        from esp.users.forms.user_reg import UserRegForm
        if confirm is None:
            confirm = password
        data = dict(self.REG_BASE, password=password, confirm_password=confirm)
        return UserRegForm(data=data)

    def _passwd_form(self, new_password, confirm=None):
        from esp.users.forms.password_reset import UserPasswdForm
        if confirm is None:
            confirm = new_password
        data = {
            'password': 'ValidPass1!',
            'newpasswd': new_password,
            'newpasswdconfirm': confirm,
        }
        return UserPasswdForm(user=self.user, data=data)

    def test_registration_rejects_short_password(self):
        form = self._reg_form('abc123')
        self.assertFalse(form.is_valid())
        self.assertIn('password', form.errors)

    def test_registration_rejects_common_password(self):
        form = self._reg_form('password')
        self.assertFalse(form.is_valid())

    def test_registration_rejects_numeric_only_password(self):
        form = self._reg_form('12345678')
        self.assertFalse(form.is_valid())

    def test_registration_accepts_strong_password(self):
        form = self._reg_form('Str0ng!Pass')
        self.assertTrue(form.is_valid(), form.errors)

    def test_registration_rejects_mismatched_passwords(self):
        form = self._reg_form('Str0ng!Pass', confirm='Different!1')
        self.assertFalse(form.is_valid())
        self.assertIn('confirm_password', form.errors)

    def test_password_change_rejects_short_password(self):
        form = self._passwd_form('abc123')
        self.assertFalse(form.is_valid())
        self.assertIn('newpasswd', form.errors)

    def test_password_change_rejects_common_password(self):
        form = self._passwd_form('password1')
        self.assertFalse(form.is_valid())

    def test_password_change_rejects_numeric_only_password(self):
        form = self._passwd_form('12345678')
        self.assertFalse(form.is_valid())

    def test_password_change_accepts_strong_password(self):
        form = self._passwd_form('Str0ng!Pass')
        self.assertTrue(form.is_valid(), form.errors)

    def test_registration_rejects_username_similar_password(self):
        # UserAttributeSimilarityValidator must receive the user instance to work.
        # 'testpwuser1' is too similar to username 'testpwuser'.
        form = self._reg_form('testpwuser1')
        self.assertFalse(form.is_valid())


class ResendActivationCaseTest(TestCase):
    def setUp(self):
        user_role_setup()
        self.user = ESPUser.objects.create_user(
            username='johndoe',
            email='johndoe@example.com',
            password='ValidPass1!',
        )
        self.user.is_active = False
        self.user.save()
        PendingActivation.objects.get_or_create(user=self.user)

    def test_resend_accepts_different_username_case(self):
        response = self.client.post('/myesp/resend/', {'username': 'JOHNDOE'})
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'registration/resend_done.html')
        self.assertEqual(len(mail.outbox), 1)

    def test_resend_rejects_wrong_case_for_inactive_without_pending(self):
        #   Without a PendingActivation row the account is not awaiting
        #   activation; the form must reject it even with matching case.
        PendingActivation.objects.filter(user=self.user).delete()
        response = self.client.post('/myesp/resend/', {'username': 'johndoe'})
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'registration/resend.html')
        self.assertEqual(len(mail.outbox), 0)

class DisableAccountPostOnlyTest(TestCase):
    def setUp(self):
        user_role_setup()
        self.user = ESPUser.objects.create(username='disableme', email='disableme@example.com')
        self.user.set_password('password')
        self.user.save()
        self.client.login(username='disableme', password='password')

    def test_get_does_not_change_account_state(self):
        # The legacy ?disable=1 GET branch must not disable an active account.
        response = self.client.get('/myesp/disableaccount/?disable=1')
        self.assertEqual(response.status_code, 200)
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_active)

        # Properly disable via POST so the legacy ?enable=1 GET branch
        # can be checked against a disabled account.
        response = self.client.post('/myesp/disableaccount/', {'action': 'disable'})
        self.assertEqual(response.status_code, 200)
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)

        # The legacy ?enable=1 GET branch must not re-enable a disabled account.
        response = self.client.get('/myesp/disableaccount/?enable=1')
        self.assertEqual(response.status_code, 200)
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)

    def test_post_without_csrf_token_is_rejected(self):
        csrf_client = Client(enforce_csrf_checks=True)
        self.assertTrue(csrf_client.login(username='disableme', password='password'))
        response = csrf_client.post('/myesp/disableaccount/', {'action': 'disable'})
        self.assertEqual(response.status_code, 403)
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_active)

    def test_post_disable_and_enable(self):
        response = self.client.post('/myesp/disableaccount/', {'action': 'disable'})
        self.assertEqual(response.status_code, 200)
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)

        response = self.client.post('/myesp/disableaccount/', {'action': 'enable'})
        self.assertEqual(response.status_code, 200)
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_active)


class MorphWelcomeCookieTest(TestCase):
    """The welcome box reads cur_* cookies, which the morph responses must set for the new user."""

    def setUp(self):
        user_role_setup()
        self.admin = ESPUser.objects.create_user(username='morph_admin', password='password', first_name='Ada')
        self.admin.makeAdmin()
        self.student = ESPUser.objects.create_user(username='morph_student', password='password', first_name='Sam')
        self.student.makeRole('Student')
        self.assertTrue(self.client.login(username='morph_admin', password='password'))

    def test_morph_and_switch_back_set_cookies_for_the_new_user(self):
        response = self.client.post(reverse('morph_into_user'), {'morph_user': self.student.id})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.cookies['cur_username'].value, 'morph_student')
        self.assertEqual(response.cookies['cur_first_name'].value, 'Sam')
        self.assertEqual(response.cookies['cur_other_user'].value, '1')

        response = self.client.get(reverse('myesp_switchback'))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.cookies['cur_username'].value, 'morph_admin')
        self.assertEqual(response.cookies['cur_first_name'].value, 'Ada')


class UserViewTeacherBioLinkTest(TestCase):
    def test_bio_link_is_for_the_viewed_teacher(self):
        """"Go to teacher bio" on /manage/userview links to that teacher, not the admin viewing it."""
        user_role_setup()
        admin = ESPUser.objects.create_user(username='bio_link_admin', password='password')
        admin.makeAdmin()
        teacher = ESPUser.objects.create_user(username='bio_link_teacher', password='password')
        teacher.makeRole('Teacher')
        self.assertTrue(self.client.login(username='bio_link_admin', password='password'))
        response = self.client.get('/manage/userview', {'username': teacher.username})
        self.assertContains(response, reverse('teacher_bio', kwargs={'tl': 'teach', 'username': teacher.username}))
        self.assertNotContains(response, reverse('teacher_bio', kwargs={'tl': 'teach', 'username': admin.username}))

    def test_page_renders_for_username_with_slash(self):
        # Bulk-created accounts skip username validation, so a `/` can reach the template
        user_role_setup()
        admin = ESPUser.objects.create_user(username='bio_link_admin', password='password')
        admin.makeAdmin()
        teacher = ESPUser.objects.create_user(username='teach/er1', password='password')
        teacher.makeRole('Teacher')
        self.assertTrue(self.client.login(username='bio_link_admin', password='password'))
        response = self.client.get('/manage/userview', {'username': teacher.username})
        self.assertContains(response, '/teach/teachers/teach/er1/bio.html')
