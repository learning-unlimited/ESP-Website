__author__    = "Individual contributors (see AUTHORS file)"
__date__      = "$DATE$"
__rev__       = "$REV$"
__license__   = "AGPL v.3"
__copyright__ = """
This file is part of the ESP Web Site
Copyright (c) 2009 by the individual contributors
  (see AUTHORS file)

The ESP Web Site is free software; you can redistribute it and/or
modify it under the terms of the GNU Affero General Public License
as published by the Free Software Foundation; either version 3
of the License, or (at your option) any later version.

This program is distributed in the hope that it will be useful,
but WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
GNU Affero General Public License for more details.

You should have received a copy of the GNU Affero General Public
License along with this program; if not, write to the Free Software
Foundation, Inc., 51 Franklin Street, Fifth Floor, Boston, MA 02110-1301, USA.

Contact information:
MIT Educational Studies Program
  84 Massachusetts Ave W20-467, Cambridge, MA 02139
  Phone: 617-253-4882
  Email: esp-webmasters@mit.edu
Learning Unlimited, Inc.
  527 Franklin St, Cambridge, MA 02139
  Phone: 617-379-0178
  Email: web-team@learningu.org
"""
import decimal

import logging
logger = logging.getLogger(__name__)

from esp.accounting.models import LineItemType
from esp.cal.models import EventType, Event
from esp.program.models import Program, ClassSection, RegistrationProfile, ScheduleMap, ProgramModule, StudentRegistration, RegistrationType, ClassCategories, ClassSubject, BooleanExpression, ScheduleConstraint, ScheduleTestOccupied, ScheduleTestCategory, ScheduleTestSectionList
from esp.qsd.models import QuasiStaticData
from esp.resources.models import Resource, ResourceRequest, ResourceType
from esp.survey.models import Question, QuestionType
from esp.users.models import ESPUser, ContactInfo, StudentInfo, TeacherInfo, Permission
from esp.web.models import NavBarCategory
from esp.tagdict.models import Tag
from django.core import mail
from django.core.exceptions import ValidationError
from django.contrib.auth.models import Group

from django.db.models import ProtectedError

from django.core.management import call_command

from django.test import LiveServerTestCase
from django.test.client import Client
from django.urls import reverse
from django import forms

from esp.program.controllers.classreg import get_custom_fields
from esp.program.controllers.lottery import LotteryAssignmentController
from esp.program.controllers.lunch_constraints import LunchConstraintGenerator
from esp.program.forms import ProgramCreationForm
from esp.program.modules.base import ProgramModuleObj
from esp.program.setup import prepare_program, commit_program
from esp.tests.factories import LOTTERY_DATES, make_user, make_program, make_class as _make_class
from esp.tests.util import CacheFlushTestCase as TestCase, user_role_setup

from collections import Counter
from datetime import datetime, timedelta
from decimal import Decimal
from random import sample
import numpy
import random
import re
import unicodedata


class _StatsDummy(object):
    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)


class DemographicsStatisticsTest(TestCase):
    def test_null_graduation_year_is_ignored(self):
        from esp.program.statistics import demographics

        form = _StatsDummy(cleaned_data={})
        profiles = [
            _StatsDummy(student_info=_StatsDummy(graduation_year=None, dob=None)),
            _StatsDummy(student_info=_StatsDummy(graduation_year=2030, dob=None)),
        ]
        result_dict = {}

        demographics(form, [], [], profiles, result_dict)

        self.assertEqual(result_dict['gradyear_data'], [(2030, 1)])


class ViewUserInfoTest(TestCase):
    def setUp(self):

        """ Set up a bunch of user accounts to play with """
        self.password = "pass1234"

        #   May fail once in a while, but it's not critical.
        self.unique_name = 'Test_UNIQUE%06d' % random.randint(0, 999999)
        self.user, created = ESPUser.objects.get_or_create(first_name=self.unique_name, last_name="User", username="testuser123543", email="server@esp.mit.edu")
        if created:
            self.user.set_password(self.password)
            self.user.save()

        self.admin, created = ESPUser.objects.get_or_create(first_name="Admin", last_name="User", username="adminuser124353", email="server@esp.mit.edu")
        if created:
            self.admin.set_password(self.password)
            self.admin.save()

        self.fake_admin, created = ESPUser.objects.get_or_create(first_name="Not An Admin", last_name="User", username="notanadminuser124353", email="server@esp.mit.edu")
        if created:
            self.fake_admin.set_password(self.password)
            self.fake_admin.save()

        self.admin.makeRole('Administrator')

    def assertStringContains(self, string, contents):
        if not (contents in string):
            self.fail("'%s' not in '%s'" % (contents, string))

    def assertNotStringContains(self, string, contents):
        if contents in string:
            self.fail("'%s' are in '%s' and shouldn't be" % (contents, string))

    def testIssue1448UsernameMatchesFirstName(self):
        """
        Test for issue: https://github.com/learning-unlimited/ESP-Website/issues/1448

        If someone creates an account with a username that is also someone else's first name or last name,
        then you can't search by that first name or last name in the admin toolbar, because you'll just be
        taken to the first account rather than the search page with the list of accounts having that name.

        This was probably considered a feature at one point. But right now it's more of a bug.
        If we really want to maintain some functionality for exact matching, maybe the results page can be
        organized so that, when there's an exact match, it says something like: "found user with username "foo",
        also found other matching users" followed by the current results page. And if there is nothing but the exact
        match, then we can have the current behavior of redirecting directly to that profile.

        Steps to reproduce:

        Create account 1 with a username abcabc.
        Create account 2 with a different username, but first name abcabc.
        Now from an admin account, search for abcabc in the admin toolbar.
        You get taken to account 1, but you might have wanted account 2.
        """
        username = 'abcabc'
        self.user.username = username
        self.user.save()

        self.admin.first_name = username
        self.admin.save()

        c = Client()
        c.login(username=self.admin.username, password=self.password)

        # Try searching by ID
        response = c.get("/manage/usersearch", { "userstr": username })
        self.assertEqual(response.status_code, 200)
        self.assertStringContains(str(response.content, encoding='UTF-8'), 'Multiple users matched the criteria that you specified')

    def testUserIDSearchOneResult(self):
        c = Client()
        c.login(username=self.admin.username, password=self.password)

        # Try searching by user ID direct hit
        response = c.get("/manage/usersearch", { "userstr": str(self.admin.id) })
        self.assertEqual(response.status_code, 302)
        self.assertStringContains(response['location'], "/manage/userview?username=%s" % self.admin.username)

    def testUserIDSearchMultipleResults(self):
        c = Client()
        c.login(username=self.admin.username, password=self.password)
        self.user.username = str(self.admin.id)
        self.user.save()

        # Try searching by ID direct hit
        response = c.get("/manage/usersearch", { "userstr": self.admin.id })
        self.assertEqual(response.status_code, 200)
        self.assertStringContains(str(response.content, encoding='UTF-8'), 'Multiple users matched the criteria that you specified')

    def testUserSearchFn(self):
        """
        Tests whether the user-search page works properly.
        Note that this doubles as a test of the find_user function,
        because this page is a very lightweight wrapper around that function.
        """
        c = Client()
        c.login(username=self.admin.username, password=self.password)

        # Try searching by username
        response = c.get("/manage/usersearch", { "userstr": str(self.fake_admin.username) })
        self.assertEqual(response.status_code, 302)
        self.assertStringContains(response['location'], "/manage/userview?username=notanadminuser124353")

        # Try some fuzzy searches
        # First name only, unique
        response = c.get("/manage/usersearch", { "userstr": self.unique_name })
        self.assertEqual(response.status_code, 302)
        self.assertStringContains(response['location'], "/manage/userview?username=testuser123543")

        # Full name, unique

        # I don't think this makes any sense, surely there is more than one

        # response = c.get("/manage/usersearch", { "userstr": "Admin User" })
        # self.assertEqual(response.status_code, 302)
        # self.assertStringContains(response['location'], "/manage/userview?username=adminuser124353")

        # Last name, not unique
        response = c.get("/manage/usersearch", { "userstr": "User" })
        self.assertEqual(response.status_code, 200)
        self.assertStringContains(str(response.content, encoding='UTF-8'), self.admin.username)
        self.assertStringContains(str(response.content, encoding='UTF-8'), self.fake_admin.username)
        self.assertStringContains(str(response.content, encoding='UTF-8'), self.user.username)
        self.assertStringContains(str(response.content, encoding='UTF-8'), 'href="/manage/userview?username=adminuser124353"')

        # Partial first name, not unique
        response = c.get("/manage/usersearch", { "userstr": "Adm" })
        self.assertEqual(response.status_code, 200)
        self.assertStringContains(str(response.content, encoding='UTF-8'), self.admin.username)
        self.assertStringContains(str(response.content, encoding='UTF-8'), self.fake_admin.username)
        self.assertNotStringContains(str(response.content, encoding='UTF-8'), self.user.username)
        self.assertStringContains(str(response.content, encoding='UTF-8'), 'href="/manage/userview?username=adminuser124353"')

        # Partial first name and last name, not unique
        response = c.get("/manage/usersearch", { "userstr": "Adm User" })
        self.assertEqual(response.status_code, 200)
        self.assertStringContains(str(response.content, encoding='UTF-8'), self.admin.username)
        self.assertStringContains(str(response.content, encoding='UTF-8'), self.fake_admin.username)
        self.assertNotStringContains(str(response.content, encoding='UTF-8'), self.user.username)
        self.assertStringContains(str(response.content, encoding='UTF-8'), 'href="/manage/userview?username=adminuser124353"')

        # Now, make sure we properly do nothing when there're no users to do anything to
        response = c.get("/manage/usersearch", { "userstr": "NotAUser9283490238" })
        self.assertStringContains(str(response.content, encoding='UTF-8'), "No user found by that name!")
        self.assertNotStringContains(str(response.content, encoding='UTF-8'), self.admin.username)
        self.assertNotStringContains(str(response.content, encoding='UTF-8'), self.fake_admin.username)
        self.assertNotStringContains(str(response.content, encoding='UTF-8'), self.user.username)
        self.assertNotStringContains(str(response.content, encoding='UTF-8'), 'href="/manage/userview?username=adminuser124353"')

    def testUserInfoPage(self):
        """ Tests the /manage/userview view, that displays information about arbitrary users to admins """
        c = Client()
        self.assertTrue( c.login(username=self.admin.username, password=self.password), "Couldn't log in as admin" )

        # Test to make sure we can get a user's page
        # (I'm just going to assume that the template renders properly;
        # too lame to do a real thorough test of it...)
        response = c.get("/manage/userview", { 'username': self.user.username })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['user'].id, self.user.id)
        self.assertTrue(self.user.username in str(response.content, encoding='UTF-8'))
        self.assertTrue(self.user.first_name in str(response.content, encoding='UTF-8'))
        self.assertTrue(self.user.last_name in str(response.content, encoding='UTF-8'))
        self.assertTrue(str(self.user.id) in str(response.content, encoding='UTF-8'))

        # Test to make sure we get an error when username parameter is missing
        response = c.get("/manage/userview")
        self.assertEqual(response.status_code, 500)
        self.assertIn(b'must specify a username', response.content)

        # Test to make sure we get an error on an unknown user
        response = c.get("/manage/userview", { 'username': "NotARealUser" })
        self.assertEqual(response.status_code, 500)

        # Now, make sure that only admins can view this page
        self.assertTrue( c.login(username=self.fake_admin.username, password=self.password), "Couldn't log in as fake admin" )
        response = c.get("/manage/userview", { 'username': self.user.username })
        self.assertEqual(response.status_code, 403)

    def testVolunteerUserviewFallback(self):
        """ Test that a volunteer with no RegistrationProfile gets a program context from current_programs() """
        from esp.program.models import Program
        c = Client()
        self.assertTrue(c.login(username=self.admin.username, password=self.password), "Couldn't log in as admin")

        # Create a volunteer user with no RegistrationProfile
        volunteer, created = ESPUser.objects.get_or_create(
            username='testvolunteer999',
            defaults={'first_name': 'Test', 'last_name': 'Volunteer', 'email': 'vol@esp.mit.edu'}
        )
        if created:
            volunteer.set_password(self.password)
            volunteer.save()

        # Confirm volunteer has no profile
        self.assertIsNone(volunteer.get_last_program_with_profile())

        # userview should still return 200 even with no profile
        response = c.get("/manage/userview", { 'username': volunteer.username })
        self.assertEqual(response.status_code, 200)

        volunteer.delete()

    def testVolunteerLastActiveProgram(self):
        """ A user who only volunteers (no RegistrationProfile) should still have
            their program returned by get_last_active_program(), even though the
            profile-only get_last_program_with_profile() returns None for them. """
        from esp.program.models import VolunteerRequest, VolunteerOffer

        # Create a volunteer user with no RegistrationProfile
        volunteer, created = ESPUser.objects.get_or_create(
            username='testvolunteer998',
            defaults={'first_name': 'Active', 'last_name': 'Volunteer', 'email': 'vol2@esp.mit.edu'}
        )
        if created:
            volunteer.set_password(self.password)
            volunteer.save()

        # Sign the volunteer up for a shift on a real program, reusing a
        # timeslot that make_program() already created (VolunteerRequest just
        # needs some cal.Event; its type is irrelevant to get_last_active_program).
        program = make_program()
        timeslot = list(program.getTimeSlots())[0]
        vr = VolunteerRequest.objects.create(program=program, timeslot=timeslot, num_volunteers=1)
        VolunteerOffer.objects.create(user=volunteer, request=vr)

        # The profile-only method still finds nothing (no RegistrationProfile)...
        self.assertIsNone(volunteer.get_last_program_with_profile())
        # ...but get_last_active_program() picks up the volunteered program.
        self.assertEqual(volunteer.get_last_active_program(), program)

        volunteer.delete()

    def tearDown(self):
        self.user.delete()
        self.admin.delete()
        self.fake_admin.delete()

class ProfileTest(TestCase):

    def testAcctCreate(self):
        self.u=ESPUser.objects.create_user(
            first_name='bob',
            last_name='jones',
            username='bjones',
            email='test@bjones.com',
            # is_staff=True,
        )
        self.u.set_password('123!@#')
        self.u.save()
        self.group=Group(name='Test Group')
        self.group.save()
        self.u.groups.add(self.group)
        self.assertEqual(ESPUser.objects.get(username='bjones'), self.u)
        self.assertEqual(Group.objects.get(name='Test Group'), self.group)

def make_student_lottery_optional():
    """Test programs turn on every module, including the student lottery, which as a required step would
    keep students it hasn't selected away from the other student modules. Call before the program's modules
    are set up."""
    ProgramModule.objects.filter(handler='StudentRegPhaseZero').update(required=False)


