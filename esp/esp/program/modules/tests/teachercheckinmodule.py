__author__    = "Individual contributors (see AUTHORS file)"
__date__      = "$DATE$"
__rev__       = "$REV$"
__license__   = "AGPL v.3"
__copyright__ = """
This file is part of the ESP Web Site
Copyright (c) 2014 by the individual contributors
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

import datetime
import phonenumbers

from esp.cal.models import Event, EventType
from esp.program.controllers.classreg import ClassCreationController
from esp.program.modules.base import ProgramModule, ProgramModuleObj
from esp.program.tests import ProgramFrameworkTest
from esp.users.models import ESPUser, Record

class TeacherCheckinModuleTest(ProgramFrameworkTest):

    def setUp(self, *args, **kwargs):
        super().setUp(*args, **kwargs)
        self.add_user_profiles()
        self.schedule_randomly() # only scheduled classes used in module
        self.ccc      = ClassCreationController(self.program)
        pm            = ProgramModule.objects.get(handler='TeacherCheckinModule')
        self.module   = ProgramModuleObj.getFromProgModule(self.program, pm)
        self.now      = self.settings['start_time']
        self.past     = datetime.datetime(1970, 1, 1)
        self.future   = datetime.datetime.max
        self.admin    = self.admins[0]
        self.teacher  = self.teachers[0]
        self.cls      = self.teacher.getTaughtClasses()[0]
        self.event    = 'teacher_checked_in'
        self.teacher2 = ESPUser.objects.create(username='CheckinTeacher2')
        self.teacher2.makeRole("Teacher")

    def tearDown(self):
        Record.objects.filter(program=self.program, event__name=self.event).delete()
        super().tearDown()

    def addCoteacher(self, cls, coteacher):
        self.ccc.associate_teacher_with_class(cls, coteacher)

    # Aliases so full set of args don't need to be typed each time.
    # 'when' defaults to self.now (the datetime of the program), and
    # 'teacher' defaults to self.teacher.

    def isCheckedIn(self, when=None, teacher=None):
        if when is None:
            when = self.now
        if teacher is None:
            teacher = self.teacher
        return Record.user_completed(teacher, self.event, self.program,
                                     when, only_today=True)

    def checkIn(self, when=None, teacher=None):
        if when is None:
            when = self.now
        if teacher is None:
            teacher = self.teacher
        return self.module.checkIn(teacher, self.program, when)

    def undoCheckIn(self, when=None, teacher=None):
        if when is None:
            when = self.now
        if teacher is None:
            teacher = self.teacher
        return self.module.undoCheckIn(teacher, self.program, when)

    def addTimeslot(self, start, short_description):
        """Add a class time block to the program, so that its date becomes
        one of the program's dates."""
        event_type = EventType.get_from_desc('Class Time Block')
        event, _ = Event.objects.get_or_create(
            program=self.program,
            event_type=event_type,
            start=start,
            end=start + datetime.timedelta(minutes=50),
            short_description=short_description,
            description=start.strftime("%H:%M %m/%d/%Y"),
        )
        return event

    def missingTeachersPage(self, **params):
        """GET the missingteachers page as an admin."""
        self.assertTrue(self.client.login(username=self.admin.username, password='password'),
                        "Couldn't log in as admin %s" % self.admin.username)
        response = self.client.get('%smissingteachers' % self.program.get_onsite_url(), params)
        self.assertEqual(response.status_code, 200)
        return response

    # End aliases.

    def test_checkIn(self):
        """Run tests for checkIn() and undoCheckIn()."""

        # Test that calling checkIn() works, and
        # that calling it again does nothing.
        self.assertFalse(self.isCheckedIn())
        self.assertIn('is checked in until', self.checkIn())
        self.assertTrue(self.isCheckedIn())
        self.assertIn('has already been checked in until', self.checkIn())
        self.assertTrue(self.isCheckedIn())

        # Test that checking in the teacher in the present has no effect on
        # check-in status in the past or future, and that checking in the
        # teacher in the future has no effect on check-in status in the
        # present or past.
        self.assertFalse(self.isCheckedIn(self.past))
        self.assertFalse(self.isCheckedIn(self.future))
        self.assertIn('is checked in until', self.checkIn(self.future))
        self.assertTrue(self.isCheckedIn())
        self.assertTrue(self.isCheckedIn(self.future))
        self.assertFalse(self.isCheckedIn(self.past))

        # Test that undoing check-in in the future has no effect on check-in
        # status in the present or past.
        self.assertIn('is no longer checked in.', self.undoCheckIn(self.future))
        self.assertFalse(self.isCheckedIn(self.future))
        self.assertTrue(self.isCheckedIn())
        self.assertFalse(self.isCheckedIn(self.past))

        # Test that calling undoCheckIn() works, and
        # that calling it again does nothing.
        self.assertIn('is no longer checked in.', self.undoCheckIn())
        self.assertFalse(self.isCheckedIn())
        self.assertIn('was not checked in for', self.undoCheckIn())
        self.assertFalse(self.isCheckedIn())

        # Test that you can't successfully call checkIn() or undoCheckIn()
        # for a user who is not teaching a class for the program.
        self.assertIn('is not a teacher',
                      self.checkIn(teacher=self.teacher2))
        self.assertIn('was not checked in for',
                      self.undoCheckIn(teacher=self.teacher2))

    def test_phone_numbers_on_checkin_page(self):
        self.assertTrue(self.client.login(username=self.admin.username, password='password'), "Couldn't log in as admin %s" % self.admin.username)
        response = self.client.get('%smissingteachers' % self.program.get_onsite_url())
        phone = phonenumbers.format_number(self.teacher.getLastProfile().contact_user.phone_cell, phonenumbers.PhoneNumberFormat.NATIONAL)
        self.assertIn(phone, str(response.content, encoding='UTF-8'))

    def test_missingteachers_when_defaults_to_viewed_date(self):
        """Viewing missingteachers for a day other than today should report
        check-in status as of that day."""
        program_date = self.settings['start_time'].date()
        self.assertNotEqual(program_date, datetime.date.today(),
                            'The test program is expected not to run today')

        #   The teacher checked in on the program date (but not today).
        self.checkIn(when=self.settings['start_time'])

        response = self.missingTeachersPage(date=program_date.strftime('%m/%d/%Y'))

        #   'when' defaults to the end of the day being viewed...
        self.assertEqual(response.context['when'],
                         datetime.datetime.combine(program_date, datetime.time(23, 59)))
        #   ...so the teacher counts as having arrived, which would not be the
        #   case if 'when' had defaulted to the current date and time.
        self.assertIn(self.teacher.id, response.context['arrived'])

        #   The default is not echoed into the links on the page: carrying it
        #   over to another day's page would show that page as of this day.
        self.assertIsNone(response.context.get('url_when'))
        content = str(response.content, encoding='UTF-8')
        self.assertNotIn('?when=', content)
        self.assertNotIn('&when=', content)
        #   The page does say which point in time it is reporting.
        self.assertIn('as of', content)

    def test_missingteachers_when_not_defaulted_for_today(self):
        """Viewing missingteachers for today should leave 'when' unset, so that
        check-in status is live and the check-in buttons stay enabled."""
        today = datetime.date.today()
        self.addTimeslot(datetime.datetime.combine(today, datetime.time(9, 0)), 'Today Slot')
        self.assertIn(today, self.program.dates())

        response = self.missingTeachersPage(date=today.strftime('%m/%d/%Y'))

        self.assertIsNone(response.context.get('when'))
        self.assertIsNone(response.context.get('url_when'))
        #   With no 'when', the page reports the present rather than a fixed
        #   point in time (and so leaves the check-in buttons enabled).
        self.assertNotIn('as of', str(response.content, encoding='UTF-8'))

    def test_missingteachers_explicit_when_is_used_and_preserved(self):
        """An explicitly requested 'when' overrides the default and is echoed
        back into the links on the page."""
        checkin_time = self.settings['start_time']
        self.checkIn(when=checkin_time)

        for offset, arrived in ((datetime.timedelta(hours=1), True),
                                (datetime.timedelta(hours=-1), False)):
            when = checkin_time + offset
            with self.subTest(when=when):
                response = self.missingTeachersPage(
                    date=when.strftime('%m/%d/%Y'), when=when.strftime('%m/%d/%Y %H:%M'))
                self.assertEqual(response.context['when'], when)
                self.assertEqual(response.context['url_when'], when.strftime('%m/%d/%Y %H:%M'))
                self.assertEqual(self.teacher.id in response.context['arrived'], arrived)

    def test_previously_checked_in_returned(self):
        """Teachers checked in on the previous program day appear in
        previously_checked_in (and not those already checked in today)."""
        # Create a second day of timeslots so prog.dates() returns two dates.
        day2_start = self.settings['start_time'] + datetime.timedelta(days=1)
        self.addTimeslot(day2_start, 'Day2 Slot')

        day1 = self.settings['start_time'].date()
        day2 = day2_start.date()
        self.assertIn(day1, self.program.dates())
        self.assertIn(day2, self.program.dates())

        # Check in the teacher on day 1.
        self.checkIn(when=self.settings['start_time'])
        self.assertTrue(self.isCheckedIn(when=self.settings['start_time']))

        # Query getMissingTeachers for day 2 (teacher has NOT checked in on
        # day 2, but did check in on day 1).
        when_day2 = datetime.datetime.combine(day2, self.settings['start_time'].time())
        _sections, _arrived, prev = self.module.getMissingTeachers(
            self.program, date=day2, when=when_day2)
        self.assertIn(self.teacher.id, prev)

        # Now check in the teacher on day 2 as well — they should no longer
        # appear in previously_checked_in.
        self.checkIn(when=when_day2)
        _sections, _arrived, prev = self.module.getMissingTeachers(
            self.program, date=day2, when=when_day2)
        self.assertNotIn(self.teacher.id, prev)

    def test_previously_checked_in_empty_on_first_day(self):
        """On the first program day, previously_checked_in should be empty."""
        _sections, _arrived, prev = self.module.getMissingTeachers(
            self.program, date=self.settings['start_time'].date(), when=self.now)
        self.assertEqual(prev, set())

    def test_missingteachers_ignores_invalid_date(self):
        """A malformed date, or one the program doesn't run on, falls back to
        showing all days instead of crashing."""
        for bad_date in ('invalid', '2026-10-31', '13/45/2026', '12/25/1999'):
            with self.subTest(date=bad_date):
                response = self.missingTeachersPage(date=bad_date)
                self.assertIsNone(response.context['date'])
                self.assertIsNone(response.context['previous'])
                self.assertIsNone(response.context['next'])
                self.assertIsNone(response.context.get('when'))
                self.assertEqual(response.context['ignored_date'], bad_date)
                self.assertContains(response, 'is not a date of this program')

    def test_missingteachers_start(self):
        """A program time slot is accepted as 'start'; any other event id is a
        404."""
        times = self.program.getTimeSlotList()
        response = self.missingTeachersPage(start=times[0].id)
        self.assertEqual(response.context['start_time'].id, times[0].id)
        self.assertEqual(response.context['date'], times[0].start.date())
        self.assertIsNone(response.context['ignored_date'])

        #   A program event that isn't a class time slot, starting at the same
        #   time as one (Event equality only compares start times).
        other = Event.objects.create(
            program=self.program,
            event_type=EventType.get_from_desc('Teacher Training'),
            start=times[0].start,
            end=times[0].end,
            short_description='Not a class slot',
            description='Not a class slot',
        )
        for bad_start in ('abc', '999999', other.id):
            with self.subTest(start=bad_start):
                response = self.client.get('%smissingteachers' % self.program.get_onsite_url(),
                                           {'start': bad_start})
                self.assertEqual(response.status_code, 404)
