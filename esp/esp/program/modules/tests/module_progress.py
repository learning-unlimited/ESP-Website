__author__    = "Individual contributors (see AUTHORS file)"
__date__      = "$DATE$"
__rev__       = "$REV$"
__license__   = "AGPL v.3"
__copyright__ = """
This file is part of the ESP Web Site
Copyright (c) 2024 by the individual contributors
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

from datetime import datetime
from unittest import mock

from django.contrib.auth.models import Group
from django.template import Context
from django.test import RequestFactory, SimpleTestCase, override_settings

from esp.accounting.controllers import IndividualAccountingController
from esp.program.models import ClassCategories, Program, ProgramModule, StudentRegistration
from esp.program.modules.base import ProgramModuleObj
from esp.program.modules.checklist import get_checklist_context, get_checklist_progress, get_module_page_checklist_context
from esp.program.modules.handlers.studentcustomformmodule import StudentCustomFormModule
from esp.program.modules.handlers.studentregtwophase import StudentRegTwoPhase
from esp.program.templatetags.modules import registration_checklist
from esp.program.tests import ProgramFrameworkTest
from esp.themes.controllers import ThemeController
from esp.users.models import Permission, Record, RecordType


class RegistrationChecklistTagTest(ProgramFrameworkTest):
    """Unit tests for the registration_checklist template tag used by
    module_base.html.

    These tests call the tag function directly using a RequestFactory-built
    request, so no URL routing or permission setup is required.
    """

    def setUp(self):
        super().setUp()
        self.scrmi = self.program.studentclassregmoduleinfo
        self.scrmi.show_checklist = True
        self.scrmi.save()
        self.crmi = self.program.classregmoduleinfo
        self.crmi.show_checklist = True
        self.crmi.save()

    def _make_request(self, tl=None, with_program=True):
        request = RequestFactory().get('/')
        request.user = self.teachers[0] if tl == 'teach' else self.students[0]
        if with_program:
            request.program = self.program
        if tl is not None:
            request.tl = tl
        return request

    def _checklist(self, tl=None, with_program=True, **extra):
        return registration_checklist(Context(dict(extra, request=self._make_request(tl, with_program))))

    def test_returns_empty_without_request_in_context(self):
        self.assertEqual(registration_checklist(Context({})), {})

    def test_returns_empty_without_program_on_request(self):
        self.assertEqual(self._checklist('learn', with_program=False), {})

    def test_returns_empty_outside_registration(self):
        """Shared templates render as plain pages without a tl or for admin pages."""
        for tl in (None, 'manage'):
            self.assertEqual(self._checklist(tl), {})

    def test_returns_module_page_context(self):
        """Checklist links point back to the main page on module pages."""
        for tl, options, mainpage in (('learn', self.scrmi, 'studentreg'), ('teach', self.crmi, 'teacherreg')):
            result = self._checklist(tl)
            self.assertEqual(result['options'], options)
            self.assertEqual(result['extra_steps'], '%s:extra_steps' % tl)
            self.assertEqual(result['program'], self.program)
            self.assertTrue(result['is_module_page'])
            self.assertEqual(result['mainpage_url'], '/%s/%s/%s' % (tl, self.program.url, mainpage))
            self.assertIn('modules', result)
            self.assertIn('records', result)
            self.assertTrue(result['show_list'])

    def test_no_list_when_checklist_disabled(self):
        self.scrmi.show_checklist = False
        self.scrmi.save()
        self.assertFalse(self._checklist('learn')['show_list'])

    def test_completedAll_false_when_required_module_incomplete(self):
        """completedAll is False when a required module has not been completed."""
        # Make StudentAcknowledgementModule required for this program
        pm = ProgramModule.objects.get(handler='StudentAcknowledgementModule')
        pmo = ProgramModuleObj.getFromProgModule(self.program, pm)
        pmo.__class__ = ProgramModuleObj
        pmo.required = True
        pmo.save()
        # student0 has not submitted the acknowledgement, so completedAll should be False
        self.assertFalse(self._checklist('learn')['completedAll'])

    def test_completedAll_true_when_no_required_modules(self):
        """completedAll is True when no required modules exist for the program."""
        # Make all modules non-required
        for pmo in self.program.getModules():
            pmo.__class__ = ProgramModuleObj
            pmo.required = False
            pmo.save()
        self.assertTrue(self._checklist('learn')['completedAll'])

    def test_reuses_checklist_from_view(self):
        """The main pages pass their own checklist, which the tag must not replace."""
        checklist = {'modules': [], 'options': self.crmi, 'open_steps_done': True, 'program': self.program}
        self.assertIs(self._checklist('teach', checklist=checklist), checklist)

    def test_view_can_turn_off_checklist(self):
        """The student main page passes an empty checklist for onsite registration."""
        self.assertEqual(self._checklist('learn', checklist={}), {})

    def test_looks_up_checklist_once_per_render(self):
        """module_base.html calls the tag from two blocks."""
        context = Context({'request': self._make_request('teach')})
        with mock.patch('esp.program.templatetags.modules.get_module_page_checklist_context',
                        wraps=get_module_page_checklist_context) as lookup:
            first = registration_checklist(context)
            second = registration_checklist(context)
        self.assertIs(first, second)
        self.assertEqual(lookup.call_count, 1)

    def _in_theme_sidebar(self, theme_name, settings):
        with mock.patch.object(ThemeController, 'get_current_theme', return_value=theme_name), \
                mock.patch.object(ThemeController, 'get_template_settings', return_value=settings):
            return self._checklist('teach')['in_theme_sidebar']

    def test_theme_sidebar_setting(self):
        """Only themes with a checklist_in_sidebar setting can move the list there."""
        self.assertTrue(self._in_theme_sidebar('bigpicture', {'checklist_in_sidebar': True}))
        self.assertFalse(self._in_theme_sidebar('bigpicture', {'checklist_in_sidebar': False}))
        # The setting can linger in the theme settings after switching themes.
        self.assertFalse(self._in_theme_sidebar('droplets', {'checklist_in_sidebar': True}))


class RequiredModuleProgressIntegrationTest(ProgramFrameworkTest):
    """Integration tests: student registration pages show the checklist.

    These tests use the Django test client to make full HTTP requests.
    The program is set up with StudentAcknowledgementModule as the only
    required module, force_show_required_modules=True, and the checklist
    turned on.

    The test student has Student/All permission (set up by ProgramFrameworkTest)
    so they can reach all student-facing module pages.
    """

    # Text that appears in the checklist table header (checkboxes.html)
    CHECKLIST_MARKER = 'Steps for Registration'
    SIDEBAR_MARKER = 'reg-checklist-col'

    def setUp(self):
        super().setUp()
        self.add_user_profiles()

        # Make only StudentAcknowledgementModule required; silence all others
        ack_pm = ProgramModule.objects.get(handler='StudentAcknowledgementModule')
        for pmo in self.program.getModules():
            pmo.__class__ = ProgramModuleObj
            pmo.required = (pmo.module == ack_pm)
            pmo.save()

        # Enable the required-module redirect flow with the checklist
        self.scrmi = self.program.studentclassregmoduleinfo
        self.scrmi.force_show_required_modules = True
        self.scrmi.show_checklist = True
        self.scrmi.save()

        # Log in as the first test student
        self.student = self.students[0]
        self.client.login(username=self.student.username, password='password')

    def test_required_module_page_shows_progress_checklist(self):
        """Visiting studentreg with an incomplete required module should
        serve the required module page including the registration checklist."""
        response = self.client.get('/learn/%s/studentreg' % self.program.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.SIDEBAR_MARKER)
        self.assertContains(response, self.CHECKLIST_MARKER)

    def test_steps_are_not_links_while_required_modules_are_forced(self):
        """Students shouldn't be able to click past the required modules."""
        response = self.client.get('/learn/%s/studentreg' % self.program.url)
        self.assertContains(response, 'Student Acknowledgement')
        self.assertNotContains(response, 'class="vModuleLink"')

    def test_no_checklist_when_checklist_disabled(self):
        """With the checklist turned off, the acknowledgement page has none."""
        self.scrmi.show_checklist = False
        self.scrmi.save()
        response = self.client.get('/learn/%s/acknowledgement' % self.program.url)
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, self.CHECKLIST_MARKER)
        self.assertNotContains(response, self.SIDEBAR_MARKER)

    def test_mainpage_shows_checklist_when_force_show_disabled(self):
        """When force_show_required_modules is False, hitting studentreg shows
        the main page, with the checklist column and linked steps.  The
        required module page itself also shows the checklist when visited
        directly (because registration_checklist reads request.tl and
        request.program)."""
        self.scrmi.force_show_required_modules = False
        self.scrmi.save()
        response = self.client.get('/learn/%s/studentreg' % self.program.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Student registration for')
        self.assertContains(response, self.SIDEBAR_MARKER)
        self.assertContains(response, 'registration requirements done')
        self.assertContains(response, 'class="vModuleLink"')
        ack_response = self.client.get('/learn/%s/acknowledgement' % self.program.url)
        self.assertEqual(ack_response.status_code, 200)
        self.assertContains(ack_response, self.SIDEBAR_MARKER)

    def test_class_pages_have_no_checklist(self):
        """Pages students open on purpose to pick classes show no checklist."""
        self.scrmi.force_show_required_modules = False
        self.scrmi.save()
        cls = self.program.classes()[0]
        timeslot = self.program.getTimeSlots()[0]
        for view in ('fillslot/%d' % timeslot.id, 'class_docs/%d' % cls.id):
            response = self.client.get('/learn/%s/%s' % (self.program.url, view))
            self.assertEqual(response.status_code, 200)
            self.assertNotContains(response, self.SIDEBAR_MARKER)
            self.assertNotContains(response, self.CHECKLIST_MARKER)


class TeacherChecklistLayoutIntegrationTest(ProgramFrameworkTest):
    """Integration tests: teacher module pages show the checklist column."""

    SIDEBAR_MARKER = RequiredModuleProgressIntegrationTest.SIDEBAR_MARKER

    def setUp(self):
        super().setUp()
        self.add_user_profiles()
        crmi = self.program.classregmoduleinfo
        crmi.show_checklist = True
        crmi.save()
        self.teacher = self.teachers[0]
        self.client.login(username=self.teacher.username, password='password')

    def test_mainpage_and_module_page_show_checklist_column(self):
        for view in ('teacherreg', 'availability'):
            response = self.client.get('/teach/%s/%s' % (self.program.url, view))
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, self.SIDEBAR_MARKER)
            self.assertContains(response, 'registration requirements done')
            self.assertContains(response, 'id="reg-checklist-steps"')

    def test_class_registration_form_has_no_checklist(self):
        response = self.client.get('/teach/%s/makeaclass' % self.program.url)
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, self.SIDEBAR_MARKER)
        self.assertNotContains(response, RequiredModuleProgressIntegrationTest.CHECKLIST_MARKER)

    def test_class_tool_pages_have_no_checklist(self):
        cls = self.teacher.getTaughtClasses(self.program)[0]
        for view in ('copyclasses', 'class_status/%d' % cls.id, 'coteachers?clsid=%d' % cls.id):
            response = self.client.get('/teach/%s/%s' % (self.program.url, view))
            self.assertEqual(response.status_code, 200)
            self.assertNotContains(response, self.SIDEBAR_MARKER)
            self.assertNotContains(response, RequiredModuleProgressIntegrationTest.CHECKLIST_MARKER)

    def test_no_checklist_column_when_checklist_disabled(self):
        crmi = self.program.classregmoduleinfo
        crmi.show_checklist = False
        crmi.save()
        response = self.client.get('/teach/%s/availability' % self.program.url)
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, self.SIDEBAR_MARKER)

    def test_bigpicture_shows_checklist_in_its_sidebar(self):
        settings = dict(ThemeController().get_template_settings(), checklist_in_sidebar=True)
        with mock.patch.object(ThemeController, 'get_current_theme', return_value='bigpicture'), \
                mock.patch.object(ThemeController, 'get_template_settings', return_value=settings):
            response = self.client.get('/teach/%s/availability' % self.program.url)
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertEqual(html.count(self.SIDEBAR_MARKER), 1)
        sidebar_start = html.index('id="sidebar"')
        main_start = html.index('id="main"')
        self.assertTrue(sidebar_start < html.index(self.SIDEBAR_MARKER) < main_start)
        self.assertNotIn('reg-columns', html)

    def _require_acknowledgement(self, force_show):
        """Make the (unfinished) teacher acknowledgement a required step."""
        pm = ProgramModule.objects.get(handler='TeacherAcknowledgementModule')
        pmo = ProgramModuleObj.getFromProgModule(self.program, pm)
        pmo.__class__ = ProgramModuleObj
        pmo.required = True
        pmo.save()
        scrmi = self.program.studentclassregmoduleinfo
        scrmi.force_show_required_modules = force_show
        scrmi.save()

    def test_steps_are_not_links_while_required_modules_are_forced(self):
        """Teachers shouldn't be able to click past the required modules."""
        self._require_acknowledgement(force_show=True)
        response = self.client.get('/teach/%s/availability' % self.program.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Teacher Acknowledgement')
        self.assertNotContains(response, 'class="vModuleLink"')

    def test_steps_are_links_when_required_modules_are_not_forced(self):
        self._require_acknowledgement(force_show=False)
        response = self.client.get('/teach/%s/availability' % self.program.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'class="vModuleLink"')


class ClosedStepsTest(ProgramFrameworkTest):
    """The student checklist lists steps whose page's deadline isn't open as closed."""

    def setUp(self):
        modules = [ProgramModule.objects.get(handler=handler, module_type='learn') for handler in (
            'StudentRegCore', 'StudentClassRegModule', 'StudentJunctionAppModule', 'FinancialAidAppModule',
            'DonationModule', 'CreditCardModule_Stripe', 'StudentCustomFormModule')]
        super().setUp(modules=modules)
        self.add_user_profiles()
        self.schedule_randomly()
        scrmi = self.program.studentclassregmoduleinfo
        scrmi.force_show_required_modules = False
        scrmi.save()
        # These are only steps once the program has set them up, such as with application questions
        for pmo in self.program.getModules(tl='learn'):
            if pmo.module.handler not in ('StudentRegCore', 'StudentClassRegModule'):
                patcher = mock.patch.object(type(pmo), 'isStep', lambda self: True)
                patcher.start()
                self.addCleanup(patcher.stop)
        self._require()
        self.student = self.students[0]
        self._open_only('Student/MainPage')
        self.client.login(username=self.student.username, password='password')

    def _open_only(self, *permission_types):
        Permission.objects.filter(program=self.program, permission_type__startswith='Student/').delete()
        for name in permission_types:
            self._open(name)

    def _open(self, permission_type, **kwargs):
        kwargs = kwargs or {'role': Group.objects.get(name='Student')}
        Permission.objects.create(permission_type=permission_type, program=self.program, **kwargs)

    def _checklist(self, user=None, **kwargs):
        return get_checklist_context(user or self.student, self.program, 'learn', **kwargs)

    def _states(self, user=None):
        return {m.module.handler: m.schedule_state for m in self._checklist(user)['modules']}

    def _require(self, *handlers):
        """Make these the only required modules."""
        for pmo in ProgramModuleObj.objects.filter(program=self.program).select_related('module'):
            pmo.required = pmo.module.handler in handlers
            pmo.save()

    def test_steps_are_closed_with_their_deadlines(self):
        deadlines = {'StudentJunctionAppModule': 'Student/Applications', 'FinancialAidAppModule': 'Student/Finaid',
                     'DonationModule': 'Student/ExtraCosts', 'CreditCardModule_Stripe': 'Student/Payment'}
        states = self._states()
        self.assertEqual({handler: states[handler] for handler in deadlines}, dict.fromkeys(deadlines, 'closed'))
        self.assertEqual(states['StudentCustomFormModule'], 'open')
        for handler, name in deadlines.items():
            with self.subTest(handler=handler):
                self._open_only('Student/MainPage', name)
                self.assertEqual(self._states()[handler], 'open')

    def test_closed_steps_arent_links(self):
        self.assertContains(self.client.get('/learn/%s/studentreg' % self.program.url), 'Financial Aid Application <i>(closed)</i>')
        self.assertNotContains(self.client.get('/learn/%s/studentreg' % self.program.url), '/finaid"')
        self._open('Student/Finaid')
        self.assertContains(self.client.get('/learn/%s/studentreg' % self.program.url), '/finaid"')

    def test_a_students_own_deadline_keeps_the_step_open_for_them(self):
        self._open('Student/Finaid', user=self.student)
        self.assertEqual(self._states()['FinancialAidAppModule'], 'open')
        self.assertEqual(self._states(self.students[1])['FinancialAidAppModule'], 'closed')

    def test_administrators_can_open_every_step(self):
        self.assertNotIn('closed', self._states(self.admins[0]).values())

    def test_a_deadline_still_to_open_gives_the_steps_date(self):
        role = Group.objects.get(name='Student')
        self._open('Student/Finaid', role=role, start_date=datetime(2099, 11, 20))
        self._open('Student/Finaid', role=role, start_date=datetime(2099, 11, 12))
        self._open('Student/Finaid', user=self.students[1], start_date=datetime(2099, 11, 10))
        step = next(m for m in self._checklist()['modules'] if m.module.handler == 'FinancialAidAppModule')
        self.assertEqual((step.schedule_state, step.opens_on), ('upcoming', datetime(2099, 11, 12)))

    def test_required_steps_closed_by_their_deadline_still_count(self):
        """The student can't confirm without them, so the checklist mustn't say that everything is done."""
        self._require('FinancialAidAppModule')
        checklist = self._checklist()
        self.assertFalse(checklist['completedAll'])
        progress = get_checklist_progress(checklist)
        self.assertEqual((progress['done'], progress['total']), (0, 1))
        self.assertContains(self.client.get('/learn/%s/studentreg' % self.program.url), 'Financial Aid Application is closed.')

    def test_a_deadline_opening_after_the_module_ends_doesnt_give_a_date(self):
        self._open('Student/Finaid', role=Group.objects.get(name='Student'), start_date=datetime(2099, 11, 12))
        finaid = self._pmo('FinancialAidAppModule')
        for end_date, state in ((datetime(2099, 11, 1), 'closed'), (datetime(2099, 12, 1), 'upcoming')):
            finaid.end_date = end_date
            finaid.save()
            self.assertEqual(self._states()['FinancialAidAppModule'], state)

    def _pmo(self, handler):
        return ProgramModuleObj.objects.get(program=self.program, module__handler=handler)

    def _next_step_after_closed_finaid(self, force_order):
        """The next step when financial aid is listed first but closed, and the custom form is open."""
        self._require('FinancialAidAppModule', 'StudentCustomFormModule')
        finaid = self._pmo('FinancialAidAppModule')
        finaid.seq = -1
        finaid.save()
        scrmi = self.program.studentclassregmoduleinfo
        scrmi.force_show_required_modules = force_order
        scrmi.save()
        return get_checklist_progress(self._checklist())['next_step'].module.handler

    def test_the_next_step_is_one_thats_open(self):
        self.assertEqual(self._next_step_after_closed_finaid(force_order=False), 'StudentCustomFormModule')

    def test_the_next_step_is_the_one_holding_the_student_if_steps_are_forced_in_order(self):
        self.assertEqual(self._next_step_after_closed_finaid(force_order=True), 'FinancialAidAppModule')

    def test_deadlines_dont_close_steps_for_students_registered_onsite(self):
        # The profile's page has no deadline of its own
        profile = ProgramModule.objects.get(handler='StudentRegProfileModule', module_type='learn')
        self.program.program_modules.add(profile)
        url = '/learn/%s/profile' % self.program.url
        self.assertNotContains(self.client.get(url), '/finaid"')
        self._register_onsite()
        self.assertContains(self.client.get(url), '/finaid"')

    def _register_onsite(self):
        session = self.client.session
        session['user_morph'] = {'onsite': True, 'olduser_id': self.admins[0].id, 'retTitle': 'OnSite Registration!'}
        session.save()

    def _assert_confirming(self, allowed):
        """Check the main page's button and the page it leads to."""
        response = self.client.get('/learn/%s/studentreg' % self.program.url)
        self.assertContains(response, 'disabled="disabled"', count=int(not allowed))
        self.client.get('/learn/%s/confirmreg' % self.program.url)
        self.assertEqual(self.program.isConfirmed(self.student), allowed)
        return response

    def _sign_up_for_class(self):
        StudentRegistration.objects.filter(user=self.student).delete()
        self.program.sections()[0].preregister_student(self.student, overridefull=True)

    def test_students_cant_confirm_before_a_required_step_opens(self):
        """Even one that's done, such as signing up for classes when the class lottery assigned some."""
        self._require('StudentClassRegModule')
        self._sign_up_for_class()
        self._open_only('Student/All')
        classreg = self._pmo('StudentClassRegModule')
        classreg.start_date = datetime(2099, 11, 12)
        classreg.save()
        response = self._assert_confirming(False)
        self.assertContains(response, 'Still to open:')
        self.assertContains(response, 'Sign up for Classes (November 12).')
        self.assertContains(response, 'Sign up for Classes opens on November 12.')
        self.assertNotContains(response, 'All registration requirements are done.')
        classreg.start_date = datetime(2000, 1, 1)
        classreg.save()
        self._assert_confirming(True)

    def test_optional_steps_still_to_open_dont_stop_students_confirming(self):
        self._open_only('Student/All')
        finaid = self._pmo('FinancialAidAppModule')
        finaid.start_date = datetime(2099, 11, 12)
        finaid.save()
        self._assert_confirming(True)

    def test_required_steps_that_have_ended_dont_stop_students_confirming(self):
        self._require('FinancialAidAppModule')
        self._open_only('Student/All')
        finaid = self._pmo('FinancialAidAppModule')
        finaid.end_date = datetime(2000, 1, 1)
        finaid.save()
        self._assert_confirming(True)

    def test_students_cant_confirm_before_a_required_steps_deadline_opens(self):
        self._require('StudentClassRegModule')
        self._sign_up_for_class()
        self._open_only('Student/MainPage', 'Student/Confirm')
        self._open('Student/Classes', role=Group.objects.get(name='Student'), start_date=datetime(2099, 11, 12))
        response = self._assert_confirming(False)
        self.assertContains(response, 'Sign up for Classes (November 12).')
        self.assertContains(response, 'Sign up for Classes opens on November 12.')

    def test_a_required_step_opens_once_its_window_and_deadline_both_have(self):
        self._require('FinancialAidAppModule')
        self._open_only('Student/MainPage', 'Student/Confirm')
        self._open('Student/Finaid', role=Group.objects.get(name='Student'), start_date=datetime(2099, 11, 12))
        finaid = self._pmo('FinancialAidAppModule')
        for start, opens in ((1, 12), (20, 20)):
            finaid.start_date = datetime(2099, 11, start)
            finaid.save()
            self.assertContains(self._assert_confirming(False), '%s (November %s).' % (finaid.get_link_title(), opens))
            # Deadlines don't hold students registered onsite
            self.assertEqual([m.opens_on for m in self._checklist(onsite=True)['still_to_open']], [finaid.start_date])

    def test_the_checklist_gives_the_date_of_an_unfinished_step_on_the_main_page(self):
        """Class registration has no page of its own, so its deadline isn't its main view's."""
        self._require('StudentClassRegModule')
        StudentRegistration.objects.filter(user=self.student).delete()
        self._open('Student/Classes', role=Group.objects.get(name='Student'), start_date=datetime(2099, 11, 12))
        self.assertEqual(self._states()['StudentClassRegModule'], 'upcoming')
        response = self.client.get('/learn/%s/studentreg' % self.program.url)
        self.assertContains(response, 'Sign up for Classes opens on November 12.')

    def test_students_can_confirm_between_two_openings_of_a_deadline(self):
        self._require('StudentClassRegModule')
        self._sign_up_for_class()
        self._open_only('Student/MainPage', 'Student/Confirm')
        role = Group.objects.get(name='Student')
        self._open('Student/Classes', role=role, start_date=datetime(2000, 1, 1), end_date=datetime(2000, 2, 1))
        self._open('Student/Classes', role=role, start_date=datetime(2099, 11, 12))
        self._assert_confirming(True)

    def test_only_a_class_lottery_that_hasnt_opened_before_stops_students_confirming(self):
        self.program.program_modules.add(ProgramModule.objects.get(handler='StudentRegTwoPhase'))
        self.program.getModules()
        self._require('StudentRegTwoPhase')
        # Student/All doesn't open the class lottery early
        self._open_only('Student/All')
        role = Group.objects.get(name='Student')
        self._open('Student/Classes/Lottery', role=role, start_date=datetime(2099, 11, 12))
        lottery = next(m for m in self.program.getModules(tl='learn') if m.module.handler == 'StudentRegTwoPhase')
        self.assertTrue(lottery.still_to_open(self.student))
        self.assertFalse(lottery.still_to_open(self.student, onsite=True))
        self._assert_confirming(False)
        self._open('Student/All', role=role, start_date=datetime(2000, 1, 1), end_date=datetime(2000, 2, 1))
        self._assert_confirming(False)
        # Nor does closing one of its deadlines before it opens
        self._open('Student/Classes/Lottery', user=self.student, start_date=datetime(2099, 11, 11), end_date=datetime(2000, 2, 1))
        self._assert_confirming(False)
        self._open('Student/Classes/Lottery', role=role, start_date=datetime(2000, 1, 1), end_date=datetime(2000, 2, 1))
        self._assert_confirming(True)

    def test_a_class_lottery_closed_before_it_opens_doesnt_stop_students_confirming(self):
        self.program.program_modules.add(ProgramModule.objects.get(handler='StudentRegTwoPhase'))
        self.program.getModules()
        self._require('StudentRegTwoPhase')
        self._open_only('Student/All')
        self._open('Student/Classes/Lottery', user=self.student, start_date=datetime(2099, 11, 12), end_date=datetime(2000, 2, 1))
        self.assertEqual(self._states()['StudentRegTwoPhase'], 'closed')
        self._assert_confirming(True)

    def test_steps_stay_linked_while_a_required_step_is_still_to_open(self):
        """Forcing required steps doesn't hold students at one that hasn't opened."""
        self._require('StudentClassRegModule')
        self._open_only('Student/All')
        scrmi = self.program.studentclassregmoduleinfo
        scrmi.force_show_required_modules = True
        scrmi.save()
        classreg = self._pmo('StudentClassRegModule')
        classreg.start_date = datetime(2099, 11, 12)
        classreg.save()
        self.assertContains(self.client.get('/learn/%s/studentreg' % self.program.url), '/finaid"')

    def test_confirmed_students_can_view_their_receipt_with_a_step_left_to_do(self):
        self._require('StudentClassRegModule')
        self._open('Student/Confirm')
        confirm = '/learn/%s/confirmreg' % self.program.url
        mainpage = '/learn/%s/studentreg' % self.program.url
        StudentRegistration.objects.filter(user=self.student).delete()
        self.assertContains(self.client.get(mainpage), 'disabled="disabled"')
        self.assertContains(self.client.get(confirm), 'You must finish all the necessary steps first', status_code=500)
        self.assertFalse(self.program.isConfirmed(self.student))
        Record.objects.create(user=self.student, program=self.program, event=RecordType.objects.get(name='reg_confirmed'))
        self.assertNotContains(self.client.get(mainpage), 'disabled="disabled"')
        self.assertEqual(self.client.get(confirm).status_code, 200)
        self.assertEqual(Record.objects.filter(user=self.student, event__name='reg_confirmed').count(), 1)
        with mock.patch.object(Program, 'user_can_join', return_value=False):
            self.assertEqual(self.client.get(confirm).status_code, 200)

    @override_settings(STRIPE_CONFIG={'secret_key': 'sk_test_' + 'A' * 24, 'publishable_key': 'pk_test_' + 'A' * 24})
    def _pay_by_card(self):
        """The page shown after paying, with only the call to Stripe replaced."""
        iac = IndividualAccountingController(self.program, self.student)
        iac.ensure_required_transfers()
        with mock.patch('esp.program.modules.handlers.creditcardmodule_stripe.stripe.Charge.create') as charge:
            charge.return_value.id = 'ch_test'
            response = self.client.post('/learn/%s/charge_payment' % self.program.url, {
                'totalcost_cents': int(iac.amount_due() * 100), 'stripeToken': 'tok_visa', 'ponumber': iac.get_id()})
        charge.assert_called_once()
        self.assertContains(response, 'We have received your credit card payment')
        return response

    def test_the_payment_page_links_to_the_receipt_once_students_can_confirm(self):
        self._require('StudentClassRegModule', 'CreditCardModule_Stripe')
        self._sign_up_for_class()
        self._open_only('Student/All')
        classreg = self._pmo('StudentClassRegModule')
        classreg.start_date = datetime(2099, 11, 12)
        classreg.save()
        self.assertNotContains(self._pay_by_card(), '/confirmreg"')
        classreg.start_date = datetime(2000, 1, 1)
        classreg.save()
        self.assertContains(self._pay_by_card(), '/confirmreg"')
        with mock.patch.object(Program, 'user_can_join', return_value=False):
            self.assertNotContains(self._pay_by_card(), '/confirmreg"')
        StudentRegistration.objects.filter(user=self.student).delete()
        self.assertNotContains(self._pay_by_card(), '/confirmreg"')
        Record.objects.create(user=self.student, program=self.program, event=RecordType.objects.get(name='reg_confirmed'))
        self.assertContains(self._pay_by_card(), '/confirmreg"')

    def test_the_payment_page_links_to_the_receipt_for_students_registered_onsite(self):
        self._require('StudentClassRegModule')
        self._sign_up_for_class()
        self._open_only('Student/MainPage')
        self._open('Student/Classes', role=Group.objects.get(name='Student'), start_date=datetime(2099, 11, 12))
        self.assertNotContains(self._pay_by_card(), '/confirmreg"')
        self._register_onsite()
        self.assertContains(self._pay_by_card(), '/confirmreg"')

    def test_the_payment_page_shows_when_the_class_lottery_opens_while_its_date_is_looked_up(self):
        self.program.program_modules.add(ProgramModule.objects.get(handler='StudentRegTwoPhase'))
        self.program.getModules()
        self._sign_up_for_class()
        self._open_only('Student/All')
        lottery = next(m for m in self.program.getModules(tl='learn') if m.module.handler == 'StudentRegTwoPhase')
        self.assertIsNone(lottery.start_date)
        # Its only deadline was still to open when the state was read, but isn't any more
        with mock.patch.object(StudentRegTwoPhase, '_lottery_state', return_value='upcoming'):
            self.assertIsNone(lottery.opens_at(self.student))
            self._pay_by_card()

    def test_steps_whose_window_has_ended_dont_count_for_administrators(self):
        """Administrators' lists of open modules include the closed ones."""
        self._require('FinancialAidAppModule', 'StudentCustomFormModule')
        finaid = self._pmo('FinancialAidAppModule')
        finaid.seq = -1
        finaid.end_date = datetime(2000, 1, 1)
        finaid.save()
        progress = get_checklist_progress(self._checklist(self.admins[0]))
        self.assertEqual(progress['total'], 1)
        self.assertEqual(progress['next_step'].module.handler, 'StudentCustomFormModule')

    def test_the_checklist_names_required_steps_that_ended_before_they_were_done(self):
        self._require('StudentClassRegModule', 'StudentCustomFormModule')
        classreg = self._pmo('StudentClassRegModule')
        classreg.end_date = datetime(2000, 1, 1)
        classreg.save()
        url = '/learn/%s/studentreg' % self.program.url
        missed = 'Closed before you did them: Sign up for Classes.'
        all_done = 'All registration requirements are done.'
        StudentRegistration.objects.filter(user=self.student).delete()
        self.assertNotContains(self.client.get(url), missed)
        with mock.patch.object(StudentCustomFormModule, 'isCompleted', return_value=True):
            response = self.client.get(url)
            self.assertContains(response, missed)
            self.assertNotContains(response, all_done)
            self.program.sections()[0].preregister_student(self.student, overridefull=True)
            response = self.client.get(url)
            self.assertNotContains(response, missed)
            self.assertContains(response, all_done)

    def test_the_checklist_names_missed_steps_when_no_other_steps_are_required(self):
        self._require('StudentClassRegModule')
        classreg = self._pmo('StudentClassRegModule')
        classreg.end_date = datetime(2000, 1, 1)
        classreg.save()
        StudentRegistration.objects.filter(user=self.student).delete()
        self.assertEqual(get_checklist_progress(self._checklist())['total'], 0)
        response = self.client.get('/learn/%s/studentreg' % self.program.url)
        self.assertContains(response, 'Closed before you did them: Sign up for Classes.')
        self.assertNotContains(response, "The required steps that haven't closed are done.")
        self.assertNotContains(response, 'registration requirements done')

    def test_a_lunch_period_doesnt_count_as_signing_up_for_classes(self):
        self._require('StudentClassRegModule')
        lunch, _ = ClassCategories.objects.get_or_create(category='Lunch', symbol='L', is_lunch=True)
        lunch_section, section = self.program.sections()[:2]
        lunch_section.parent_class.category = lunch
        lunch_section.parent_class.save()
        self.assertNotEqual(lunch_section.parent_class, section.parent_class)
        lunch_section.preregister_student(self.student, overridefull=True)
        self.assertFalse(self._checklist()['completedAll'])
        section.preregister_student(self.student, overridefull=True)
        self.assertTrue(self._checklist()['completedAll'])


class ChecklistProgressTest(SimpleTestCase):
    """Unit tests for get_checklist_progress, which feeds the checklist's progress bar."""

    @staticmethod
    def _module(completed, required=True, step=True, schedule_state='open', after_gate=None):
        return mock.Mock(hide_in_checklist=False, schedule_state=schedule_state, gate_lifts=None, after_gate=after_gate,
                         **{'isCompleted.return_value': completed,
                            'isRequired.return_value': required,
                            'isStep.return_value': step})

    def test_counts_required_steps_and_records(self):
        todo = self._module(False)
        checklist = {
            'modules': [self._module(True), todo, self._module(False, required=False),
                        self._module(False, step=False)],
            'records': [{'isCompleted': True}, {'isCompleted': False}],
        }
        progress = get_checklist_progress(checklist)
        self.assertEqual((progress['done'], progress['total'], progress['percent']), (2, 4, 50))
        self.assertIs(progress['next_step'], todo)
        self.assertIsNone(progress['next_record'])

    def test_next_record_once_steps_are_done(self):
        record = {'isCompleted': False}
        progress = get_checklist_progress({'modules': [self._module(True)], 'records': [record]})
        self.assertIsNone(progress['next_step'])
        self.assertIs(progress['next_record'], record)

    def test_steps_after_a_lottery_holding_the_user_arent_done(self):
        """A step after a lottery still holding the user counts as not done, even if it records as done."""
        later = self._module(True, after_gate=mock.Mock())
        progress = get_checklist_progress({'modules': [self._module(True), later], 'records': []})
        self.assertEqual((progress['done'], progress['total']), (1, 2))
        self.assertIs(progress['next_step'], later)

    def test_records_only_without_checklist(self):
        """With the checklist off, only the other requirements are counted."""
        progress = get_checklist_progress({'modules': [self._module(False)], 'records': [{'isCompleted': True}]},
                                          include_steps=False)
        self.assertEqual((progress['done'], progress['total'], progress['percent']), (1, 1, 100))
        self.assertIsNone(progress['next_step'])
        self.assertIsNone(progress['next_record'])


class ChecklistOrderTest(SimpleTestCase):
    """The checklist lists modules in the order users meet them."""

    @staticmethod
    def _module(seq, required, completed=False):
        return mock.Mock(id=seq, seq=seq, gate_lifts=None, main_view=None,
                         **{'isRequired.return_value': required,
                            'isCompleted.return_value': completed,
                            'gate_status.return_value': 'passed' if completed else 'todo',
                            'has_ended.return_value': False,
                            'main_view_deadline_state.return_value': ('open', None),
                            'is_valid.return_value': True})

    def _order(self, forced):
        prog = mock.Mock()
        prog.studentclassregmoduleinfo.force_show_required_modules = forced
        prog.getModules.return_value = []
        modules = [self._module(4, False), self._module(20, True, completed=True),
                   self._module(0, True), self._module(35, False, completed=True)]
        with mock.patch('esp.program.modules.handlers.studentregcore.StudentRegCore.get_reg_records', return_value=[]):
            checklist = get_checklist_context(mock.Mock(), prog, 'learn', modules)
        return [m.seq for m in checklist['modules']]

    def test_required_modules_first_when_forced(self):
        self.assertEqual(self._order(forced=True), [0, 20, 4, 35])

    def test_seq_order_when_not_forced(self):
        """Finished modules aren't moved to the top."""
        self.assertEqual(self._order(forced=False), [0, 4, 20, 35])