class ProgramHappenTest(TestCase):
    """
    Make a program happen!
    This test case runs through a bunch of essential pages.
    It mostly just makes sure they don't error out.
    """

    def loginAdmin(self):
        self.assertEqual( self.client.login(username='ubbadmubbin', password='pubbasswubbord'), True, 'Oops, login failed!' )
    def loginTeacher(self):
        self.assertEqual( self.client.login(username='tubbeachubber', password='pubbasswubbord'), True, 'Oops, login failed!' )
    def loginStudent(self):
        self.assertEqual( self.client.login(username='stubbudubbent', password='pubbasswubbord'), True, 'Oops, login failed!' )

    def setUp(self):
        #create Groups for userroles
        user_role_setup()

        def makeuser(f, l, un, email, p):
            u = ESPUser.objects.create_user(first_name=f, last_name=l, username=un, email=email)
            u.set_password(p)
            u.save()
            return u

        # make people -- presumably we're testing actual account creation elsewhere
        self.admin = makeuser('Ubbad', 'Mubbin', 'ubbadmubbin', 'ubbadmubbin@esp.mit.edu', 'pubbasswubbord')
        self.student = makeuser('Stubbu', 'Dubbent', 'stubbudubbent', 'stubbudubbent@esp.mit.edu', 'pubbasswubbord')
        self.teacher = makeuser('Tubbea', 'Chubber', 'tubbeachubber', 'tubbeachubber@esp.mit.edu', 'pubbasswubbord')

        self.admin.makeRole("Administrator")
        self.student.makeRole("Student")
        self.teacher.makeRole("Teacher")

    def makeprogram(self):
        """ Test program creation through the web form. """
        # Make stuff that a program needs
        make_student_lottery_optional()
        ClassCategories.objects.create(symbol='X', category='Everything')
        ClassCategories.objects.create(symbol='N', category='Nothing')
        ProgramModule.objects.create(link_title='Default Module', admin_title='Default Module (do stuff)', module_type='learn', handler='StudentRegCore', seq=0, required=False)
        ProgramModule.objects.create(link_title='Register Your Classes', admin_title='Teacher Class Registration', module_type='teach', handler='TeacherClassRegModule',
            inline_template='listclasses.html', seq=10, required=False)
        ProgramModule.objects.create(link_title='Sign up for Classes', admin_title='Student Class Registration', module_type='learn', handler='StudentClassRegModule',
            seq=10, required=True)
        ProgramModule.objects.create(link_title='Sign up for a Program', admin_title='Student Registration Core', module_type='learn', handler='StudentRegCore',
            seq=-9999, required=False)

        # Admin logs in
        self.loginAdmin()
        # Admin prepares program
        prog_dict = {
                'term': '3001_Winter',
                'term_friendly': 'Winter 3001',
                'grade_min': '7',
                'grade_max': '12',
                'director_email': 'info@test.learningu.org',
                'program_size_max': '3000',
                'program_type': 'Prubbogrubbam!',
                'program_modules': [x.id for x in ProgramModule.objects.all()],
                'class_categories': [x.id for x in ClassCategories.objects.all()],
                'admins': self.admin.id,
                'teacher_reg_start': '2000-01-01 00:00:00',
                'teacher_reg_end':   '3001-01-01 00:00:00',
                'student_reg_start': '2000-01-01 00:00:00',
                'student_reg_end':   '3001-01-01 00:00:00',
                'publish_start':     '2000-01-01 00:00:00',
                'publish_end':       '3001-01-01 00:00:00',
                'base_cost':         '666',
                **LOTTERY_DATES,
            }
        self.client.post('/manage/newprogram', prog_dict)
        self.client.post('/manage/newprogram?checked=1', {})

        # Now test correctness...
        self.prog = Program.by_prog_inst('Prubbogrubbam', prog_dict['term'])
        # Name
        self.assertEqual( self.prog.niceName(), 'Prubbogrubbam! Winter 3001', 'Program creation failed.' )
        # Options
        self.assertEqual(
            [str(x) for x in
                [self.prog.grade_min,         self.prog.grade_max,
                 self.prog.director_email,    self.prog.program_size_max] ],
            [str(x) for x in
                [prog_dict['grade_min'],      prog_dict['grade_max'],
                 prog_dict['director_email'], prog_dict['program_size_max']] ],
            'Program options not properly set.' )
        # Program Cost
        self.assertEqual(
            Decimal(LineItemType.objects.get(required=True, program=self.prog).amount),
            Decimal(prog_dict['base_cost']),
            'Program admission cost not set properly.' )

    def teacherreg(self):
        """ Test teacher registration (currently just class reg) through the web form. """

        # Just register a class for now.
        # Make rooms & times, since I'm too lazy to do that as a test just yet.

        self.assertTrue( self.prog.classes().count() == 0, 'Website thinks empty program has classes')
        user_obj = ESPUser.objects.get(username='tubbeachubber')
        self.assertTrue( user_obj.getTaughtClasses().count() == 0, "User tubbeachubber is teaching classes that don't exist")
        self.assertTrue( user_obj.getTaughtSections().count() == 0, "User tubbeachubber is teaching sections that don't exist")

        timeslot_type = EventType.get_from_desc('Class Time Block')
        now = datetime.now()
        self.timeslot = Event.objects.create(program=self.prog, description='Now', short_description='Right now',
            start=now, end=now+timedelta(0, 3600), event_type=timeslot_type )

        # Make some other time slots
        Event.objects.create(program=self.prog, description='Never', short_description='Never Ever',
            start=now+timedelta(0, 3600), end=now+timedelta(0, 2*3600), event_type=timeslot_type )
        Event.objects.create(program=self.prog, description='Never', short_description='Never Ever',
            start=now+timedelta(0, 2*3600), end=now+timedelta(0, 3*3600), event_type=timeslot_type )
        Event.objects.create(program=self.prog, description='Never', short_description='Never Ever',
            start=now+timedelta(0, 3*3600), end=now+timedelta(0, 4*3600), event_type=timeslot_type )

        classroom_type = ResourceType.objects.create(name='Classroom', consumable=False, priority_default=0,
            description='Each classroom or location is a resource; almost all classes need one.')
        self.classroom = Resource.objects.create(name='Nowhere', num_students=50, res_type=classroom_type, event=self.timeslot)

        # Teacher logs in and posts class
        self.loginTeacher()
        num_sections = 3
        class_dict = {
            'title': 'Chairing',
            'category': self.prog.class_categories.all()[0].id,
            'class_info': 'Chairing is fun!',
            'prereqs': 'A chair.',
            'duration': self.prog.getDurations()[0][0],
            'num_sections': str(num_sections),
            'session_count': '1',
            'grade_min': self.prog.grade_min,
            'grade_max': self.prog.grade_max,
            'class_size_max': '10',
            'allow_lateness': 'False',
            'message_for_directors': 'Hi chairs!',
            'class_reg_page': '1',
            'hardness_rating': '**',
            #   Additional keys to test resource forms:
            'request-TOTAL_FORMS': '2',
            'request-INITIAL_FORMS': '2',
            'request-MAX_NUM_FORMS': '1000',
            'request-0-resource_type': str(ResourceType.get_or_create('Classroom').id),
            'request-0-desired_value': 'Lecture',
            'request-1-resource_type': str(ResourceType.get_or_create('A/V').id),
            'request-1-desired_value': 'LCD projector',
            'restype-TOTAL_FORMS': '0',
            'restype-INITIAL_FORMS': '0',
            'restype-MAX_NUM_FORMS': '1000',
        }

        #   Fill in required fields from any custom forms used by the program
        #   This should be improved in the future (especially if we have dynamic forms)
        custom_fields_dict = get_custom_fields()
        for field in custom_fields_dict:
            if isinstance(custom_fields_dict[field], forms.ChoiceField):
                class_dict[field] = custom_fields_dict[field].choices[0][0]
            else:
                class_dict[field] = 'foo'

        # Check that stuff went through correctly
        response = self.client.post('%smakeaclass' % self.prog.get_teach_url(), class_dict)

        # check prog.classes
        classes = self.prog.classes()
        self.assertEqual( classes.count(), 1, 'Classes failing to show up in program' )
        self.classsubject = classes[0]

        # check the title ise good
        self.assertEqual( str(self.classsubject.title), str(class_dict['title']), 'Failed to save title.' )

        # check getTaughtClasses
        getTaughtClasses = user_obj.getTaughtClasses()
        self.assertEqual( getTaughtClasses.count(), 1, "User's getTaughtClasses is the wrong size" )
        self.assertEqual( getTaughtClasses[0], self.classsubject, "User's getTaughtClasses is wrong" )
        # repeat with program-specific one
        getTaughtClasses = user_obj.getTaughtClasses()
        self.assertEqual( getTaughtClasses.count(), 1, "User's getTaughtClasses is the wrong size" )
        self.assertEqual( getTaughtClasses[0], self.classsubject, "User's getTaughtClasses is wrong" )

        # check getTaughtSections
        getTaughtSections = user_obj.getTaughtSections()
        self.assertEqual( getTaughtSections.count(), num_sections, "User tubbeachubber is not teaching the right number of sections" )
        for section in getTaughtSections:
            self.assertEqual( section.parent_class, self.classsubject, "Created section has incorrect parent_class." )
        # repeat with program-specific one
        getTaughtSections = user_obj.getTaughtSections(program=self.prog)
        self.assertEqual( getTaughtSections.count(), num_sections, "User tubbeachubber is not teaching the right number of sections" )
        for section in getTaughtSections:
            self.assertEqual( section.parent_class, self.classsubject, "Created section has incorrect parent_class." )

    def studentreg(self):
        # Check that you're in no classes
        self.assertEqual( self.student.getEnrolledClasses().count(), 0, "Student incorrectly enrolled in a class" )
        self.assertEqual( self.student.getEnrolledSections().count(), 0, "Student incorrectly enrolled in a section")

        # Approve and schedule a class, because I'm too lazy to have this run as a test just yet.
        self.classsubject.accept()
        sec = self.classsubject.sections.all()[0]
        sec.meeting_times.add(self.timeslot)
        sec.assignClassRoom(self.classroom)

        # shortcut student profile creation -- presumably we're also testing this elsewhere
        thisyear = ESPUser.program_schoolyear(self.prog)
        prof = RegistrationProfile.getLastForProgram(self.student, self.prog)
        prof.contact_user = ContactInfo.objects.create( user=self.student, first_name=self.student.first_name, last_name=self.student.last_name, e_mail=self.student.email )
        prof.student_info = StudentInfo.objects.create( user=self.student, graduation_year=ESPUser.YOGFromGrade(10, ESPUser.program_schoolyear(self.prog)), dob=datetime(thisyear-15, 1, 1) )
        prof.save()

        # Student logs in and signs up for classes
        self.loginStudent()
        response = self.client.get('%sstudentreg' % self.prog.get_learn_url())
        reg_dict = {
            'class_id': self.classsubject.id,
            'section_id': sec.id,
        }

        # Try signing up for a class.
        self.client.post('%saddclass' % self.prog.get_learn_url(), reg_dict)

        sr = StudentRegistration.objects.all()[0]

        enrolled = RegistrationType.get_cached(name='Enrolled',
                                               category='student')
        self.assertTrue( StudentRegistration.valid_objects().filter(user=self.student, section=sec,
            relationship=enrolled).count() > 0, 'Registration failed.')

        # Check that you're in it now
        self.assertEqual( self.student.getEnrolledClasses().count(), 1, "Student not enrolled in exactly one class" )
        self.assertEqual( self.student.getEnrolledSections().count(), 1, "Student not enrolled in exactly one section" )

        # Try dropping a class.
        self.client.get('%sclearslot/%s' % (self.prog.get_learn_url(), self.timeslot.id))
        self.assertFalse( StudentRegistration.valid_objects().filter(user=self.student, section=sec,
            relationship=enrolled).count() > 0, 'Registration failed.')

        # Check that you're in no classes
        self.assertEqual( self.student.getEnrolledClasses().count(), 0, "Student incorrectly enrolled in a class" )
        self.assertEqual( self.student.getEnrolledSections().count(), 0, "Student incorrectly enrolled in a section")

    def runTest(self):
        self.makeprogram()
        self.teacherreg()
        self.studentreg()

class ProgramFrameworkTest(TestCase):
    """ A test case that initializes a program with the parameters passed to setUp().
        Everything is done with get_or_create so it can be run multiple times in the
        same session.

        This is intended to facilitate the writing of unit tests for program modules
        and other functions that deal with program-specific data.  Once the setUp()
        function is called, you can use self.students, self.teachers, self.program
        and the settings.
    """

    def setUp(self, *args, **kwargs):
        #   Default parameters
        settings = {'num_timeslots': 3,
                    'timeslot_length': 50,
                    'timeslot_gap': 10,
                    'room_capacity': 30,
                    'num_categories': 2,
                    'num_rooms': 4,
                    'num_teachers': 5,
                    'classes_per_teacher': 2,
                    'sections_per_class': 1,
                    'num_students': 10,
                    'num_admins': 1,
                    'modules': ProgramModule.objects.all(),
                    'program_type': 'TestProgram',
                    'program_instance_name': '2222_Summer',
                    'program_instance_label': 'Summer 2222',
                    'start_time': datetime(2222, 7, 7, 7, 5),
                    'base_cost': 666,
                    'sibling_discount': 0
                    }

        #   Override parameters explicitly
        for key in settings:
            if key in kwargs:
                settings[key] = kwargs[key]

        self.settings = settings

        #   Create class categories
        self.categories = []
        for i in range(settings['num_categories']):
            cat, created = ClassCategories.objects.get_or_create(category='Category %d' % i, symbol=chr(65+i))
            self.categories.append(cat)

        #   Create users
        self.students = [
            make_user('Student', username='student%04d' % i)
            for i in range(settings['num_students'])
        ]
        self.teachers = [
            make_user('Teacher', username='teacher%04d' % i)
            for i in range(settings['num_teachers'])
        ]
        self.admins = [
            make_user('Administrator', username='admin%04d' % i)
            for i in range(settings['num_admins'])
        ]

        #   Create the program
        make_student_lottery_optional()
        self.program = make_program(
            program_type=settings['program_type'],
            instance_name=settings['program_instance_name'],
            instance_label=settings['program_instance_label'],
            base_cost=settings['base_cost'],
            sibling_discount=settings['sibling_discount'],
            num_timeslots=settings['num_timeslots'],
            timeslot_length=settings['timeslot_length'],
            timeslot_gap=settings['timeslot_gap'],
            start_time=settings['start_time'],
            num_rooms=settings['num_rooms'],
            room_capacity=settings['room_capacity'],
            admins=self.admins,
            categories=self.categories,
            modules=settings['modules'],
        )

        #   Populate convenience attributes from the created program
        self.event_type = EventType.get_from_desc('Class Time Block')
        self.timeslots = self.program.getTimeSlots()
        self.rooms = self.program.getClassrooms()

        #   Create classes and sections
        subject_count = 0
        for t in self.teachers:
            for i in range(settings['classes_per_teacher']):
                current_category = self.categories[subject_count % settings['num_categories']]
                _make_class(
                    program=self.program,
                    teacher=t,
                    title='Test class %d' % subject_count,
                    category=current_category,
                    class_size_max=settings['room_capacity'],
                    class_info='Description %d!' % subject_count,
                    sections=settings['sections_per_class'],
                    accept=True,
                )
                subject_count += 1

        #   Give the program its own QSD main-page
        (qsd, created) = QuasiStaticData.objects.get_or_create(url='learn/%s/index' % self.program.url,
                                              name="learn:index",
                                              title=self.program.niceName(),
                                              content="Welcome to %s!  Click <a href='studentreg'>here</a> to go to Student Registration.  Click <a href='catalog'>here</a> to view the course catalog.",
                                              author=self.admins[0],
                                              nav_category=NavBarCategory.objects.get_or_create(name="learn", long_explanation="", include_auto_links=False)[0])

    #   Helper function to give the program a schedule.
    #   Does not get called by default, but subclasses can call it.
    def schedule_randomly(self):
        #   Clear scheduled classes to get a clean schedule
        for cls in self.program.classes():
            for sec in cls.get_sections():
                sec.clearRooms()
                sec.clear_meeting_times()
        #   Force availability
        for t in self.teachers:
            for ts in self.program.getTimeSlots():
                t.addAvailableTime(self.program, ts)
        for cls in self.program.classes():
            for sec in cls.get_sections():
                vt = sec.viable_times()
                if len(vt) > 0:
                    sec.assign_start_time(random.choice(vt))
                    vr = sec.viable_rooms()
                    if len(vr) > 0:
                        sec.assign_room(random.choice(vr))

    def add_user_profiles(self):
        """Helper function to give each user a profile so they can register.

        Does not get called by default, but subclasses can call it.
        """
        for student in self.students:
            student_studentinfo = StudentInfo(user=student, graduation_year=ESPUser.program_schoolyear(self.program)+2)
            student_studentinfo.save()
            student_regprofile = RegistrationProfile(user=student, program=self.program, student_info=student_studentinfo, most_recent_profile=True)
            student_regprofile.save()
        for teacher in self.teachers:
            teacher_teacherinfo = TeacherInfo(user=teacher)
            teacher_teacherinfo.save()
            phone = sample(["+12014265797", "+16029765219", "+12129128570", "+12017431401", "+19717602037"], 1)[0]
            teacher_contactinfo = ContactInfo(
                user=teacher,
                first_name=teacher.first_name,
                last_name=teacher.last_name,
                e_mail=teacher.email,
                phone_day=phone,
                phone_cell=phone,
            )
            teacher_contactinfo.save()
            teacher_regprofile = RegistrationProfile(
                user=teacher,
                program=self.program,
                teacher_info=teacher_teacherinfo,
                contact_user=teacher_contactinfo,
                most_recent_profile=True,
            )
            teacher_regprofile.save()

    # For backwards compatibility.
    add_student_profiles = add_user_profiles

    #   Helper function to put the students in classes.
    #   Does not get called by default, but subclasses can call it.
    def classreg_students(self):
        ignore_ts = []
        for student in self.students:
            schedule_full = False
            while not schedule_full:
                sm = ScheduleMap(student, self.program)
                empty_slots = [x for x in list(sm.map.keys()) if x not in ignore_ts and len(sm.map[x]) == 0]
                if len(empty_slots) == 0:
                    schedule_full = True
                    break
                target_ts = random.choice(empty_slots)
                if self.program.sections().filter(meeting_times=target_ts).exists():
                    sec = random.choice(self.program.sections().filter(meeting_times=target_ts))
                    sec.preregister_student(student, fast_force_create=True)
                else:
                    ignore_ts.append(target_ts)

    # Helper function to create another program in the past
    # Does not get called by default, but subclasses can call it
    def create_past_program(self):
        # Make a program
        prog_form_values = {
                'term': '1901_Spring',
                'term_friendly': 'Spring 1901',
                'grade_min': '7',
                'grade_max': '12',
                'director_email': 'info@test.learningu.org',
                'program_size_max': '3000',
                'program_type': 'TestProgramPast',
                'program_modules': [x.id for x in ProgramModule.objects.all()],
                'class_categories': [x.id for x in self.categories],
                'admins': [x.id for x in self.admins],
                'teacher_reg_start': '1901-01-01 00:00:00',
                'teacher_reg_end':   '2000-01-01 00:00:00',
                'student_reg_start': '1901-01-01 00:00:00',
                'student_reg_end':   '2000-01-01 00:00:00',
                'student_lottery_start': '1901-01-01 00:00:00',
                'student_lottery_end':   '1901-02-01 00:00:00',
                'class_lottery_start':   '1901-02-01 00:00:00',
                'class_lottery_end':     '1901-03-01 00:00:00',
                'class_reg_start':       '1901-03-01 00:00:00',
                'base_cost':         '666',
                'finaid_cost':       '37',
            }
        pcf = ProgramCreationForm(prog_form_values)
        if not pcf.is_valid():
            logger.info("ProgramCreationForm errors")
            logger.info(pcf.data)
            logger.info(pcf.errors)
            logger.info(prog_form_values)
            raise Exception('Problem creating a past program')

        temp_prog = pcf.save(commit=False)
        (perms, modules) = prepare_program(temp_prog, pcf.cleaned_data)

        new_prog = pcf.save(commit=False) # don't save, we need to fix it up:

        #   Filter out unwanted characters from program type to form URL
        ptype_slug = re.sub(r'[-\s]+', '_', re.sub(r'[^\w\s-]', '', unicodedata.normalize('NFKD', pcf.cleaned_data['program_type'])).strip())
        new_prog.url = ptype_slug + "/" + pcf.cleaned_data['term']
        new_prog.name = pcf.cleaned_data['program_type'] + " " + pcf.cleaned_data['term_friendly']
        new_prog.save()
        pcf.save_m2m()

        commit_program(new_prog, perms, pcf.cleaned_data['base_cost'])

        self.new_prog = new_prog

        #   Default parameters
        past_settings = {'num_timeslots': 3,
                    'timeslot_length': 50,
                    'timeslot_gap': 10,
                    'start_time': datetime(1901, 7, 7, 7, 5),
                    }

        #   Create timeblocks
        event_type = EventType.get_from_desc('Class Time Block')
        for i in range(past_settings['num_timeslots']):
            start_time = past_settings['start_time'] + timedelta(minutes=i * (past_settings['timeslot_length'] + past_settings['timeslot_gap']))
            end_time = start_time + timedelta(minutes=past_settings['timeslot_length'])
            event, created = Event.objects.get_or_create(program=self.new_prog, event_type=event_type, start=start_time, end=end_time, short_description='Slot %i' % i, description=start_time.strftime("%H:%M %m/%d/%Y"))

