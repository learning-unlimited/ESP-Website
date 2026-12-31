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
from unittest.mock import patch

from esp.program.models import Program
from esp.program.modules.tests.support.mixins import ModuleHandlerTestMixin
from esp.program.tests import ProgramFrameworkTest


class StudentRegWaitlistTest(ModuleHandlerTestMixin, ProgramFrameworkTest):
    """A full program that offers a waitlist must still reach the waitlist.

    Program.isFull() was removed in 2016, so the registration page's own check
    for a full program was always false and the waitlist was unreachable.  The
    page also carried @meets_cap, which sent a student on a full program to the
    "Program Full" page before the waitlist could be offered.
    """

    def setUp(self, *args, **kwargs):
        super().setUp(*args, **kwargs)
        self.login_as('student')
        self.program.program_allow_waitlist = False
        self.program.save()

    def get_studentreg(self):
        return self.client.get(self.get_module_url('learn', 'studentreg'))

    def test_full_program_without_a_waitlist_shows_the_program_full_page(self):
        with patch.object(Program, 'user_can_join', return_value=False):
            response = self.get_studentreg()

        self.assertTemplateUsed(response, 'errors/program/program_full.html')

    def test_full_program_with_a_waitlist_offers_the_waitlist(self):
        self.program.program_allow_waitlist = True
        self.program.save()

        with patch.object(Program, 'user_can_join', return_value=False):
            response = self.get_studentreg()

        self.assertEqual(response.status_code, 200)
        self.assertTemplateNotUsed(response, 'errors/program/program_full.html')
        # The page has to say the program is full and offer the waitlist
        # instead of the "you can no longer register" message.
        self.assertContains(response, 'Click below to add yourself to the waitlist')
        self.assertNotContains(response, 'You can no longer register for it')
