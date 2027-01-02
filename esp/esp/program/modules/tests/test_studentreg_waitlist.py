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
import os
from unittest.mock import MagicMock

from django.test import SimpleTestCase

from esp.program.modules.handlers.studentregcore import studentreg_reachable


def module_for(can_join, allow_waitlist):
    """A stand-in for the StudentRegCore module bound to a program."""
    module = MagicMock()
    module.program.user_can_join.return_value = can_join
    module.program.program_allow_waitlist = allow_waitlist
    return module


class StudentRegWaitlistTest(SimpleTestCase):
    """A full program that offers a waitlist must still reach the waitlist.

    Program.isFull() was removed in 2016, so the registration page's own check
    for a full program was always false and the waitlist was unreachable.  The
    page also carried @meets_cap, which sent a student on a full program to the
    "Program Full" page before the waitlist could be offered.
    """

    def test_a_student_who_can_join_always_reaches_the_page(self):
        module = module_for(can_join=True, allow_waitlist=False)

        self.assertTrue(studentreg_reachable(module, MagicMock()))

    def test_a_full_program_without_a_waitlist_keeps_the_program_full_page(self):
        module = module_for(can_join=False, allow_waitlist=False)

        self.assertFalse(studentreg_reachable(module, MagicMock()))

    def test_a_full_program_with_a_waitlist_still_reaches_the_page(self):
        module = module_for(can_join=False, allow_waitlist=True)

        self.assertTrue(studentreg_reachable(module, MagicMock()))

    def test_the_page_checks_the_capacity_flag_the_view_passes(self):
        # The template used to test program.isFull, a method removed in 2016,
        # so the waitlist button and both "This program is now full!" messages
        # never rendered.  Guard against reintroducing that dead check.
        here = os.path.dirname(os.path.abspath(__file__))
        path = os.path.join(
            here, '..', '..', '..', '..',
            'templates', 'program', 'modules', 'studentregcore', 'mainpage.html',
        )
        with open(path, encoding='utf-8') as template:
            source = template.read()

        self.assertNotIn('program.isFull', source)
        self.assertIn('program_full', source)