class RegistrationProfileTest(ProgramFrameworkTest):

    def test_getLastForProgram_does_not_auto_save(self):
        student = ESPUser.objects.create_user(
            first_name='Test',
            last_name='Student',
            username='teststudent1450',
            email='teststudent1450@example.com',
        )

        self.assertEqual(
            RegistrationProfile.objects.filter(user=student, program=self.program).count(), 0)

        profile = RegistrationProfile.getLastForProgram(student, self.program)

        self.assertEqual(profile.program, self.program)
        self.assertIsNone(profile.id)
        self.assertEqual(
            RegistrationProfile.objects.filter(user=student, program=self.program).count(), 0)

        profile.save()
        self.assertIsNotNone(profile.id)
        self.assertEqual(
            RegistrationProfile.objects.filter(user=student, program=self.program).count(), 1)

    def test_getLastForProgram_with_existing_profile(self):
        student = ESPUser.objects.create_user(
            first_name='Test2',
            last_name='Student',
            username='teststudent1450b',
            email='teststudent1450b@example.com',
        )

        profile = RegistrationProfile.objects.create(
            user=student,
            program=self.program,
            most_recent_profile=True
        )
        original_id = profile.id

        retrieved = RegistrationProfile.getLastForProgram(student, self.program)
        self.assertEqual(retrieved.id, original_id)
        self.assertEqual(retrieved.program, self.program)

    def test_getLastForProgram_does_not_mutate_cached_last_profile(self):
        student = ESPUser.objects.create_user(
            first_name='Test3',
            last_name='Student',
            username='teststudent1450c',
            email='teststudent1450c@example.com',
        )

        last_profile = RegistrationProfile.getLastProfile(student)
        self.assertIsNone(last_profile.program)

        profile_for_program = RegistrationProfile.getLastForProgram(student, self.program)
        self.assertEqual(profile_for_program.program, self.program)

        last_profile_again = RegistrationProfile.getLastProfile(student)
        self.assertIsNone(last_profile_again.program)

class ProgramCapTest(ProgramFrameworkTest):
    """Test various forms of program cap."""
    def setUp(self):
        super().setUp(num_students=20)
        self.schedule_randomly()
        # The students it creates will be in 10th grade.
        self.add_user_profiles()

        self.tenth_graders = self.students[:-10]
        # Make some be in 11th grade
        self.eleventh_graders = self.students[-10:-5]
        for student in self.eleventh_graders:
            student.set_grade(student.getGrade() + 1)
        # Make some be in 9th grade
        self.ninth_graders = self.students[-5:]
        for student in self.ninth_graders:
            student.set_grade(student.getGrade() - 1)

    def test_cap_0(self):
        self.program.program_size_max = 0
        self.program.save()
        for user in self.students:
            # Assert that everyone can join the program.
            self.assertTrue(self.program.user_can_join(user))

    def test_cap_none(self):
        self.program.program_size_max = None
        self.program.save()
        for user in self.students:
            # Assert that everyone can join the program.
            self.assertTrue(self.program.user_can_join(user))

    def test_cap_without_classreg_module(self):
        # Without StudentClassRegModule there is no 'classreg' key, which the
        # cap checks used to index unconditionally and 500 the reg page.
        classreg_modules = list(self.program.program_modules.filter(handler='StudentClassRegModule'))
        self.assertTrue(classreg_modules)
        self.program.program_modules.remove(*classreg_modules)
        self.program.save()

        self.assertNotIn('classreg', self.program.students())
        self.assertEqual(self.program._students_in_program(), 0)
        self.assertEqual(self.program._students_in_program_in_grades([10]), 0)
        self.assertFalse(self.program._student_is_in_program(self.students[0]))
        for user in self.students:
            self.assertTrue(self.program.user_can_join(user))

    def test_simple_cap(self):
        enrolled, _ = RegistrationType.objects.get_or_create(
            name='Enrolled', category='student')
        self.program.program_size_max = 3
        self.program.save()
        for user in self.students[:3]:
            # Assert that the first 3 users can join.
            self.assertTrue(self.program.user_can_join(user))
            # Join the program!
            StudentRegistration.objects.create(
                user=user, section=self.program.sections()[0],
                relationship=enrolled)
        for user in self.students[3:]:
            # Assert that no more users may join, no matter their grade.
            self.assertFalse(self.program.user_can_join(user))
        for user in self.students[:3]:
            # Assert that the first 3 users can still register (because they're
            # already in the program)
            self.assertTrue(self.program.user_can_join(user))
        # Clean up
        StudentRegistration.objects.filter(
            section__parent_class__parent_program=self.program).delete()

    def test_grade_based_cap(self):
        enrolled, _ = RegistrationType.objects.get_or_create(
            name='Enrolled', category='student')
        Tag.objects.create(key='program_size_by_grade',
                           value='{"10": 5, "11-12": 2}',
                           target=self.program)

        for user in self.tenth_graders[:5]:
            # Assert that the first 5 10th graders can join.
            self.assertTrue(self.program.user_can_join(user))
            # Join the program!
            StudentRegistration.objects.create(
                user=user, section=self.program.sections()[0],
                relationship=enrolled)
        for user in self.tenth_graders[5:]:
            # Assert that no more 10th graders may join.
            self.assertFalse(self.program.user_can_join(user))

        for user in self.eleventh_graders[:2]:
            # Assert that the first 2 11th graders can join.
            self.assertTrue(self.program.user_can_join(user))
            # Join the program!
            StudentRegistration.objects.create(
                user=user, section=self.program.sections()[0],
                relationship=enrolled)
        for user in self.eleventh_graders[2:]:
            # Assert that no more 11th graders may join.
            self.assertFalse(self.program.user_can_join(user))
        for user in self.eleventh_graders[:2]:
            # Assert that students who have already registered can still join.
            self.assertTrue(self.program.user_can_join(user))

        for user in self.ninth_graders:
            # Assert that any number of 9th graders can join.
            self.assertTrue(self.program.user_can_join(user))
            # Join the program!
            StudentRegistration.objects.create(
                user=user, section=self.program.sections()[0],
                relationship=enrolled)

        # Clean up
        StudentRegistration.objects.filter(
            section__parent_class__parent_program=self.program).delete()
        Tag.objects.filter(key='program_size_by_grade').delete()


class ProgramDeleteResourceCleanupTest(ProgramFrameworkTest):
    """Program deletion cleans up program-scoped resource data without leaving
    protected resource relations behind."""

    def test_delete_program_with_program_resource_type(self):
        restype = ResourceType.objects.create(
            name='Program-only resource type',
            description='',
            program=self.program,
        )
        resource = Resource.objects.create(
            name='Program classroom',
            num_students=30,
            res_type=restype,
            event=self.timeslots[0],
        )
        request = ResourceRequest.objects.create(
            desired_value='Projector',
            res_type=restype,
            target=self.program.sections()[0],
        )

        program_id = self.program.id
        restype_id = restype.id
        resource_id = resource.id
        request_id = request.id

        try:
            self.program.delete()
        except ProtectedError:
            self.fail('Program deletion should not fail due to protected resource relations.')

        self.assertFalse(Program.objects.filter(id=program_id).exists())
        self.assertFalse(ResourceType.objects.filter(id=restype_id).exists())
        self.assertFalse(Resource.objects.filter(id=resource_id).exists())
        self.assertFalse(ResourceRequest.objects.filter(id=request_id).exists())


def randomized_attrs(program):
    section_list = list(program.sections())
    random.shuffle(section_list)
    timeslot_list = list(program.getTimeSlots())
    random.shuffle(timeslot_list)
    return (section_list, timeslot_list)

class ScheduleMapTest(ProgramFrameworkTest):
    """ Fiddle around with a student's schedule and ensure the changes are
        properly reflected in their schedule map.
    """
    def runTest(self):
        def occupied_slots(smap):
            result = []
            for key in smap:
                if len(smap[key]) > 0:
                    result.append(key)
            return result

        #   Initialize
        student = self.students[0]
        program = self.program
        (section_list, timeslot_list) = randomized_attrs(program)
        section1 = section_list[0]
        section2 = section_list[1]
        ts1 = timeslot_list[0]
        ts2 = timeslot_list[1]
        modules = program.getModules()
        scrmi = program.studentclassregmoduleinfo

        #   Check that the map starts out empty
        sm = ScheduleMap(student, program)
        self.assertTrue(len(occupied_slots(sm.map)) == 0, 'Initial schedule map not empty.')

        #   Put the student in a class and check that it's there
        section1.assign_start_time(ts1)
        section1.preregister_student(student)

        section1 = ClassSection.objects.get(id=section1.id)  ## Go get the class (and its size) again
        self.assertEqual(section1.num_students(), 1, "Cache error, didn't correctly update the number of students in the class")
        self.assertEqual(section1.num_students(), ClassSection.objects.get(id=section1.id).enrolled_students, "Triggers error, didn't update enrolled_students with the new enrollee")
        sm = ScheduleMap(student, program)

        self.assertTrue(occupied_slots(sm.map) == [ts1.id], 'Schedule map is not occupied at (only) the specified ' +
                'timeslot ({}). Occupied slot(s) is/are {}'.format(ts1.id, occupied_slots(sm.map)))
        self.assertTrue(sm.map[ts1.id] == [section1], 'Schedule map contains incorrect value at specified timeslot.')

        #   Reschedule the section and check
        section1.assign_start_time(ts2)
        sm = ScheduleMap(student, program)
        self.assertTrue(occupied_slots(sm.map) == [ts2.id], 'Schedule map incorrectly handled rescheduled section.')
        self.assertTrue(sm.map[ts2.id] == [section1], 'Schedule map contains incorrect section in rescheduled timeslot.')

        #   Double-book the student and make sure both classes show up
        section2.assign_start_time(ts2)
        section2.preregister_student(student)
        sm = ScheduleMap(student, program)
        self.assertTrue(occupied_slots(sm.map) == [ts2.id], 'Schedule map did not identify double-booked timeslot.')
        self.assertTrue(set(sm.map[ts2.id]) == {section1, section2}, 'Schedule map contains incorrect sections in double-booked timeslot.')

        #   Remove the student and check that the map is empty again
        section1.unpreregister_student(student)
        section2.unpreregister_student(student)
        section1 = ClassSection.objects.get(id=section1.id)  ## Go get the class (and its size) again
        section2 = ClassSection.objects.get(id=section2.id)  ## Go get the class (and its size) again
        self.assertEqual(section1.num_students(), 0, "Cache error, didn't register a student being un-registered")
        self.assertEqual(section1.num_students(), section1.enrolled_students, "Triggers error, didn't update enrolled_students with the new un-enrollee")
        sm = ScheduleMap(student, program)
        self.assertTrue(len(occupied_slots(sm.map)) == 0, 'Schedule map did not clear properly.')

class BooleanLogicTest(TestCase):
    """ Verify that the Boolean logic models underlying schedule constraints are
        working correctly.
    """
    def runTest(self):
        #   Create a logic expression with default values
        exp, created = BooleanExpression.objects.get_or_create(label='bltestexp')
        a = exp.add_token('1')
        exp.add_token('not')
        b = exp.add_token('0')
        exp.add_token('not')
        exp.add_token('or')
        c = exp.add_token('0')
        exp.add_token('and')
        d = exp.add_token('1')
        e = exp.add_token('0')
        exp.add_token('and')
        exp.add_token('not')
        exp.add_token('or')

        #   Verify that it returns the right result
        self.assertTrue(exp.evaluate(), 'Incorrect Boolean logic result')

        #   Change some values and check again
        e.text = '1'
        e.save()
        self.assertFalse(exp.evaluate(), 'Incorrect Boolean logic result')

class ScheduleConstraintTest(ProgramFrameworkTest):
    """ This unit test has 2 purposes:
        1. Test the ScheduleTest* classes that act as BooleanTokens and
           compute whether certain conditions on a student's schedule are true.
        2. Test whether ScheduleConstraints can track relationships
           between the results of these tests.
    """
    def runTest(self):
        #   Initialize
        student = self.students[0]
        program = self.program
        (section_list, timeslot_list) = randomized_attrs(program)
        modules = program.getModules()
        scrmi = program.studentclassregmoduleinfo

        #   Prepare two sections
        section1 = section_list[0]
        section1.assign_start_time(timeslot_list[0])
        section1.parent_class.category = self.categories[0]
        section1.parent_class.save()
        section2 = section_list[1]
        section2.assign_start_time(timeslot_list[0])
        section2.parent_class.category = self.categories[0]
        section2.parent_class.save()

        #   Create boolean tokens
        exp1, created = BooleanExpression.objects.get_or_create(label='exp1')
        token1 = ScheduleTestOccupied(exp=exp1, timeblock=timeslot_list[0])
        token1.save()
        exp2, created = BooleanExpression.objects.get_or_create(label='exp2')
        token2 = ScheduleTestCategory(exp=exp2, timeblock=timeslot_list[0], category=self.categories[0])
        token2.save()
        exp3, created = BooleanExpression.objects.get_or_create(label='exp3')
        token3 = ScheduleTestSectionList(exp=exp3, timeblock=timeslot_list[0], section_ids='%s' % section_list[0].id)
        token3.save()

        #   Create constraints which say "if you have a class in this timeslot, it must match my {category, section list}"
        sc1 = ScheduleConstraint(program=program, condition=exp1, requirement=exp2)
        sc1.save()
        sc2 = ScheduleConstraint(program=program, condition=exp1, requirement=exp3)
        sc2.save()

        #   Test initial empty schedule
        sm = ScheduleMap(student, program)
        self.assertFalse(token1.boolean_value(map=sm.map), 'ScheduleTestOccupied broken')
        self.assertFalse(token2.boolean_value(map=sm.map), 'ScheduleTestCategory broken')
        self.assertFalse(token3.boolean_value(map=sm.map), 'ScheduleTestSectionList broken')
        self.assertTrue(sc1.evaluate(sm), 'ScheduleConstraint broken')
        self.assertTrue(sc2.evaluate(sm), 'ScheduleConstraint broken')

        #   Register for a class that meets all conditions
        section1.preregister_student(student)
        sm.populate()
        self.assertTrue(token1.boolean_value(map=sm.map), 'ScheduleTestOccupied broken')
        self.assertTrue(token2.boolean_value(map=sm.map), 'ScheduleTestCategory broken')
        self.assertTrue(token3.boolean_value(map=sm.map), 'ScheduleTestSectionList broken')
        self.assertTrue(sc1.evaluate(sm), 'ScheduleConstraint broken')
        self.assertTrue(sc2.evaluate(sm), 'ScheduleConstraint broken')

        #   Change the category and check the category constraint
        section1.parent_class.category = self.categories[1]
        section1.parent_class.save()
        sm.populate()
        self.assertTrue(token1.boolean_value(map=sm.map), 'ScheduleTestOccupied broken')
        self.assertFalse(token2.boolean_value(map=sm.map), 'ScheduleTestCategory broken')
        self.assertTrue(token3.boolean_value(map=sm.map), 'ScheduleTestSectionList broken')
        self.assertFalse(sc1.evaluate(sm), 'ScheduleConstraint broken')
        self.assertTrue(sc2.evaluate(sm), 'ScheduleConstraint broken')

        #   Change the section and check the section list constraint
        section1.unpreregister_student(student)
        section2.preregister_student(student)
        sm.populate()
        self.assertTrue(token1.boolean_value(map=sm.map), 'ScheduleTestOccupied broken')
        self.assertTrue(token2.boolean_value(map=sm.map), 'ScheduleTestCategory broken')
        self.assertFalse(token3.boolean_value(map=sm.map), 'ScheduleTestSectionList broken')
        self.assertTrue(sc1.evaluate(sm), 'ScheduleConstraint broken')
        self.assertFalse(sc2.evaluate(sm), 'ScheduleConstraint broken')

        #   Change timeslot and check that occupied is false
        section2.assign_start_time(timeslot_list[1])
        sm.populate()
        self.assertFalse(token1.boolean_value(map=sm.map), 'ScheduleTestOccupied broken')
        self.assertFalse(token2.boolean_value(map=sm.map), 'ScheduleTestCategory broken')
        self.assertFalse(token3.boolean_value(map=sm.map), 'ScheduleTestSectionList broken')
        self.assertTrue(sc1.evaluate(sm), 'ScheduleConstraint broken')
        self.assertTrue(sc2.evaluate(sm), 'ScheduleConstraint broken')

