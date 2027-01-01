__author__    = "Individual contributors (see AUTHORS file)"
__license__   = "AGPL v.3"
__copyright__ = """
This file is part of the ESP Web Site
Copyright (c) 2026 by the individual contributors
  (see AUTHORS file)

The ESP Web Site is free software; you can redistribute it and/or
modify it under the terms of the GNU Affero General Public License
as published by the Free Software Foundation; either version 3
of the License, or (at your option) any later version.

This program is distributed in the hope that it will be useful,
but WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
GNU Affero General Public License for more details.

You should have received a copy of the GNU Affero General Public License
along with this program; if not, write to the Free Software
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
from esp.program.modules.base import ProgramModule, ProgramModuleObj
from esp.program.tests import ProgramFrameworkTest
from esp.users.models import Record


class StudentRegWaitlistTest(ProgramFrameworkTest):
    """Students who can't join a full program can reach its waitlist, whichever page the cap stops them on."""

    def setUp(self):
        super().setUp(
            num_students=2, num_teachers=1, classes_per_teacher=1,
            sections_per_class=1, num_timeslots=1, room_capacity=30,
            modules=ProgramModule.objects.filter(handler__in=[
                'StudentRegCore', 'StudentClassRegModule', 'StudentLunchSelection', 'StudentRegPhaseZero']))
        self.add_user_profiles()
        self.schedule_randomly()
        self.program.program_size_max = 1
        self.program.program_allow_waitlist = True
        self.program.save()

        # The first student takes the program's only spot
        self.enrolled, self.blocked = self.students
        self.program.sections()[0].preregister_student(self.enrolled)
        self.assertFalse(self.program.user_can_join(self.blocked))

        self.set_required('StudentLunchSelection', False)
        self.set_required('StudentRegPhaseZero', False)
        self.studentreg_url = '/learn/%s/studentreg' % self.program.getUrlBase()
        self.waitlist_url = '/learn/%s/waitlist_subscribe' % self.program.getUrlBase()
        self.login(self.blocked)

    def login(self, user):
        self.assertTrue(self.client.login(username=user.username, password='password'))

    def set_required(self, handler, required):
        module = ProgramModuleObj.objects.get(program=self.program, module__handler=handler)
        module.required = required
        module.save()

    def waitlist_records(self):
        return Record.objects.filter(user=self.blocked, program=self.program, event__name='waitlist')

    def assertOffersWaitlist(self, response):
        self.assertContains(response, 'action="%s"' % self.waitlist_url)
        self.assertContains(response, 'Join Waiting List')

    def assertNoWaitlistOffer(self, response):
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'waitlist_subscribe')

    def test_full_program_offers_waitlist(self):
        response = self.client.get(self.studentreg_url)
        self.assertTemplateUsed(response, 'errors/program/program_full.html')
        self.assertOffersWaitlist(response)
        self.assertContains(response, 'csrfmiddlewaretoken')

    def test_offered_with_priority_registration(self):
        scrmi = self.program.studentclassregmoduleinfo
        scrmi.use_priority = True
        scrmi.save()
        self.assertOffersWaitlist(self.client.get(self.studentreg_url))

    def test_offered_and_joinable_from_a_required_step(self):
        # Lunch selection checks the program cap itself
        self.set_required('StudentLunchSelection', True)
        self.assertOffersWaitlist(self.client.get(self.studentreg_url))

        response = self.client.post(self.waitlist_url)
        self.assertTemplateUsed(response, 'program/modules/studentregcore/waitlist.html')
        self.assertEqual(self.waitlist_records().count(), 1)

    def test_student_lottery_comes_before_the_waitlist(self):
        self.set_required('StudentRegPhaseZero', True)
        response = self.client.post(self.waitlist_url)
        self.assertTemplateNotUsed(response, 'program/modules/studentregcore/waitlist.html')
        self.assertFalse(self.waitlist_records().exists())

    def test_waitlisted_student_is_told_so(self):
        self.client.post(self.waitlist_url)
        response = self.client.get(self.studentreg_url)
        self.assertNoWaitlistOffer(response)
        self.assertContains(response, 'You are on the waitlist')

    def test_no_waitlist(self):
        self.program.program_allow_waitlist = False
        self.program.save()

        response = self.client.get(self.studentreg_url)
        self.assertTemplateUsed(response, 'errors/program/program_full.html')
        self.assertNoWaitlistOffer(response)

        self.assertRedirects(self.client.post(self.waitlist_url), self.studentreg_url)
        self.assertFalse(self.waitlist_records().exists())

    def test_enrolled_student_still_gets_main_page(self):
        self.login(self.enrolled)
        response = self.client.get(self.studentreg_url)
        self.assertTemplateUsed(response, 'program/modules/studentregcore/mainpage.html')
        self.assertNoWaitlistOffer(response)