class DynamicCapacityTest(ProgramFrameworkTest):
    def runTest(self):
        #   Parameters
        initial_capacity = 37
        mult_test = decimal.Decimal('0.6')
        offset_test = 4

        #   Get class capacity
        self.program.getModules()
        sec = random.choice(list(self.program.sections()))
        # Load the SCRMI off the section, to make sure that the section doesn't
        # have a separate unupdated copy of it around when we update it.
        # (Since self.program is a different copy of the same instance from
        # sec.parent_program, if we update one SCRMI, the other won't update.)
        options = sec.parent_program.studentclassregmoduleinfo
        sec.parent_class.class_size_max = initial_capacity
        sec.parent_class.save()
        sec.max_class_capacity = initial_capacity
        sec.save()

        #   Check that initially the capacity is correct
        self.assertEqual(sec.capacity, initial_capacity)
        #   Check that multiplier works
        options.class_cap_multiplier = mult_test
        options.save()
        self.assertEqual(sec.capacity, int(initial_capacity * mult_test))
        #   Check that multiplier and offset work
        options.class_cap_offset = offset_test
        options.save()
        self.assertEqual(sec._get_capacity(), int(initial_capacity * mult_test + offset_test))
        #   Check that offset only works
        options.class_cap_multiplier = decimal.Decimal('1.0')
        options.save()
        self.assertEqual(sec.capacity, int(initial_capacity + offset_test))
        #   Check that we can go back to normal
        options.class_cap_offset = 0
        options.save()
        self.assertEqual(sec.capacity, initial_capacity)

    def test_ignore_changes_with_room_cap_multiplier(self):
        """When ignore_changes=True, _get_room_capacity bypasses the room-cap multiplier."""
        mult_test = decimal.Decimal('0.6')
        offset_test = 4

        self.program.getModules()
        self.schedule_randomly()

        sec = next(
            (s for s in self.program.sections() if s.classrooms()),
            None,
        )
        self.assertIsNotNone(sec, "No sections have rooms after schedule_randomly()")
        options = sec.parent_program.studentclassregmoduleinfo
        rooms = sec.classrooms()
        room_capacity = rooms[0].num_students

        # Enable room-cap multiplier and set values
        options.apply_multiplier_to_room_cap = True
        options.class_cap_multiplier = mult_test
        options.class_cap_offset = offset_test
        options.save()

        # _get_room_capacity with ignore_changes=True returns raw room capacity
        self.assertEqual(
            sec._get_room_capacity(ignore_changes=True),
            room_capacity,
        )

        # Without ignore_changes the room-cap multiplier is applied
        capped = int(room_capacity * mult_test + offset_test)
        self.assertEqual(sec._get_room_capacity(), capped)

        # isFullIgnoreChanges calls isFull(ignore_changes=True) internally;
        # with zero enrolled students and the unadjusted capacity, it should not be full
        self.assertEqual(sec.num_students(), 0)
        self.assertFalse(sec.isFullIgnoreChanges())

class ModuleControlTest(ProgramFrameworkTest):
    def runTest(self):
        #   Make all default modules non-required
        for pmo in self.program.getModules():
            pmo.__class__ = ProgramModuleObj
            pmo.required = False
            pmo.save()

        #   Pick a student and log in; fill out profile
        student = random.choice(self.students)
        self.assertTrue( self.client.login( username=student.username, password='password' ), "Couldn't log in as student %s" % student.username )

        #   Check that the main student reg page displays as usual in the initial state.
        response = self.client.get('/learn/%s/studentreg' % self.program.getUrlBase())
        self.assertTrue('Steps for Registration' in str(response.content, encoding='UTF-8'))

        #   Set a student module to be required and make sure we are shown it.
        fa_module = ProgramModule.objects.filter(handler='FinancialAidAppModule')[0]
        moduleobj = ProgramModuleObj.getFromProgModule(self.program, fa_module)
        moduleobj.__class__ = ProgramModuleObj
        moduleobj.required = True
        moduleobj.save()

        response = self.client.get(
                    '/learn/%s/studentreg' % self.program.getUrlBase(),
                    **{'wsgi.url_scheme': 'https'})
        self.assertTrue('Financial Aid' in str(response.content, encoding='UTF-8'))

        #   Remove the module and make sure we are not shown it anymore.
        self.program.program_modules.remove(fa_module)
        self.program.save()

        response = self.client.get('/learn/%s/studentreg' % self.program.getUrlBase())
        self.assertTrue('Steps for Registration' in str(response.content, encoding='UTF-8'))

class MeetingTimesTest(ProgramFrameworkTest):
    def assertSetEquals(self, a, b):
        self.assertTrue(set(a) == set(b), 'set(%s) != set(%s)' % (a, b))

    def runTest(self):
        #   Get a class section
        section = self.program.sections()[0]

        #   Make sure it is not scheduled
        section.meeting_times.clear()
        section.classroomassignments().delete()
        self.assertSetEquals(section.get_meeting_times(), [])

        #   Assign a meeting times
        ts_list = self.program.getTimeSlots()
        ts1 = ts_list[0]
        ts2 = ts_list[1]

        #   Check whether changes appear as we make them
        section.meeting_times.add(ts1)
        self.assertSetEquals(section.get_meeting_times(), [ts1])
        section.meeting_times.add(ts2)
        self.assertSetEquals(section.get_meeting_times(), [ts1, ts2])
        section.meeting_times.remove(ts1)
        self.assertSetEquals(section.get_meeting_times(), [ts2])
        section.meeting_times.remove(ts2)
        self.assertSetEquals(section.get_meeting_times(), [])

class LSRAssignmentTest(ProgramFrameworkTest):
    def setUp(self):
        random.seed()

        # Create a program, students, classes, teachers, etc.
        super().setUp(num_students=20, room_capacity=3)
        # Force the modules and extensions to be created
        self.program.getModules()
        # Schedule classes
        while True:
            self.schedule_randomly()
            self.timeslots = Event.objects.filter(meeting_times__parent_class__parent_program = self.program).distinct()
            # We need three timeslots with classes in them
            # for the multiple lunch constraints test
            if len(self.timeslots) >= 3:
                break

        # Create the registration types
        self.enrolled_rt, created = RegistrationType.objects.get_or_create(name='Enrolled')
        self.priority_rt, created = RegistrationType.objects.get_or_create(name='Priority/1')
        self.interested_rt, created = RegistrationType.objects.get_or_create(name='Interested')
        self.waitlist_rt, created = RegistrationType.objects.get_or_create(name='Waitlist/1')
        self.priority_rts=[self.priority_rt]
        scrmi = self.program.studentclassregmoduleinfo
        scrmi.priority_limit = 1
        scrmi.save()

        # Add some priorities and interesteds for the lottery
        es = Event.objects.filter(program=self.program)
        for student in self.students:
            # Give the student a starting grade
            startGrade = int(random.random() * 6) + 7
            student_studentinfo = StudentInfo(user=student, graduation_year=ESPUser.YOGFromGrade(startGrade, ESPUser.program_schoolyear(self.program)))
            student_studentinfo.save()
            student_regprofile = RegistrationProfile(user=student, student_info=student_studentinfo, most_recent_profile=True)
            student_regprofile.save()

            for e in es:
                # 0.5 prob of adding a class in the timeblock as priority
                if random.random() < 0.5:
                    sections = [s for s in self.program.sections() if e in s.meeting_times.all()]
                    if len(sections) == 0: continue
                    pri = random.choice(sections)
                    StudentRegistration.objects.get_or_create(user=student, section=pri, relationship=self.priority_rt)
            for sec in self.program.sections():
                # 0.25 prob of adding a section as interested
                if random.random() < 0.25:
                    StudentRegistration.objects.get_or_create(user=student, section=sec, relationship=self.interested_rt)
            # Make sure the student actually entered the lottery
            if StudentRegistration.objects.filter(user=student, section__parent_class__parent_program=self.program).count() == 0:
                pri = random.choice(self.program.sections())
                StudentRegistration.objects.get_or_create(user=student, section=pri, relationship=self.priority_rt)

    def testLottery(self):
        # Run the lottery!
        lotteryController = LotteryAssignmentController(self.program)
        lotteryController.compute_assignments()
        lotteryController.save_assignments()

        # Now go through and check that the assignments make sense
        for student in self.students:
            # Figure out which classes they got
            interested_regs = StudentRegistration.objects.filter(user=student, relationship=self.interested_rt)
            priority_regs = StudentRegistration.objects.filter(user=student, relationship__in=self.priority_rts)
            enrolled_regs = StudentRegistration.objects.filter(user=student, relationship=self.enrolled_rt)

            interested_classes = {sr.section for sr in interested_regs}
            priority_classes = {sr.section for sr in priority_regs}
            enrolled_classes = {sr.section for sr in enrolled_regs}
            not_enrolled_classes = (priority_classes | interested_classes) - enrolled_classes
            incorrectly_enrolled_classes = enrolled_classes - (priority_classes | interested_classes)

            # Check that they can't possibly add a class they didn't get into
            for cls in not_enrolled_classes:
                self.assertTrue(cls.cannotAdd(student) or cls.isFull())

            # Check that they only got into classes that they asked for
            self.assertFalse(incorrectly_enrolled_classes)

    def testStats(self):
        """ Verify that the values returned by compute_stats() are correct
            after running the lottery.  """

        #   Run the lottery!
        lotteryController = LotteryAssignmentController(self.program)
        lotteryController.compute_assignments()
        lotteryController.save_assignments()

        #   Get stats
        stats = lotteryController.compute_stats(display=False)

        #   Check stats for correctness
        #   - Some basic stats
        self.assertEqual(stats['num_enrolled_students'], len([x for x in self.students if len(x.getEnrolledClasses(self.program)) > 0]))
        self.assertEqual(stats['num_registrations'], len(StudentRegistration.valid_objects().filter(user__in=self.students, relationship__name='Enrolled')))
        scheduled_sections = list(self.program.sections().filter(status__gt=0, parent_class__status__gt=0, registration_status=0, meeting_times__isnull=False).distinct())
        self.assertEqual(stats['num_sections'], len(scheduled_sections))
        self.assertEqual(stats['num_empty_classes'], len([s for s in scheduled_sections if s.num_students() == 0]))
        self.assertEqual(stats['num_enrolled_classes'], len([s for s in scheduled_sections if s.num_students() > 0]))
        self.assertEqual(stats['num_full_classes'], len([s for s in scheduled_sections if s.isFull()]))
        self.assertEqual(stats['num_empty_classes'] + stats['num_enrolled_classes'], stats['num_sections'])
        #   - 'Screwed students' list
        for student in self.students:
            stats_entry = list([x for x in stats['students_by_screwedness'] if x[1] == student.id])
            self.assertEqual(len(stats_entry), 1)
            stats_entry = list(stats_entry)[0]

            #   Compute 'screwedness' score for this student
            sections_interested = student.getSections(self.program, verbs=['Interested'])
            sections_priority = student.getSections(self.program, verbs=['Priority/1'])
            sections_enrolled = student.getSections(self.program, verbs=['Enrolled'])

            sections_interested_and_enrolled = list((set(sections_interested) - set(sections_priority)) & set(sections_enrolled))
            sections_priority_and_enrolled = list(set(sections_priority) & set(sections_enrolled))

            hours_interested = numpy.sum([len(sec.get_meeting_times()) for sec in sections_interested_and_enrolled])
            hours_priority = numpy.sum([len(sec.get_meeting_times()) for sec in sections_priority_and_enrolled])
            student_utility = (hours_interested + 1.5 * hours_priority) ** 0.5

            # Weight is total hours of registered sections, matching student_utility_weights
            # (interest and priority are summed independently, mirroring the controller's matrix multiply)
            weight_hours_interested = numpy.sum([len(sec.get_meeting_times()) for sec in sections_interested])
            weight_hours_priority = numpy.sum([len(sec.get_meeting_times()) for sec in sections_priority])
            student_weight = (weight_hours_interested + weight_hours_priority) ** 0.5
            student_screwed_val = (1.0 + student_utility) / (1.0 + student_weight)

            #   Compare against the value in the stats dict (allow for floating-point error)
            self.assertAlmostEqual(student_screwed_val, stats_entry[0])

    def testSingleLunchConstraint(self):
        # First generate 1 lunch timeslot
        lunch_timeslot = random.choice(self.timeslots)
        lcg = LunchConstraintGenerator(self.program, [lunch_timeslot])
        lcg.generate_all_constraints()

        lunch_sec = ClassSection.objects.filter(parent_class__category = lcg.get_lunch_category())
        self.assertTrue(len(lunch_sec) == 1, "Lunch constraint for one timeblock generated multiple Lunch sections")
        lunch_sec = lunch_sec[0]

        # Run the lottery!
        lotteryController = LotteryAssignmentController(self.program)
        lotteryController.compute_assignments()
        lotteryController.save_assignments()

        # Now go through and make sure that lunch assignments make sense
        for student in self.students:
            timeslots = Event.objects.filter(meeting_times__registrations=student).exclude(meeting_times=lunch_sec)

            self.assertTrue(not lunch_sec.meeting_times.all()[0] in timeslots, "One of the student's registrations overlaps with the lunch block")

    def testMultipleLunchConstraint(self):
        # First generate 3 lunch timeslots
        lunch_timeslots = random.sample(list(self.timeslots), 3)
        lcg = LunchConstraintGenerator(self.program, lunch_timeslots)
        lcg.generate_all_constraints()

        lunch_secs = ClassSection.objects.filter(parent_class__category = lcg.get_lunch_category())
        self.assertTrue(len(lunch_secs) == 3, "Incorrect number of lunch sections created: %s" % (len(lunch_secs)))

        # Run the lottery!
        lotteryController = LotteryAssignmentController(self.program)
        lotteryController.compute_assignments()
        lotteryController.save_assignments()

        # Now go through and make sure that lunch assignments make sense
        for student in self.students:
            timeslots = Event.objects.filter(meeting_times__registrations=student).exclude(meeting_times__in=lunch_secs)

            lunch_free = False
            for lunch_section in lunch_secs:
                if not lunch_section.meeting_times.all()[0] in timeslots:
                    lunch_free = True
                    break
            self.assertTrue(lunch_free, "No lunch sections free for a student!")

    def testNoLunchConstraint(self):
        # Make sure LunchConstraintGenerator won't crash with no lunch timeslots
        # (needed in case a multi-day program has lunch on some days but not others)
        lcg = LunchConstraintGenerator(self.program, [])
        lcg.generate_all_constraints()

        lunch_secs = ClassSection.objects.filter(parent_class__category = lcg.get_lunch_category())
        self.assertTrue(len(lunch_secs) == 0, "Lunch constraint for no timeblocks generated Lunch section")

    def testRemoveLunchWithEnrolledStudent(self):
        # Removing a lunch block whose section has an enrolled student should
        # leave the section in place and report it, not fail silently
        kept_ts, removed_ts = self.timeslots[0], self.timeslots[1]
        LunchConstraintGenerator(self.program, [kept_ts, removed_ts]).generate_all_constraints()
        removed_sec = ClassSection.objects.get(parent_class__parent_program=self.program, parent_class__category__is_lunch=True, meeting_times=removed_ts)
        removed_sec.preregister_student(self.students[0], overridefull=True)

        lcg = LunchConstraintGenerator(self.program, [kept_ts])
        lcg.generate_all_constraints()

        self.assertEqual(lcg.undeleted_sections, [removed_sec])
        self.assertTrue(ClassSection.objects.filter(id=removed_sec.id).exists())

    #   Helpers for the lunch assignment tests below

    def make_lunches(self, timeslots, clear_classes=False):
        """ Turn the given timeslots into lunch periods and return their lunch sections.

            If clear_classes is set, any other section meeting during one of those
            timeslots is unscheduled first, so that every student is free for lunch.
        """

        if clear_classes:
            for sec in self.program.sections():
                if set(sec.get_meeting_times()) & set(timeslots):
                    #   Drop the registrations too: the lottery refuses to run when a
                    #   student has a preference for a section that isn't scheduled.
                    StudentRegistration.objects.filter(section=sec).delete()
                    sec.clear_meeting_times()

        lcg = LunchConstraintGenerator(self.program, timeslots)
        lcg.generate_all_constraints()
        lunch_secs = list(ClassSection.objects.filter(parent_class__category=lcg.get_lunch_category()))
        self.assertEqual(len(lunch_secs), len(timeslots),
                         "Expected one lunch section per lunch timeslot")
        return lunch_secs

    def enrolled_sections(self, student):
        """ The sections a student was enrolled in by the lottery. """

        return {sr.section for sr in StudentRegistration.valid_objects().filter(
            user=student, relationship=self.enrolled_rt,
            section__parent_class__parent_program=self.program)}

    def testLunchAssignmentSingleLunchPeriod(self):
        """ Every student who got a class should be put in the day's only lunch. """

        lunch_secs = self.make_lunches([random.choice(self.timeslots)])
        lunch_sec = lunch_secs[0]

        lotteryController = LotteryAssignmentController(self.program)
        lotteryController.compute_assignments()
        lotteryController.save_assignments()

        attending = 0
        for student in self.students:
            sections = self.enrolled_sections(student)
            classes = sections - set(lunch_secs)
            lunches = sections & set(lunch_secs)
            if classes:
                attending += 1
                self.assertEqual(lunches, {lunch_sec},
                                 "Student with classes was not assigned to lunch")
            else:
                self.assertEqual(lunches, set(),
                                 "Student with no classes was assigned to lunch")

        self.assertGreater(attending, 0, "No student got any class, so the test proves nothing")

    def testLunchAssignmentWithClassDuringLunch(self):
        """ A student taking a class during one lunch period gets the other one.

            The lottery deliberately allows a class to run during a lunch period as
            long as another lunch period stays free, so filling that other period with
            lunch has to be accepted by check_assignments().
        """

        lunch_timeslots = random.sample(list(self.timeslots), 2)
        lunch_secs = self.make_lunches(lunch_timeslots)
        (busy_lunch, free_lunch) = lunch_secs
        busy_timeslot = busy_lunch.meeting_times.all()[0]

        #   Give one student a single class, running during one of the lunch periods,
        #   and make sure nobody else is competing for it, so they are certain to get it.
        during_lunch = [sec for sec in self.program.sections()
                        if busy_timeslot in sec.get_meeting_times() and sec not in lunch_secs]
        self.assertTrue(during_lunch, "No class is scheduled during the lunch period")
        section = during_lunch[0]
        student = self.students[0]
        StudentRegistration.objects.filter(section=section).delete()
        StudentRegistration.objects.filter(
            user=student, section__parent_class__parent_program=self.program).delete()
        StudentRegistration.objects.create(
            user=student, section=section, relationship=self.priority_rt)

        lotteryController = LotteryAssignmentController(self.program)
        lotteryController.compute_assignments()
        lotteryController.save_assignments()

        sections = self.enrolled_sections(student)
        self.assertIn(section, sections, "Student did not get their only priority class")
        self.assertEqual(sections & set(lunch_secs), {free_lunch},
                         "Student was not given the lunch period they had free")

    def testLunchAssignmentBalance(self):
        """ Students who are free for either lunch period are split evenly. """

        lunch_timeslots = random.sample(list(self.timeslots), 2)
        #   Unschedule the classes during lunch, so every student can take either lunch
        lunch_secs = self.make_lunches(lunch_timeslots, clear_classes=True)

        lotteryController = LotteryAssignmentController(self.program)
        lotteryController.compute_assignments()
        lotteryController.save_assignments()

        counts = []
        assigned = 0
        for lunch_sec in lunch_secs:
            count = StudentRegistration.valid_objects().filter(
                section=lunch_sec, relationship=self.enrolled_rt).count()
            counts.append(count)
            assigned += count

        attending = [student for student in self.students
                     if self.enrolled_sections(student) - set(lunch_secs)]
        self.assertGreater(len(attending), 1, "Not enough students got classes to test balance")
        self.assertEqual(assigned, len(attending),
                         "Every attending student should have exactly one lunch")
        self.assertLessEqual(max(counts) - min(counts), 1,
                             "Lunch periods were not evenly balanced: %s" % counts)

    def testLunchAssignmentRespectsCapacity(self):
        """ Lunch sections are never filled past capacity, even if that leaves students out. """

        lunch_secs = self.make_lunches(random.sample(list(self.timeslots), 2))
        for lunch_sec in lunch_secs:
            lunch_sec.max_class_capacity = 1
            lunch_sec.save()

        #   check_assignments() asserts that no section is overfilled, so this would
        #   raise rather than fail quietly if capacity were ignored.
        lotteryController = LotteryAssignmentController(self.program)
        lotteryController.compute_assignments()
        lotteryController.save_assignments()

        for lunch_sec in lunch_secs:
            self.assertLessEqual(
                StudentRegistration.valid_objects().filter(
                    section=lunch_sec, relationship=self.enrolled_rt).count(),
                1, "Lunch section was filled past its capacity")

    def testLunchAssignmentCanBeDisabled(self):
        """ The assign_lunches option turns the new behavior off. """

        lunch_secs = self.make_lunches(random.sample(list(self.timeslots), 2))

        lotteryController = LotteryAssignmentController(self.program, assign_lunches=False)
        lotteryController.compute_assignments()
        lotteryController.save_assignments()

        self.assertFalse(
            StudentRegistration.valid_objects().filter(
                section__in=lunch_secs, relationship=self.enrolled_rt).exists(),
            "Lunches were assigned even though assign_lunches was off")

    def testLotteryMultiplePriorities(self):
        """Creates some more priorities, then runs testLottery again."""
        self.priority_2_rt, created = RegistrationType.objects.get_or_create(name='Priority/2')
        self.priority_3_rt, created = RegistrationType.objects.get_or_create(name='Priority/3')
        self.priority_rts=[self.priority_rt, self.priority_2_rt, self.priority_3_rt]
        scrmi = self.program.studentclassregmoduleinfo
        scrmi.priority_limit = 3
        scrmi.save()

        self.testLottery()

class BulkCreateAccountTest(ProgramFrameworkTest):
    def setUp(self):
        super().setUp()
        self.client = Client()
        self.assertTrue(self.client.login(username=self.admins[0].username, password='password'),
                        'Could not login as %s' % self.admins[0].username)
        group = Group(name='BulkAccountGroup')
        group.save()

    def testHappyPath(self):
        # Make sure the bulk_create_form page works
        bulk_create_form_response = self.client.get('/manage/%s/bulk_create_form' % self.program.getUrlBase())
        self.assertEqual(bulk_create_form_response.status_code, 200)
        self.assertTrue('program/modules/bulkcreateaccountmodule/bulk_create_form.html' in
                        [x.name for x in bulk_create_form_response.templates],
                        'bulk_create_form did not render template program/modules/bulkcreateaccountmodule/bulk_create_form.html')

        # Now bulk create accounts for Student and BulkAccountGroup.
        form_data = {
            'groups': ('Student', 'BulkAccountGroup'),
            'prefix1': 'bulk1',
            'count1': '3',
            'prefix2': 'bulk2',
            'count2': '4'
        }

        bulk_account_create_response = self.client.post('/manage/%s/bulk_account_create' % self.program.getUrlBase(), data=form_data)
        self.assertEqual(bulk_account_create_response.status_code, 200)

        # make sure new accounts all exist and have the right groups
        try:
            new_accounts = []
            new_accounts.append(ESPUser.objects.get(username='bulk11'))
            new_accounts.append(ESPUser.objects.get(username='bulk12'))
            new_accounts.append(ESPUser.objects.get(username='bulk13'))
            new_accounts.append(ESPUser.objects.get(username='bulk21'))
            new_accounts.append(ESPUser.objects.get(username='bulk22'))
            new_accounts.append(ESPUser.objects.get(username='bulk23'))
            new_accounts.append(ESPUser.objects.get(username='bulk24'))

            student_group = Group.objects.get(name='Student')
            bulk_group = Group.objects.get(name='BulkAccountGroup')
            for account in new_accounts:
                self.assertTrue(student_group in account.groups.all())
                self.assertTrue(bulk_group in account.groups.all())
        except ESPUser.DoesNotExist:
            raise AssertionError('bulk_account_create did not create all accounts it was supposed to')

    def testProfileCreation(self):
        """Test that bulk-created accounts have complete profile."""
        from esp.users.models import ContactInfo
        from esp.program.models import RegistrationProfile

        # Create bulk accounts for Students
        form_data = {
            'groups': ('Student',),
            'prefix1': 'bulkprof',
            'count1': '3'
        }

        url = '/manage/%s/bulk_account_create' % self.program.getUrlBase()
        response = self.client.post(url, data=form_data)
        self.assertEqual(response.status_code, 200)

        # Verify each created user has complete profile data
        for i in range(1, 4):
            username = 'bulkprof{}'.format(i)
            user = ESPUser.objects.get(username=username)

            # Check ContactInfo exists
            contact_info = ContactInfo.objects.filter(user=user)
            self.assertTrue(contact_info.exists(),
                            'ContactInfo not created for user {}'
                            .format(username))
            contact = contact_info.first()
            self.assertEqual(contact.first_name, username,
                             'ContactInfo first_name should be '
                             'set to username')

            # Check RegistrationProfile exists and is linked to program
            reg_profile = RegistrationProfile.objects.filter(
                user=user, program=self.program)
            self.assertTrue(reg_profile.exists(),
                            'RegistrationProfile not created for '
                            'user {} and program'.format(username))
            profile = reg_profile.first()

            # Check ContactInfo is linked to profile
            self.assertIsNotNone(
                profile.contact_user,
                'RegistrationProfile.contact_user not set for '
                'user {}'.format(username))
            self.assertEqual(
                profile.contact_user.id, contact.id,
                'RegistrationProfile.contact_user not correctly '
                'linked')

            # Check StudentInfo exists for Student group
            self.assertIsNotNone(
                profile.student_info,
                'StudentInfo not created for bulk student {}'
                .format(username))
            student_info = profile.student_info
            self.assertIsNotNone(
                student_info.graduation_year,
                'StudentInfo.graduation_year not set for user {}'
                .format(username))
            from django.db.models import Max
            yog_qs = (
                RegistrationProfile.objects
                .filter(user=user, program=self.program)
                .exclude(student_info__isnull=True)
                .exclude(student_info__graduation_year__isnull=True)
                .values('user_id')
                .annotate(yog=Max('student_info__graduation_year'))
            )
            self.assertEqual(
                yog_qs.count(), 1,
                'Bulk user {} should appear in onsite grade '
                'queries'.format(username))

    def checkForBulkCreateError(self, test_case, form_data):
        bulk_account_create_response = self.client.post('/manage/%s/bulk_account_create' % self.program.getUrlBase(),
                                                        data=form_data)
        self.assertTrue('program/modules/bulkcreateaccountmodule/bulk_create_error.html' in
                        [x.name for x in bulk_account_create_response.templates],
                        'Test case "%s" did not return error page program/modules/bulkcreateaccountmodule/bulk_create_error.html' % test_case)

    def testNoPrefixes(self):
        self.checkForBulkCreateError('testNoPrefixes', {
            'groups': ('Student', 'BulkAccountGroup')
        })

    def testTooManyAccounts(self):
        self.checkForBulkCreateError('testTooManyAccounts', {
            'prefix1': 'bulk1',
            'count1': '10000',
            'groups': ('Student', 'BulkAccountGroup')
        })

    def testMissingStudentOrTeacherGroup(self):
        self.checkForBulkCreateError('testMissingStudentOrTeacherGroup', {
            'prefix1': 'bulk1',
            'count1': '3',
            'groups': ('BulkAccountGroup')
        })

    def testBlankPrefix(self):
        self.checkForBulkCreateError('testBlankPrefix', {
            'prefix1': '    ',
            'count1': '3',
            'groups': ('Student', 'BulkAccountGroup')
        })

    def testLongPrefix(self):
        self.checkForBulkCreateError('testLongPrefix', {
            'prefix1': 'a'*100,
            'count1': '3',
            'groups': ('Student', 'BulkAccountGroup')
        })

    def testDuplicatePrefix(self):
        self.checkForBulkCreateError('testDuplicatePrefix', {
            'prefix1': 'bulk1',
            'count1': '3',
            'prefix2': 'bulk1',
            'count2': '5',
            'groups': ('Student', 'BulkAccountGroup')
        })

    def testNonNumericalCount(self):
        self.checkForBulkCreateError('testNonNumericalCount', {
            'prefix1': 'bulk1',
            'count1': 'xy',
            'groups': ('Student', 'BulkAccountGroup')
        })

    def testNegativeCount(self):
        self.checkForBulkCreateError('testNegativeCount', {
            'prefix1': 'bulk1',
            'count1': '-2',
            'groups': ('Student', 'BulkAccountGroup')
        })

    def testFractionalCount(self):
        self.checkForBulkCreateError('testFractionalCount', {
            'prefix1': 'bulk1',
            'count1': '2.6',
            'groups': ('Student', 'BulkAccountGroup')
        })


class SeedDummyDataTest(TestCase):
    """Tests for the seed_dummy_data management command."""

    @classmethod
    def setUpTestData(cls):
        call_command('seed_dummy_data', verbosity=0)

    def test_seed_dummy_data_creates_programs_and_users(self):
        """Running seed_dummy_data creates expected programs and users."""
        # Programs
        for url in ['SplashDev/2026', 'SparkDev/2026']:
            self.assertTrue(
                Program.objects.filter(url=url).exists(),
                f'Program {url} should exist after seeding',
            )
        # Users
        for username in ['admin', 'teacher1', 'student1', 'volunteer1']:
            self.assertTrue(
                ESPUser.objects.filter(username=username).exists(),
                f'User {username} should exist after seeding',
            )
        # ProgramModuleObj
        for program in Program.objects.filter(url__in=['SplashDev/2026', 'SparkDev/2026']):
            self.assertGreater(
                ProgramModuleObj.objects.filter(program=program).count(), 0,
                f'Program {program.url} should have ProgramModuleObj instances after seeding',
            )

    def test_seed_dummy_data_idempotent(self):
        """Running seed_dummy_data twice does not duplicate data."""
        count_before = Program.objects.filter(url__in=['SplashDev/2026', 'SparkDev/2026']).count()

        call_command('seed_dummy_data', verbosity=0)
        count_after = Program.objects.filter(url__in=['SplashDev/2026', 'SparkDev/2026']).count()

        self.assertEqual(count_before, count_after, 'Second run should not create duplicate programs')

    def test_seed_dummy_data_schedules_have_no_clashes(self):
        """Nobody takes or teaches two classes at once, and re-seeding adds no more classes."""
        def schedules():
            enrolled = StudentRegistration.valid_objects().filter(relationship__name='Enrolled')
            return {
                'taken': sorted(enrolled.values_list(
                    'user__username', 'section__meeting_times', 'section')),
                'taught': sorted(ClassSection.objects.values_list(
                    'parent_class__teachers__username', 'meeting_times', 'id')),
            }

        before = schedules()
        for kind, rows in before.items():
            with self.subTest(kind=kind):
                self.assertTrue(rows)
                clashes = [key for key, n in Counter(row[:2] for row in rows).items() if n > 1]
                self.assertEqual(clashes, [])

        # The docs promise 2-3 classes per student in each program
        for program in Program.objects.filter(url__in=['SplashDev/2026', 'SparkDev/2026']):
            for i in range(1, 16):
                student = ESPUser.objects.get(username=f'student{i}')
                self.assertIn(len(student.getEnrolledSectionsFromProgram(program)), (2, 3))

        call_command('seed_dummy_data', verbosity=0)
        self.assertEqual(schedules(), before)

    def test_seed_dummy_data_opens_deadlines(self):
        """Seeded programs get open deadlines, so registration pages can be used."""
        program = Program.objects.get(url='SplashDev/2026')
        student = ESPUser.objects.get(username='student1')
        teacher = ESPUser.objects.get(username='teacher1')
        self.assertTrue(Permission.user_has_perm(student, 'Student/Classes', program))
        self.assertTrue(Permission.user_has_perm(teacher, 'Teacher/Classes/Create', program))
        self.assertTrue(Permission.null_user_has_perm('Volunteer/Signup', program))

        count_before = Permission.objects.filter(program=program).count()
        call_command('seed_dummy_data', verbosity=0)
        self.assertEqual(Permission.objects.filter(program=program).count(), count_before,
                         'Second run should not duplicate deadlines')

    def test_seed_dummy_data_teacher_pages_open(self):
        """Seeded teachers can open the open class form and the teacher survey."""
        self.assertTrue(self.client.login(username='teacher1', password='password'))
        response = self.client.get('/teach/SplashDev/2026/makeopenclass')
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('Teacher Registration Closed', response.content.decode())
        self.assertContains(self.client.get('/teach/SplashDev/2026/survey'), 'General Program Survey')
        self.assertContains(self.client.get('/teach/SplashDev/2026/survey?general'), 'Overall rating')

    def test_seed_dummy_data_keeps_classes_out_of_open_class_category(self):
        """Re-seeding doesn't put regular classes in the open class category."""
        # A visit to an open class page creates the category
        Program.objects.get(url='SplashDev/2026').open_class_category
        call_command('seed_dummy_data', '--flush', verbosity=0)
        program = Program.objects.get(url='SplashDev/2026')
        open_category = program.open_class_category
        self.assertEqual(ClassCategories.objects.filter(category=open_category.category).count(), 1)
        self.assertNotIn(open_category, program.class_categories.all())
        self.assertFalse(ClassSubject.objects.filter(parent_program=program, category=open_category).exists())

    def test_seed_dummy_data_flush_recreates_data(self):
        """Running with --flush clears and re-seeds; programs exist afterward."""
        self.assertTrue(Program.objects.filter(url='SplashDev/2026').exists())

        call_command('seed_dummy_data', '--flush', verbosity=0)
        self.assertTrue(
            Program.objects.filter(url='SplashDev/2026').exists(),
            'Programs should exist after flush (command re-seeds)',
        )

    def test_seed_dummy_data_survey_questions_render(self):
        """Seeded survey questions use real QuestionTypes and render without errors."""
        questions = Question.objects.filter(survey__program__url__in=['SplashDev/2026', 'SparkDev/2026'])
        self.assertGreater(questions.count(), 0)
        for question in questions:
            with self.subTest(question=str(question)):
                question.question_type.full_clean()
                self.assertIn(question.name, question.render())

    def test_seed_dummy_data_repairs_legacy_question_types(self):
        """Re-seeding moves questions off the legacy template-less types and removes them."""
        legacy = QuestionType.objects.create(name='rating')
        Question.objects.filter(name='Overall rating').update(question_type=legacy)

        call_command('seed_dummy_data', verbosity=0)
        self.assertFalse(QuestionType.objects.filter(name='rating').exists())
        self.assertFalse(Question.objects.filter(name='Overall rating').exclude(
            question_type__name='Numeric Rating').exists())

    def test_seed_dummy_data_sets_up_accounting(self):
        """Seeded programs get the accounts and admission line item program creation makes."""
        from esp.accounting.controllers import ProgramAccountingController
        from django.utils.text import slugify
        from esp.accounting.models import Account, LineItemType
        program = Program.objects.get(url='SplashDev/2026')
        self.assertTrue(Account.objects.filter(program=program).exists())
        self.assertIsNotNone(ProgramAccountingController(program).default_admission_lineitemtype())

        Account.objects.filter(program=program).update(description='Edited')
        call_command('seed_dummy_data', verbosity=0)
        self.assertEqual(Account.objects.filter(program=program).count(), 1,
                         'Second run should keep the edited account')
        self.assertEqual(LineItemType.objects.filter(program=program, text='Program admission').count(), 1,
                         'Second run should not add another admission line item')

        # Account names are unique site-wide, so a name taken elsewhere must not stop the seeder
        Account.objects.filter(program=program).delete()
        Account.objects.create(name=slugify(program.name), description='Another program')
        Account.objects.create(name='%s-%d-1' % (slugify(program.name), program.id), description='Another program')
        call_command('seed_dummy_data', verbosity=0)
        self.assertEqual(Account.objects.filter(program=program).count(), 1)

    def test_seed_dummy_data_resource_choices(self):
        """Seeded resource types offer real choices, and re-seeding repairs the old '[]' ones."""
        ResourceType.objects.filter(name='Projector').update(attributes_dumped='[]')
        call_command('seed_dummy_data', verbosity=0)
        for name in ['Classroom', 'Projector', 'Whiteboard', 'Computer Lab']:
            with self.subTest(name=name):
                choices = ResourceType.objects.get(name=name).choices
                self.assertTrue(choices)
                self.assertNotIn('[]', choices)

    def test_seed_dummy_data_volunteer_shifts_shown(self):
        """The volunteer sign-up page lists the seeded shifts, and re-seeding drops ones in class timeslots."""
        from esp.program.models import VolunteerRequest
        program = Program.objects.get(url='SplashDev/2026')
        VolunteerRequest.objects.create(program=program, timeslot=program.getTimeSlots()[0], num_volunteers=2)
        call_command('seed_dummy_data', verbosity=0)
        requests = VolunteerRequest.objects.filter(program=program)
        self.assertFalse(requests.exclude(timeslot__event_type__description='Volunteer').exists())
        response = self.client.get('/volunteer/SplashDev/2026/signup')
        self.assertEqual(response.status_code, 200)
        for req in requests:
            self.assertContains(response, f'name="{req.id}"')

class ClassFlagTeacherVisibilityTest(ProgramFrameworkTest):
    """Tests for making class flags visible to teachers."""

    def setUp(self):
        from esp.program.models import ClassFlag, ClassFlagType
        # Clear any stale thread-local request from previous test classes.
        # ClassFlag.save() overrides created_by with request.user, which may
        # reference a user whose savepoint was already rolled back.
        from esp.middleware.threadlocalrequest import clear_current_request
        clear_current_request()

        super(ClassFlagTeacherVisibilityTest, self).setUp(num_students=0, num_teachers=2, num_admins=1)

        # Use the first teacher and first class from the framework
        self.teacher = self.teachers[0]
        self.admin_user = self.admins[0]
        self.subject = self.program.classes()[0]

        # Flag types with different visibility
        self.teacher_visible_type = ClassFlagType.objects.create(
            name='Needs Update', show_to_teacher=True, notify_teacher_by_email=False,
        )
        self.teacher_notify_type = ClassFlagType.objects.create(
            name='Action Required', show_to_teacher=True, notify_teacher_by_email=True,
        )
        self.admin_only_type = ClassFlagType.objects.create(
            name='Internal Note', show_to_teacher=False, notify_teacher_by_email=False,
        )
        self.program.flag_types.add(self.teacher_visible_type, self.teacher_notify_type, self.admin_only_type)

    def test_get_flag_types_teacher_filter(self):
        """get_flag_types(teacher=True) returns only teacher-visible types."""
        from esp.program.models import ClassFlagType
        teacher_types = ClassFlagType.get_flag_types(program=self.program, teacher=True)
        self.assertIn(self.teacher_visible_type, teacher_types)
        self.assertIn(self.teacher_notify_type, teacher_types)
        self.assertNotIn(self.admin_only_type, teacher_types)

    def test_get_flag_types_no_teacher_filter(self):
        """get_flag_types() without teacher=True returns all types."""
        from esp.program.models import ClassFlagType
        all_types = ClassFlagType.get_flag_types(program=self.program)
        self.assertIn(self.teacher_visible_type, all_types)
        self.assertIn(self.teacher_notify_type, all_types)
        self.assertIn(self.admin_only_type, all_types)

    def test_teacher_visible_flags_query(self):
        """Only flags with show_to_teacher=True are returned by the filter."""
        from esp.program.models import ClassFlag
        ClassFlag.objects.create(
            subject=self.subject, flag_type=self.teacher_visible_type,
            comment='Please update', created_by=self.admin_user, modified_by=self.admin_user,
        )
        ClassFlag.objects.create(
            subject=self.subject, flag_type=self.admin_only_type,
            comment='Internal', created_by=self.admin_user, modified_by=self.admin_user,
        )
        visible = list(self.subject.flags.filter(flag_type__show_to_teacher=True))
        self.assertEqual(len(visible), 1)
        self.assertEqual(visible[0].flag_type.name, 'Needs Update')

    def test_notification_email_sent(self):
        """Creating a flag with notify_teacher_by_email=True sends personalized email to each teacher."""
        from esp.program.models import ClassFlag
        flag = ClassFlag.objects.create(
            subject=self.subject, flag_type=self.teacher_notify_type,
            comment='Please fix ASAP', created_by=self.admin_user, modified_by=self.admin_user,
        )
        mail.outbox = []
        flag.send_teacher_notification()
        teachers = list(self.subject.get_teachers())
        self.assertEqual(len(mail.outbox), len(teachers))
        for email in mail.outbox:
            self.assertIn('Class Flag Added', email.subject)
        for teacher in teachers:
            self.assertTrue(
                any(teacher.first_name in email.body for email in mail.outbox),
                "No email contained personalized greeting for %s" % teacher.first_name,
            )

    def test_no_notification_when_disabled(self):
        """Creating a flag with notify_teacher_by_email=False sends no email."""
        from esp.program.models import ClassFlag
        flag = ClassFlag.objects.create(
            subject=self.subject, flag_type=self.teacher_visible_type,
            comment='FYI', created_by=self.admin_user, modified_by=self.admin_user,
        )
        mail.outbox = []
        # Simulate the newflag check
        if flag.flag_type.notify_teacher_by_email:
            flag.send_teacher_notification()
        self.assertEqual(len(mail.outbox), 0)

    def test_flag_type_form_includes_new_fields(self):
        """FlagTypeForm includes show_to_teacher, notify_teacher_by_email, and allow_comments."""
        from esp.program.forms import FlagTypeForm
        form = FlagTypeForm()
        self.assertIn('show_to_teacher', form.fields)
        self.assertIn('notify_teacher_by_email', form.fields)
        self.assertIn('allow_comments', form.fields)
        self.assertTrue(form.fields['allow_comments'].initial)

    def test_allow_comments_default_and_form_persistence(self):
        """ClassFlagType.allow_comments defaults to True and FlagTypeForm saves both values."""
        from esp.program.forms import FlagTypeForm
        from esp.program.models import ClassFlagType

        ft_default = ClassFlagType.objects.create(name='Default Comments Flag')
        self.assertTrue(ft_default.allow_comments)

        create_form = FlagTypeForm(data={
            'name': 'No Comments Flag',
            'color': '#123456',
            'seq': 0,
            'allow_comments': False,
        })
        self.assertTrue(create_form.is_valid(), create_form.errors)
        ft = create_form.save()
        ft.refresh_from_db()
        self.assertFalse(ft.allow_comments)

        edit_form = FlagTypeForm(data={
            'name': 'No Comments Flag',
            'color': '#123456',
            'seq': 0,
            'allow_comments': True,
        }, instance=ft)
        self.assertTrue(edit_form.is_valid(), edit_form.errors)
        edit_form.save()
        ft.refresh_from_db()
        self.assertTrue(ft.allow_comments)

    def test_flag_class_strips_comment_when_disallowed(self):
        """ClassFlag.flag_class() strips comments for allow_comments=False and keeps them for True."""
        from esp.program.models import AutoClassFlagRule, ClassFlag, ClassFlagType

        no_comment_type = ClassFlagType.objects.create(
            name='No Comment Type', allow_comments=False)
        self.program.flag_types.add(no_comment_type)

        flag, created = ClassFlag.flag_class(
            self.subject, no_comment_type, comment='Should be stripped', user=self.admin_user)
        self.assertTrue(created)
        self.assertEqual(flag.comment, '')

        rule = AutoClassFlagRule(
            program=self.program, flag_type=no_comment_type, rule_data='{}', comment='Rule note')
        self.assertEqual(rule.get_comment(), '')

        allow_flag, created2 = ClassFlag.flag_class(
            self.subject, self.teacher_visible_type, comment='Keep this', user=self.admin_user)
        self.assertTrue(created2)
        self.assertEqual(allow_flag.comment, 'Keep this')

    def test_newflag_email_failure_returns_warning(self):
        """If send_teacher_notification() raises, newflag() still returns 200
        with the flag data and includes a warning message (#4223)."""
        from esp.program.models import ClassFlag
        from unittest.mock import patch

        # Log in as admin
        self.client.login(username=self.admin_user.username, password='password')

        flag_count_before = ClassFlag.objects.filter(subject=self.subject).count()

        url = '/manage/%s/newflag/' % self.program.getUrlBase()
        post_data = {
            'subject': self.subject.id,
            'flag_type': self.teacher_notify_type.id,
            'comment': 'Test email failure',
        }

        with patch.object(ClassFlag, 'send_teacher_notification',
                          side_effect=Exception('SMTP connection refused')):
            response = self.client.post(url, post_data)

        # Endpoint returns 200, not 500
        self.assertEqual(response.status_code, 200)

        # Response contains warning about failed email
        import json as _json
        response_data = _json.loads(response.content.decode('utf-8'))
        self.assertIn('warning', response_data)
        self.assertIn('email notification failed', response_data['warning'])

        # Flag HTML is still returned
        self.assertIn('flag_name', response_data)
        self.assertIn('flag_detail', response_data)

        # Flag was saved to the database
        self.assertEqual(
            ClassFlag.objects.filter(subject=self.subject).count(),
            flag_count_before + 1
        )

    def test_newflag_email_success_no_warning(self):
        """When email succeeds, the response has no warning field."""
        from esp.program.models import ClassFlag
        from unittest.mock import patch

        self.client.login(username=self.admin_user.username, password='password')

        url = '/manage/%s/newflag/' % self.program.getUrlBase()
        post_data = {
            'subject': self.subject.id,
            'flag_type': self.teacher_notify_type.id,
            'comment': 'Email works fine',
        }

        with patch.object(ClassFlag, 'send_teacher_notification'):
            response = self.client.post(url, post_data)

        self.assertEqual(response.status_code, 200)

        import json as _json
        response_data = _json.loads(response.content.decode('utf-8'))
        self.assertNotIn('warning', response_data)
        self.assertIn('flag_name', response_data)

"""
Tests for esp.program.controllers.confirmation
Source: esp/esp/program/controllers/confirmation.py

Tests ConfirmationEmailController: record creation, no-duplicate behavior,
and repeat sending logic.
"""
from unittest.mock import patch, MagicMock



from esp.cal.models import install as install_cal
from esp.program.controllers.confirmation import ConfirmationEmailController

from esp.tests.util import CacheFlushTestCase as TestCase
from esp.users.models import Record, RecordType





class ConfirmationEmailControllerTest(TestCase):
    def setUp(self):
        super().setUp()
        user_role_setup()
        install_cal()
        self.program = Program.objects.create(grade_min=7, grade_max=12)
        self.user = ESPUser.objects.create_user(
            username='confirmer',
            email='confirmer@example.com',
            password='password',
        )
        self.controller = ConfirmationEmailController()
        RecordType.objects.get_or_create(name='conf_email')

    @patch('esp.program.controllers.confirmation.send_mail')
    def test_send_confirmation_email_creates_record(self, mock_send_mail):
        """Sending a confirmation email should create a Record for the user."""
        mock_options = MagicMock()
        mock_options.send_confirmation = True

        with patch.object(
            type(self.program), 'studentclassregmoduleinfo',
            new_callable=lambda: property(lambda self: mock_options),
        ):
            self.controller.send_confirmation_email(self.user, self.program, override=True)

        rt = RecordType.objects.get(name='conf_email')
        self.assertTrue(Record.objects.filter(user=self.user, event=rt, program=self.program).exists())

    @patch('esp.program.controllers.confirmation.send_mail')
    def test_no_duplicate_without_repeat(self, mock_send_mail):
        """Sending twice without repeat=True should not send a second email."""
        mock_options = MagicMock()
        mock_options.send_confirmation = True

        with patch.object(
            type(self.program), 'studentclassregmoduleinfo',
            new_callable=lambda: property(lambda self: mock_options),
        ):
            self.controller.send_confirmation_email(self.user, self.program, override=True)
            call_count_1 = mock_send_mail.call_count
            self.controller.send_confirmation_email(self.user, self.program, override=True)
            call_count_2 = mock_send_mail.call_count

        self.assertEqual(call_count_1, call_count_2)

    @patch('esp.program.controllers.confirmation.send_mail')
    def test_repeat_sends_again(self, mock_send_mail):
        """With repeat=True, a second email should be sent."""
        mock_options = MagicMock()
        mock_options.send_confirmation = True

        with patch.object(
            type(self.program), 'studentclassregmoduleinfo',
            new_callable=lambda: property(lambda self: mock_options),
        ):
            self.controller.send_confirmation_email(self.user, self.program, override=True)
            self.controller.send_confirmation_email(self.user, self.program, repeat=True, override=True)

        self.assertEqual(mock_send_mail.call_count, 2)


class ManageDocsViewTest(TestCase):
    """Tests for the /manage/docs documentation viewer."""

    def setUp(self):
        user_role_setup()
        password = 'testpass123'

        self.admin = ESPUser.objects.create_user(
            username='docstestadmin',
            first_name='Docs',
            last_name='Admin',
            email='docsadmin@test.learningu.org',
        )
        self.admin.set_password(password)
        self.admin.save()
        self.admin.makeRole('Administrator')

        self.regular_user = ESPUser.objects.create_user(
            username='docstestuser',
            first_name='Docs',
            last_name='User',
            email='docsuser@test.learningu.org',
        )
        self.regular_user.set_password(password)
        self.regular_user.save()

        self.password = password
        self.client = Client()

    def tearDown(self):
        self.admin.delete()
        self.regular_user.delete()

    def test_index_accessible_by_admin(self):
        """Admin user can access /manage/docs and gets a 200 response."""
        self.client.login(username='docstestadmin', password=self.password)
        response = self.client.get('/manage/docs')
        self.assertEqual(response.status_code, 200)

    def test_index_blocked_for_non_admin(self):
        """Non-admin authenticated user is denied access (403)."""
        self.client.login(username='docstestuser', password=self.password)
        response = self.client.get('/manage/docs')
        self.assertEqual(response.status_code, 403)

    def test_index_redirects_anonymous(self):
        """Anonymous user is redirected away from /manage/docs."""
        response = self.client.get('/manage/docs')
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response['Location'].startswith('/accounts/login/'))

    def test_path_traversal_blocked(self):
        """Attempts to traverse outside DOCS_ADMIN_ROOT return 404."""
        self.client.login(username='docstestadmin', password=self.password)
        response = self.client.get('/manage/docs/../../../etc/passwd.rst')
        self.assertEqual(response.status_code, 404)

    def test_path_with_dotdot_blocked(self):
        """doc_path containing '..' is rejected with 404."""
        self.client.login(username='docstestadmin', password=self.password)
        response = self.client.get('/manage/docs/..%2F..%2Fetc%2Fpasswd.rst')
        self.assertEqual(response.status_code, 404)

    def test_rst_to_html_basic(self):
        """_rst_to_html converts RST text to a non-empty HTML fragment."""
        from esp.program.views import _rst_to_html
        html = _rst_to_html('Some text here.\n')
        self.assertTrue(len(html) > 0)
        self.assertIn('Some text here.', html)

    def test_rst_to_html_paragraph(self):
        """_rst_to_html converts a paragraph to a <p> tag."""
        from esp.program.views import _rst_to_html
        html = _rst_to_html('This is a paragraph.\n')
        self.assertIn('<p>', html)
        self.assertIn('This is a paragraph.', html)

    @patch('esp.program.views.os.path.isdir')
    @patch('esp.program.views.os.path.isfile')
    def test_serve_image_file(self, mock_isfile, mock_isdir):
        """Image files are served natively by the manage_docs view."""
        mock_isfile.return_value = True
        mock_isdir.return_value = False
        self.client.login(username='docstestadmin', password=self.password)
        # Mock open so it doesn't crash trying to open a fake image
        from unittest.mock import mock_open
        with patch('esp.program.views.open', mock_open(read_data=b'fakeimage')) as m:
            response = self.client.get('/manage/docs/test_image.png')
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response['Content-Type'], 'image/png')
            self.assertEqual(b''.join(response.streaming_content), b'fakeimage')


class GradeCacheInvalidationTest(TestCase):
    """Tests for issue #1601: Changing a user's grade must invalidate cache."""

    def setUp(self):
        user_role_setup()
        self.student = ESPUser.objects.create_user(
            username='gradecachetest',
            email='gradecache@test.com',
            password='test123'
        )
        self.student.makeRole('Student')

        # Create a future program
        self.program = Program.objects.create(
            name='GradeCache Test',
            url='gradecachetest',
            grade_min=7,
            grade_max=12
        )
        prog_type, _ = EventType.objects.get_or_create(description='Program')
        Event.objects.create(
            program=self.program,
            event_type=prog_type,
            start=datetime.now() + timedelta(days=30),
            end=datetime.now() + timedelta(days=31),
            short_description='Test event'
        )

        initial_yog = ESPUser.YOGFromGrade(10, ESPUser.program_schoolyear(self.program))
        self.student_info = StudentInfo.objects.create(
            user=self.student,
            graduation_year=initial_yog,
            dob=datetime.now() - timedelta(days=365*15)
        )

        self.reg_profile = RegistrationProfile.objects.create(
            user=self.student,
            program=self.program,
            student_info=self.student_info,
            most_recent_profile=True
        )

    def test_grade_change_invalidates_cache(self):
        """Changing StudentInfo.graduation_year should invalidate grade lookup."""
        initial_grade = self.student.getGrade(self.program)
        self.assertEqual(initial_grade, 10)

        # Change the grade via StudentInfo (as admin would do)
        new_yog = ESPUser.YOGFromGrade(11, ESPUser.program_schoolyear(self.program))
        self.student_info.graduation_year = new_yog
        self.student_info.save()

        # Grade should now reflect the change without manual cache flush
        updated_grade = self.student.getGrade(self.program)
        self.assertEqual(updated_grade, 11, "Grade should update after StudentInfo change")

    def test_getLastForProgram_invalidates_on_studentinfo_change(self):
        """getLastForProgram should return updated student_info after change."""
        profile1 = RegistrationProfile.getLastForProgram(self.student, self.program)
        initial_yog = profile1.student_info.graduation_year

        # Modify graduation_year
        new_yog = ESPUser.YOGFromGrade(9, ESPUser.program_schoolyear(self.program))
        self.student_info.graduation_year = new_yog
        self.student_info.save()

        # Fetch again - should get fresh data
        profile2 = RegistrationProfile.getLastForProgram(self.student, self.program)
        self.assertEqual(
            profile2.student_info.graduation_year, new_yog,
            "getLastForProgram should return updated graduation_year"
        )

    def test_getLastProfile_invalidates_on_studentinfo_change(self):
        """getLastProfile should return updated student_info after change."""
        profile1 = RegistrationProfile.getLastProfile(self.student)
        initial_yog = profile1.student_info.graduation_year

        new_yog = ESPUser.YOGFromGrade(11, ESPUser.program_schoolyear(self.program))
        self.student_info.graduation_year = new_yog
        self.student_info.save()

        profile2 = RegistrationProfile.getLastProfile(self.student)
        self.assertEqual(
            profile2.student_info.graduation_year, new_yog,
            "getLastProfile should return updated graduation_year"
        )


class HeardAboutNormalizationTest(TestCase):
    """
    Unit tests for the punctuation normalization logic inside heardabout().

    Regression test for GitHub issue #4621:
    heardabout() was calling ha_key.replace(char, '') without assigning the
    return value back to ha_key, so punctuation was never actually stripped and
    semantically identical answers were counted as separate rows.
    """

    def _normalize(self, ha_str):
        """
        Replicate the normalization logic from heardabout() in statistics.py
        so this test has no database dependency.
        """
        ha_key = ha_str.rstrip('s').lower()
        for char in ' _:-/.,!?+':
            ha_key = ha_key.replace(char, '')
        return ha_key

    def test_punctuation_variants_normalize_to_same_key(self):
        """Answers differing only in punctuation should produce the same key."""
        variants = ["friend", "friend!", "Friend.", "Friend,", "friend?", "Friend!"]
        keys = [self._normalize(v) for v in variants]
        self.assertEqual(
            len(set(keys)), 1,
            "All punctuation variants of 'friend' should normalize to the same key, "
            "but got: %s" % keys
        )

    def test_lowercase_normalization(self):
        """Normalization should be case-insensitive."""
        self.assertEqual(self._normalize("Facebook"), self._normalize("facebook"))
        self.assertEqual(self._normalize("TWITTER"), self._normalize("twitter"))

    def test_trailing_s_stripped(self):
        """Trailing 's' should be stripped (rstrip('s'))."""
        self.assertEqual(self._normalize("friends"), self._normalize("friend"))

    def test_spaces_stripped(self):
        """Spaces should be removed during normalization."""
        self.assertEqual(self._normalize("a friend"), self._normalize("afriend"))

    def test_empty_string_handled(self):
        """Empty string should normalize to empty string without error."""
        self.assertEqual(self._normalize(""), "")

    def test_only_punctuation_normalizes_to_empty(self):
        """A string of only punctuation characters should normalize to empty."""
        self.assertEqual(self._normalize("...!!!"), "")


class ClassSubjectCacheTest(ProgramFrameworkTest):
    def test_get_teachers_cache_invalidation(self):
        """
        Regression test for Issue #3836:
        Verify get_teachers() cache invalidates properly when a teacher's row is updated.
        """
        # Assign a teacher to a class
        teacher = self.teachers[0]
        test_class = self.program.classes()[0]
        test_class.makeTeacher(teacher)

        # 1. Call get_teachers() to populate the cache
        teachers_before = test_class.get_teachers()
        self.assertIn(teacher, teachers_before)

        # Store original email
        original_email = teacher.email

        # 2. Update the teacher's email and save the user
        new_email = "updated_email_xyz123@example.com"
        teacher.email = new_email
        teacher.save()

        # 3. Verify subsequent get_teachers() call returns the updated email
        #    without requiring a manual cache flush.
        updated_teachers = test_class.get_teachers()

        # Find the updated teacher object among the returned teachers
        updated_teacher = None
        for t in updated_teachers:
            if t.id == teacher.id:
                updated_teacher = t
                break

        self.assertIsNotNone(updated_teacher)
        self.assertNotEqual(updated_teacher.email, original_email)
        self.assertEqual(updated_teacher.email, new_email)
class ProgramCreationFormHandlerLookupTest(TestCase):
    """
    Verify that ProgramCreationForm.program_module_question_ids is built using
    handler lookups (not admin_title), and that the AdmissionsDashboard
    manage-only special case is preserved correctly.
    """

    def setUp(self):
        self.form = ProgramCreationForm()

    def _ids_for_question(self, question_text):
        for key, ids in self.form.program_module_question_ids.items():
            if question_text in str(key):
                return ids
        return None

    def test_admissions_dashboard_manage_only_question(self):
        """'Do students have to apply...' must include AdmissionsDashboard manage row only."""
        manage_row = ProgramModule.objects.filter(handler='AdmissionsDashboard', module_type='manage').first()
        teach_row = ProgramModule.objects.filter(handler='AdmissionsDashboard', module_type='teach').first()
        if manage_row is None:
            self.skipTest("AdmissionsDashboard manage row not in DB")
        ids = self._ids_for_question('Do students have to apply to individual classes?')
        self.assertIsNotNone(ids)
        self.assertIn(manage_row.id, ids)
        if teach_row is not None:
            self.assertNotIn(teach_row.id, ids)

    def test_admissions_dashboard_both_rows_in_teacher_question(self):
        """'If students must apply to individual classes...' must include both AdmissionsDashboard rows."""
        rows = list(ProgramModule.objects.filter(handler='AdmissionsDashboard'))
        if not rows:
            self.skipTest("AdmissionsDashboard rows not in DB")
        ids = self._ids_for_question('If students must apply to individual classes')
        self.assertIsNotNone(ids)
        for row in rows:
            self.assertIn(row.id, ids)

    def test_handler_based_lookup_includes_expected_module(self):
        """Spot-check: CreditCardModule_Stripe appears under the credit card question."""
        pm = ProgramModule.objects.filter(handler='CreditCardModule_Stripe').first()
        if pm is None:
            self.skipTest("CreditCardModule_Stripe not in DB")
        ids = self._ids_for_question('will you accept payment by credit card')
        self.assertIsNotNone(ids)
        self.assertIn(pm.id, ids)

class ProgramCreationFormDateValidationTest(TestCase):
    """Tests that ProgramCreationForm rejects registration date ranges where
    end is not strictly after start."""

    def _base_form_data(self, teacher_start, teacher_end, student_start, student_end):
        """Return a minimal set of form fields sufficient to trigger the date
        validation logic (other required fields are filled with sane defaults)."""
        return {
            'program_type': 'Splash',
            'term': '2026_Fall',
            'term_friendly': 'Fall 2026',
            'grade_min': '7',
            'grade_max': '12',
            'director_email': 'info@test.learningu.org',
            'program_size_max': '3000',
            'teacher_reg_start': teacher_start,
            'teacher_reg_end': teacher_end,
            'student_reg_start': student_start,
            'student_reg_end': student_end,
            'base_cost': '0',
            'program_modules': [],
            'class_categories': [],
            'admins': [],
        }

    def test_teacher_reg_end_before_start_invalid(self):
        """ProgramCreationForm is invalid when teacher_reg_end <= teacher_reg_start."""
        data = self._base_form_data(
            teacher_start='2026-09-01 00:00:00',
            teacher_end='2026-08-01 00:00:00',
            student_start='2026-09-01 00:00:00',
            student_end='2026-11-01 00:00:00',
        )
        form = ProgramCreationForm(data)
        self.assertFalse(form.is_valid())
        self.assertTrue(
            form.errors.get('__all__') or form.errors.get('teacher_reg_end'),
            "Expected a validation error for teacher_reg_end before teacher_reg_start, "
            "but got: %s" % form.errors,
        )

    def test_student_reg_end_before_start_invalid(self):
        """ProgramCreationForm is invalid when student_reg_end <= student_reg_start."""
        data = self._base_form_data(
            teacher_start='2026-09-01 00:00:00',
            teacher_end='2026-11-01 00:00:00',
            student_start='2026-10-01 00:00:00',
            student_end='2026-09-01 00:00:00',
        )
        form = ProgramCreationForm(data)
        self.assertFalse(form.is_valid())
        self.assertTrue(
            form.errors.get('__all__') or form.errors.get('student_reg_end'),
            "Expected a validation error for student_reg_end before student_reg_start, "
            "but got: %s" % form.errors,
        )

    def test_teacher_reg_end_equal_start_invalid(self):
        """ProgramCreationForm is invalid when teacher_reg_end == teacher_reg_start."""
        data = self._base_form_data(
            teacher_start='2026-09-01 00:00:00',
            teacher_end='2026-09-01 00:00:00',
            student_start='2026-09-01 00:00:00',
            student_end='2026-11-01 00:00:00',
        )
        form = ProgramCreationForm(data)
        self.assertFalse(form.is_valid())

    def test_student_reg_end_equal_start_invalid(self):
        """ProgramCreationForm is invalid when student_reg_end == student_reg_start."""
        data = self._base_form_data(
            teacher_start='2026-09-01 00:00:00',
            teacher_end='2026-11-01 00:00:00',
            student_start='2026-10-01 00:00:00',
            student_end='2026-10-01 00:00:00',
        )
        form = ProgramCreationForm(data)
        self.assertFalse(form.is_valid())

    def test_valid_registration_date_ranges(self):
        """ProgramCreationForm has no date-range error when both end dates are
        strictly after their respective start dates."""
        data = self._base_form_data(
            teacher_start='2026-09-01 00:00:00',
            teacher_end='2026-11-01 00:00:00',
            student_start='2026-10-01 00:00:00',
            student_end='2026-11-15 00:00:00',
        )
        form = ProgramCreationForm(data)
        # A duplicate-URL check may fire (no DB here), but we specifically
        # assert there is no cross-field date-range error.
        self.assertNotIn('teacher_reg_end', form.errors)
        self.assertNotIn('student_reg_end', form.errors)


class NewProgramLotteryDatesTest(TestCase):
    """The new program form's dates for the student and class lotteries."""

    LOTTERIES = {'student_lottery': 'StudentRegPhaseZero', 'class_lottery': 'StudentRegTwoPhase'}

    def setUp(self):
        user_role_setup()
        self.now = datetime.now().replace(second=0, microsecond=0)
        self.category = ClassCategories.objects.create(symbol='X', category='Everything')

    def day(self, offset):
        return self.now + timedelta(days=offset)

    def form_data(self, lotteries=(), **days):
        """Form data with the given lotteries selected. Dates are days from now, or None to leave them out."""
        days = {'student_reg_start': -1, 'student_reg_end': 40, 'teacher_reg_start': -1, 'teacher_reg_end': 40, **days}
        data = {
            'program_type': 'Splash',
            'term': '2222_Fall',
            'term_friendly': 'Fall 2222',
            'grade_min': '7',
            'grade_max': '12',
            'director_email': 'info@test.learningu.org',
            'program_size_max': '3000',
            'base_cost': '0',
            'class_categories': [self.category.id],
            'program_modules': [ProgramModule.objects.get(handler=self.LOTTERIES[x]).id for x in lotteries],
        }
        data.update({name: self.day(offset).strftime('%Y-%m-%d %H:%M:%S') for name, offset in days.items() if offset is not None})
        return data

    BOTH_DATES = {'student_lottery_start': 0, 'student_lottery_end': 10, 'class_lottery_start': 11,
                  'class_lottery_end': 20, 'class_reg_start': 21}

    def form_errors(self, lotteries, **days):
        return ProgramCreationForm(self.form_data(lotteries, **days)).errors

    def create_program(self, lotteries, **days):
        """Create a program through the form page."""
        make_user('Administrator', username='newprog_admin')
        self.assertTrue(self.client.login(username='newprog_admin', password='password'))
        response = self.client.post('/manage/newprogram', self.form_data(lotteries, **days))
        self.assertEqual(response.status_code, 302)
        return Program.objects.get(url='Splash/2222_Fall')

    def student_deadlines(self, program):
        perms = Permission.objects.filter(program=program, permission_type__startswith='Student')
        self.assertEqual(set(perms.values_list('role__name', flat=True)), {'Student'})
        self.assertEqual(perms.count(), perms.values('permission_type').distinct().count())
        return {perm.permission_type: (perm.start_date, perm.end_date) for perm in perms}

    def test_dates_required_for_selected_lotteries(self):
        self.assertEqual(self.form_errors([]), {})
        self.assertEqual(set(self.form_errors(['student_lottery'])),
                         {'student_lottery_start', 'student_lottery_end', 'class_reg_start'})
        self.assertEqual(set(self.form_errors(['class_lottery'])),
                         {'class_lottery_start', 'class_lottery_end', 'class_reg_start'})
        self.assertEqual(set(self.form_errors(['student_lottery', 'class_lottery'])), set(self.BOTH_DATES))
        self.assertEqual(self.form_errors(['student_lottery', 'class_lottery'], **self.BOTH_DATES), {})

    def test_dates_for_other_lotteries_are_dropped(self):
        #   Out of order, but there's no student lottery to have them
        form = ProgramCreationForm(self.form_data(['class_lottery'], **{
            **self.BOTH_DATES, 'student_lottery_start': 50, 'student_lottery_end': 45}))
        self.assertTrue(form.is_valid(), form.errors)
        self.assertIsNone(form.cleaned_data['student_lottery_start'])
        self.assertIsNone(form.cleaned_data['student_lottery_end'])
        self.assertEqual(form.cleaned_data['class_lottery_start'], self.day(11))

        form = ProgramCreationForm(self.form_data([], **self.BOTH_DATES))
        self.assertTrue(form.is_valid(), form.errors)
        for name in self.BOTH_DATES:
            self.assertIsNone(form.cleaned_data[name])

    def test_dates_must_be_in_order(self):
        both = ['student_lottery', 'class_lottery']
        for changes, field in (
            ({'student_lottery_start': -2}, 'student_lottery_start'),
            ({'student_lottery_end': 0}, 'student_lottery_end'),
            ({'class_lottery_start': 9}, 'class_lottery_start'),
            ({'class_lottery_end': 11}, 'class_lottery_end'),
            ({'class_reg_start': 19}, 'class_reg_start'),
            ({'class_reg_start': 40}, 'class_reg_start'),
            ({'class_lottery_end': 50, 'class_reg_start': 51}, 'class_reg_start'),
        ):
            with self.subTest(**changes):
                self.assertEqual(list(self.form_errors(both, **{**self.BOTH_DATES, **changes})), [field])

    def test_stages_can_meet(self):
        self.assertEqual(self.form_errors(['student_lottery', 'class_lottery'], student_lottery_start=-1,
                                          student_lottery_end=10, class_lottery_start=10, class_lottery_end=20,
                                          class_reg_start=20), {})

    def test_no_lottery_opens_everything(self):
        deadlines = self.student_deadlines(self.create_program([]))
        period = (self.day(-1), self.day(40))
        self.assertEqual(deadlines['Student/All'], period)
        self.assertEqual(deadlines['Student/MainPage'], (self.day(-1), None))
        self.assertEqual(deadlines['Student/Classes'], period)

    def test_lotteries_get_their_own_deadlines(self):
        program = self.create_program(['student_lottery', 'class_lottery'], **self.BOTH_DATES)
        deadlines = self.student_deadlines(program)
        self.assertNotIn('Student/All', deadlines)
        self.assertNotIn('Student/Catalog', deadlines)
        stages = {
            'StudentRegPhaseZero': ('Student/PhaseZero', (self.day(0), self.day(10))),
            'StudentRegTwoPhase': ('Student/Classes/Lottery', (self.day(11), self.day(20))),
            'StudentClassRegModule': ('Student/Classes', (self.day(21), self.day(40))),
        }
        for handler, (perm_type, dates) in stages.items():
            self.assertEqual(deadlines[perm_type], dates)
            #   The module management page starts out with the same dates
            pmo = ProgramModuleObj.objects.get(program=program, module__handler=handler)
            self.assertEqual((pmo.start_date, pmo.end_date), dates)
        self.assertEqual(deadlines['Student/MainPage'], (self.day(-1), None))
        for perm_type in ('Student/Confirm', 'Student/Finaid', 'Student/Payment'):
            self.assertEqual(deadlines[perm_type], (self.day(-1), self.day(40)))

    def test_one_lottery(self):
        program = self.create_program(['class_lottery'], class_lottery_start=0, class_lottery_end=10, class_reg_start=11)
        deadlines = self.student_deadlines(program)
        self.assertNotIn('Student/All', deadlines)
        self.assertNotIn('Student/PhaseZero', deadlines)
        self.assertEqual(deadlines['Student/Classes/Lottery'], (self.day(0), self.day(10)))
        self.assertEqual(deadlines['Student/Classes'], (self.day(11), self.day(40)))

    def test_program_listed_between_stages(self):
        """Students can find the program from their account while they wait for the class lottery."""
        program = self.create_program(['student_lottery', 'class_lottery'], student_lottery_start=-1,
                                      student_lottery_end=-0.5, class_lottery_start=5, class_lottery_end=10, class_reg_start=11)
        student = make_user('Student')
        profile = RegistrationProfile.getLastProfile(student)
        profile.student_info = StudentInfo.objects.create(user=student, graduation_year=ESPUser.YOGFromGrade(9))
        profile.save()
        self.assertTrue(self.client.login(username=student.username, password='password'))
        #   Which goes straight to registration when only one program is open
        self.assertRedirects(self.client.get('/myesp/redirect'), '/learn/%s/studentreg' % program.getUrlBase())

    def test_main_page_stays_open_after_registration(self):
        program = self.create_program([], student_reg_start=-30, student_reg_end=-1)
        student = make_user('Student')
        profile = RegistrationProfile.getLastProfile(student)
        profile.program = program
        profile.student_info = StudentInfo.objects.create(user=student, graduation_year=ESPUser.YOGFromGrade(9))
        profile.save()
        self.assertTrue(self.client.login(username=student.username, password='password'))
        self.assertTemplateUsed(self.client.get('/learn/%s/studentreg' % program.getUrlBase()),
                                'program/modules/studentregcore/mainpage.html')
        self.assertFalse(Permission.user_has_perm(student, 'Student/Classes', program=program))

    def test_template_dates_are_filled_in(self):
        template = self.create_program(['student_lottery', 'class_lottery'], **self.BOTH_DATES)
        form = self.client.get('/manage/newprogram?template_prog=%d' % template.id).context['form']
        for name, offset in {**self.BOTH_DATES, 'student_reg_start': -1, 'student_reg_end': 40}.items():
            self.assertEqual(form[name].value(), self.day(offset), name)

    def test_settings_form_has_no_lottery_dates(self):
        from esp.program.modules.forms.admincore import ProgramSettingsForm
        form = ProgramSettingsForm(self.form_data(['student_lottery', 'class_lottery']))
        self.assertTrue(form.is_valid(), form.errors)
        self.assertFalse(set(self.BOTH_DATES) & set(form.fields))


class SubmitTransactionRequiresPostTest(TestCase):
    def test_get_returns_405(self):
        response = self.client.get(reverse('manage_submit_transaction'))
        self.assertEqual(response.status_code, 405)


class NewProgramModulePermissionsTest(TestCase):
    """Tests that prepare_program sets initial start/end dates for permissions of enabled modules."""

    def test_new_program_sets_module_permissions_and_dates(self):
        from esp.program.models import Program, ProgramModule
        from esp.program.setup import prepare_program, commit_program
        from datetime import datetime

        user_role_setup()

        student_start = datetime(2026, 9, 1, 0, 0)
        student_end = datetime(2026, 11, 1, 0, 0)
        teacher_start = datetime(2026, 8, 1, 0, 0)
        teacher_end = datetime(2026, 10, 1, 0, 0)

        all_modules = list(ProgramModule.objects.all())

        data = {
            'student_reg_start': student_start,
            'student_reg_end': student_end,
            'teacher_reg_start': teacher_start,
            'teacher_reg_end': teacher_end,
            'program_modules': all_modules,
        }

        program = Program.objects.create(
            name='Test Perm Program',
            url='TestPerm/2026',
            grade_min=7,
            grade_max=12,
        )
        program.program_modules.set(all_modules)

        perms, modules = prepare_program(program, data)
        commit_program(program, perms)

        # Verify Student/Classes permission exists and matches student dates
        student_cls_perm = Permission.objects.filter(program=program, permission_type='Student/Classes').first()
        self.assertIsNotNone(student_cls_perm)
        self.assertEqual(student_cls_perm.start_date, student_start)
        self.assertEqual(student_cls_perm.end_date, student_end)

        # Verify Teacher/Classes/All permission exists and matches teacher dates
        teacher_cls_perm = Permission.objects.filter(program=program, permission_type='Teacher/Classes/All').first()
        self.assertIsNotNone(teacher_cls_perm)
        self.assertEqual(teacher_cls_perm.start_date, teacher_start)
        self.assertEqual(teacher_cls_perm.end_date, teacher_end)

        # Verify Volunteer/Signup permission exists and has start_date set
        volunteer_perm = Permission.objects.filter(program=program, permission_type='Volunteer/Signup').first()
        self.assertIsNotNone(volunteer_perm)
        self.assertIsNotNone(volunteer_perm.start_date)

        # Verify ProgramModuleObj instances created for program inherit dates
        program.getModules()
        student_cls_pm = ProgramModule.objects.get(handler='StudentClassRegModule')
        from esp.program.modules.base import ProgramModuleObj
        pmo = ProgramModuleObj.objects.get(program=program, module=student_cls_pm)
        self.assertEqual(pmo.start_date, student_start)
        self.assertEqual(pmo.end_date, student_end)



class ProgramModuleObjCreationTest(TestCase):
    """Tests that getFromProgModule() creates at most one row per (program, module)."""

    def setUp(self):
        self.module = ProgramModule.objects.get(handler='StudentClassRegModule')
        self.program = Program.objects.create(
            name='PMO Race Program',
            url='PMORace/2026',
            grade_min=7,
            grade_max=12,
        )

    def test_competing_insert_is_reused(self):
        """A row inserted between the existence check and our own insert is reused.

        getFromProgModule() looks for an existing row and then inserts one if it
        found none.  Two concurrent requests can both reach the insert, which the
        unique_together constraint on (program, module) rejects; the loser has to
        take the winner's row rather than raise IntegrityError.  _initial_defaults()
        is only called on the insert path, so patching it is a stand-in for the
        request that wins the race.
        """
        real_defaults = ProgramModuleObj._initial_defaults

        def _defaults_then_competing_insert(prog, mod, old_prog=None):
            defaults = real_defaults(prog, mod, old_prog)
            ProgramModuleObj.objects.create(program=prog, module=mod, seq=99, required=False)
            return defaults

        with patch.object(ProgramModuleObj, '_initial_defaults',
                          staticmethod(_defaults_then_competing_insert)):
            moduleobj = ProgramModuleObj.getFromProgModule(self.program, self.module)

        self.assertEqual(ProgramModuleObj.objects.filter(program=self.program,
                                                         module=self.module).count(), 1)
        #   The winner's row comes back, rather than a second row of our own.
        self.assertEqual(moduleobj.seq, 99)

    def test_repeated_calls_reuse_one_row(self):
        first = ProgramModuleObj.getFromProgModule(self.program, self.module)
        second = ProgramModuleObj.getFromProgModule(self.program, self.module)
        self.assertEqual(first.id, second.id)
        self.assertEqual(ProgramModuleObj.objects.filter(program=self.program,
                                                         module=self.module).count(), 1)

    def test_new_row_copies_values_from_old_program(self):
        old_program = Program.objects.create(
            name='PMO Old Program',
            url='PMOOld/2025',
            grade_min=7,
            grade_max=12,
        )
        ProgramModuleObj.objects.create(program=old_program, module=self.module, seq=42,
                                        required=True, required_label='Sign up',
                                        start_date=datetime(2025, 3, 1, 0, 0),
                                        end_date=datetime(2025, 4, 1, 0, 0))
        # Dates come from the new program's deadlines, not the old program's
        start = datetime(2026, 3, 1, 0, 0)
        end = datetime(2026, 4, 1, 0, 0)
        Permission.objects.create(role=Group.objects.get_or_create(name='Student')[0],
                                  permission_type='Student/Classes', program=self.program,
                                  start_date=start, end_date=end)

        moduleobj = ProgramModuleObj.getFromProgModule(self.program, self.module,
                                                       old_prog=old_program)

        self.assertEqual(moduleobj.seq, 42)
        self.assertTrue(moduleobj.required)
        self.assertEqual(moduleobj.required_label, 'Sign up')
        self.assertEqual(moduleobj.start_date, start)
        self.assertEqual(moduleobj.end_date, end)


class ProgramValidatorsTest(TestCase):
    """Tests for Program name/url validation."""

    def test_valid_program_name_and_url(self):
        field = Program._meta.get_field('name')
        for name in ["Splash 2026", "Splash! 2013", "Delve 2005 (Winter)"]:
            field.clean(name, None)
        field = Program._meta.get_field('url')
        for url in ["Splash/2026_Spring", "TestProgram/2222_Summer", "Splash/2007_Fall_1"]:
            field.clean(url, None)

    def test_program_name_rejects_markup(self):
        field = Program._meta.get_field('name')
        for name in ["Harda <script>alert('BCA Power')</script>", "Splash>2026", "Splash\n2026"]:
            with self.assertRaises(ValidationError):
                field.clean(name, None)

    def test_program_url_rejects_markup_and_bad_shape(self):
        field = Program._meta.get_field('url')
        # Missing or extra path segments, and characters that can't be routed.
        for url in ["splash-2026", "Splash/2026/Spring", "test-url-<script>", "Splash/"]:
            with self.assertRaises(ValidationError):
                field.clean(url, None)


class ProgramCreationFormValidationTest(TestCase):
    """The url and name fields aren't on ProgramCreationForm, so the form has to
    validate the values it builds them from."""

    def form_errors(self, **overrides):
        data = {'program_type': 'Splash', 'term': '2026_Spring', 'term_friendly': 'Spring 2026'}
        data.update(overrides)
        form = ProgramCreationForm(data)
        form.is_valid()
        return form.errors

    def test_markup_in_term_friendly_is_rejected(self):
        errors = self.form_errors(term_friendly="<script>alert('XSS')</script>")
        self.assertIn('term_friendly', errors)

    def test_markup_in_program_type_is_rejected(self):
        errors = self.form_errors(program_type="Splash<script>")
        self.assertIn('program_type', errors)

    def test_each_title_field_is_validated_independently(self):
        errors = self.form_errors(term='Splash! 2013', term_friendly='Splash<script>')
        self.assertIn('term', errors)
        self.assertIn('term_friendly', errors)

    def test_missing_program_type_does_not_raise(self):
        errors = self.form_errors(program_type='')
        self.assertIn('program_type', errors)

    def test_overlong_assembled_name_and_url_are_rejected(self):
        errors = self.form_errors(program_type='S' * 60, term='2' * 40, term_friendly='F' * 40)
        self.assertIn('term', errors)
        self.assertIn('term_friendly', errors)

    def test_valid_title_fields_produce_no_title_errors(self):
        errors = self.form_errors()
        for field_name in ('program_type', 'term', 'term_friendly'):
            self.assertNotIn(field_name, errors)


class NewProgramTemplateCopyTest(TestCase):
    """Creating a program from a template copies the template's settings."""

    def setUp(self):
        from esp.program.modules.program_settings import ClassRegModuleInfo, StudentClassRegModuleInfo
        self.template = make_program(program_type='TemplateSource', instance_name='2222_Summer')
        self.template.getModules()
        ClassRegModuleInfo.objects.filter(program=self.template).update(class_max_size=37)
        StudentClassRegModuleInfo.objects.filter(program=self.template).update(priority_limit=5)
        Tag.setTag('studentschedule_show_empty_blocks', target=self.template, value='True')
        self.module = ProgramModule.objects.get(handler='StudentClassRegModule')
        ProgramModuleObj.objects.filter(program=self.template, module=self.module).update(
            seq=987, start_date=datetime(2001, 1, 1), end_date=datetime(2001, 2, 1))
        make_user('Administrator', username='template_admin')
        self.assertTrue(self.client.login(username='template_admin', password='password'))
        self.url = '/manage/newprogram/?template_prog=%d' % self.template.id

    def form_action(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        match = re.search(r'<form action="([^"]*)" method="post">', response.content.decode())
        self.assertIsNotNone(match, 'Program creation form not found')
        return match.group(1).replace('&amp;', '&')

    def test_form_keeps_template_choice(self):
        self.assertIn('template_prog=%d' % self.template.id, self.form_action())

    def test_submit_copies_template_settings(self):
        from esp.program.modules.program_settings import ClassRegModuleInfo, StudentClassRegModuleInfo
        response = self.client.post(self.form_action(), {
            'term': '2223_Summer',
            'term_friendly': 'Summer 2223',
            'grade_min': '7',
            'grade_max': '12',
            'director_email': 'info@test.learningu.org',
            'program_size_max': '3000',
            'program_type': 'TemplateCopy',
            'program_modules': [m.id for m in self.template.program_modules.all()],
            'class_categories': [c.id for c in self.template.class_categories.all()],
            'teacher_reg_start': '2000-01-01 00:00:00',
            'teacher_reg_end': '3001-01-01 00:00:00',
            'student_reg_start': '2000-01-01 00:00:00',
            'student_reg_end': '3001-01-01 00:00:00',
            'publish_start': '2000-01-01 00:00:00',
            'publish_end': '3001-01-01 00:00:00',
            'base_cost': '0',
            **LOTTERY_DATES,
        })
        self.assertEqual(response.status_code, 302)
        new_prog = Program.objects.get(url='TemplateCopy/2223_Summer')
        self.assertEqual(ClassRegModuleInfo.objects.get(program=new_prog).class_max_size, 37)
        self.assertEqual(StudentClassRegModuleInfo.objects.get(program=new_prog).priority_limit, 5)
        self.assertTrue(Tag.getBooleanTag('studentschedule_show_empty_blocks', program=new_prog))
        new_pmo = ProgramModuleObj.objects.get(program=new_prog, module=self.module)
        self.assertEqual(new_pmo.seq, 987)
        # The template's dates have passed; the new program's come from the form
        self.assertEqual(new_pmo.end_date, datetime(3001, 1, 1))
