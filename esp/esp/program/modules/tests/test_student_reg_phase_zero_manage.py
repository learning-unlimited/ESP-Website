__author__    = "Individual contributors (see AUTHORS file)"
__date__      = "$DATE$"
__rev__       = "$REV$"
__license__   = "AGPL v.3"
__copyright__ = """
This file is part of the ESP Web Site
Copyright (c) 2013 by the individual contributors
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

from esp.program.modules.base import ProgramModule, ProgramModuleObj
from esp.program.tests import ProgramFrameworkTest
from esp.program.models import PhaseZeroRecord, RegistrationProfile
from esp.users.models import ESPUser, PersistentQueryFilter, StudentInfo
from esp.tagdict.models import Tag
from django.contrib.auth.models import Group
from django.db.models import Q
from django.test import RequestFactory
from unittest.mock import patch
from esp.users.models import Permission


class StudentRegPhaseZeroManageTest(ProgramFrameworkTest):
    def setUp(self, *args, **kwargs):
        kwargs.update({
            'num_students': 20,
        })
        super().setUp(*args, **kwargs)

        # Get the module
        pm = ProgramModule.objects.get(handler='StudentRegPhaseZeroManage')
        self.moduleobj = ProgramModuleObj.getFromProgModule(self.program, pm)

        # Set up student profiles with grades
        self.add_student_profiles()

    def add_student_profiles(self):
        schoolyear = ESPUser.program_schoolyear(self.program)
        for i, student in enumerate(self.students):
            grade = 7 + (i % 6)  # grades 7 to 12
            yog = schoolyear + 12 - grade
            student_info, created = StudentInfo.objects.get_or_create(user=student, defaults={'graduation_year': yog})
            student_info.graduation_year = yog
            student_info.save()
            RegistrationProfile.objects.get_or_create(user=student, program=self.program, defaults={'student_info': student_info})

    def test_default_lottery_success(self):
        # Set grade caps
        Tag.setTag('program_size_by_grade', target=self.program, value='{"7-8": 2, "9-10": 2, "11-12": 2}')

        # Create PhaseZeroRecord for some students
        for i in range(10):
            rec = PhaseZeroRecord(program=self.program)
            rec.save()
            rec.user.add(self.students[i])

        # Run lottery in default mode
        post = {'mode': 'default', 'perms': 'on'}
        messages = self.moduleobj.lottery(self.program, str(self.program) + " Winner", post)

        # Check success
        self.assertEqual(len(messages['error']), 0)
        self.assertIn("The student lottery has been run successfully", messages['success'])

        # Check group created
        winners_group = Group.objects.get(name=str(self.program) + " Winner")
        self.assertTrue(winners_group.user_set.exists())

        # Check permissions
        perms = Permission.objects.filter(role=winners_group, program=self.program)
        self.assertTrue(perms.filter(permission_type='OverridePhaseZero').exists())
        self.assertTrue(perms.filter(permission_type='Student/MainPage').exists())
        self.assertTrue(perms.filter(permission_type='Student/All').exists())

        # Check tag
        self.assertTrue(Tag.getBooleanTag('student_lottery_run', self.program))

    def test_lottery_without_opening_all_deadlines(self):
        """Without "perms", winners get past the lottery and onto the main page, but not Student/All."""
        Tag.setTag('program_size_by_grade', target=self.program, value='{"7-12": 20}')
        rec = PhaseZeroRecord(program=self.program)
        rec.save()
        rec.user.add(self.students[0])

        messages = self.moduleobj.lottery(self.program, str(self.program) + " Winner", {'mode': 'default'})

        self.assertEqual(len(messages['error']), 0)
        perms = Permission.objects.filter(role__name=str(self.program) + " Winner", program=self.program)
        self.assertEqual(set(perms.values_list('permission_type', flat=True)), {'OverridePhaseZero', 'Student/MainPage'})
        self.assertTrue(Permission.user_has_perm(self.students[0], 'Student/MainPage', self.program))

    def test_winners_main_page_deadline_isnt_opened_to_everyone(self):
        """The winners' Student/MainPage stays theirs, even though the main page lets users of the wrong type
        through on a user-type deadline."""
        scrmi = self.program.studentclassregmoduleinfo
        scrmi.force_show_required_modules = False
        scrmi.save()
        Permission.objects.filter(program=self.program, role__name='Student',
                                  permission_type__in=['Student/All', 'Student/MainPage']).delete()
        Tag.setTag('program_size_by_grade', target=self.program, value='{"7-12": 20}')
        rec = PhaseZeroRecord(program=self.program)
        rec.save()
        rec.user.add(self.students[0])
        self.moduleobj.lottery(self.program, str(self.program) + " Winner", {'mode': 'default'})
        studentreg = '/learn/%s/studentreg' % self.program.getUrlBase()

        self.assertTrue(self.client.login(username=self.students[1].username, password='password'))
        self.assertContains(self.client.get(studentreg), 'Registration Closed')
        self.assertTrue(self.client.login(username=self.students[0].username, password='password'))
        self.assertNotContains(self.client.get(studentreg), 'Registration Closed')

    def test_filter_deadline_isnt_opened_to_everyone(self):
        """A deadline granted to a user filter stays with the filter's members."""
        scrmi = self.program.studentclassregmoduleinfo
        scrmi.force_show_required_modules = False
        scrmi.save()
        Permission.objects.filter(program=self.program, role__name='Student',
                                  permission_type__in=['Student/All', 'Student/MainPage']).delete()
        pqf = PersistentQueryFilter.getFilterFromQ(Q(id=self.students[0].id), ESPUser)
        Permission.objects.create(permission_type='Student/MainPage', program=self.program, user_filter=pqf)
        studentreg = '/learn/%s/studentreg' % self.program.getUrlBase()

        self.assertTrue(self.client.login(username=self.students[1].username, password='password'))
        self.assertContains(self.client.get(studentreg), 'Registration Closed')
        self.assertTrue(self.client.login(username=self.students[0].username, password='password'))
        self.assertNotContains(self.client.get(studentreg), 'Registration Closed')

    def test_lottery_and_undo_use_the_programs_winners_group(self):
        """A posted role name can't pick the winners group, so Undo removes everything the lottery granted."""
        Tag.setTag('program_size_by_grade', target=self.program, value='{"7-12": 20}')
        rec = PhaseZeroRecord(program=self.program)
        rec.save()
        rec.user.add(self.students[0])
        other = Group.objects.create(name='Another group')
        url = '/manage/%s/phasezero' % self.program.getUrlBase()
        self.client.force_login(self.admins[0])

        self.client.post(url, {'mode': 'default', 'confirm': 'on', 'rolename': other.name})
        self.assertFalse(other.user_set.exists())
        self.assertFalse(Permission.objects.filter(role=other).exists())
        self.assertTrue(self.students[0].groups.filter(name=str(self.program) + " Winner").exists())
        self.assertTrue(Permission.user_has_perm(self.students[0], 'OverridePhaseZero', self.program))

        self.client.post(url, {'mode': 'undo', 'confirm': 'on'})
        self.assertFalse(Permission.objects.filter(program=self.program, permission_type='OverridePhaseZero').exists())
        self.assertFalse(Permission.objects.filter(program=self.program, permission_type='Student/MainPage',
                                                   role__isnull=False).exclude(role__name='Student').exists())

    def test_failed_lottery_leaves_nothing_behind(self):
        Tag.setTag('program_size_by_grade', target=self.program, value='{"7-12": 20}')
        rec = PhaseZeroRecord(program=self.program)
        rec.save()
        rec.user.add(self.students[0])
        with patch('esp.program.modules.handlers.studentregphasezeromanage.Tag.setTag', side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                self.moduleobj.lottery(self.program, str(self.program) + " Winner", {'mode': 'default'})
        self.assertFalse(Permission.objects.filter(program=self.program, role__name=str(self.program) + " Winner").exists())
        self.assertFalse(self.students[0].groups.filter(name=str(self.program) + " Winner").exists())

    def test_lottery_doesnt_run_twice(self):
        Tag.setTag('program_size_by_grade', target=self.program, value='{"7-12": 20}')
        rec = PhaseZeroRecord(program=self.program)
        rec.save()
        rec.user.add(self.students[0])
        role = str(self.program) + " Winner"
        self.moduleobj.lottery(self.program, role, {'mode': 'default'})
        perms = Permission.objects.filter(program=self.program, role__name=role).count()
        messages = self.moduleobj.lottery(self.program, role, {'mode': 'default'})
        self.assertIn("The student lottery has already been run", messages['error'])
        self.assertEqual(Permission.objects.filter(program=self.program, role__name=role).count(), perms)

    def test_lottery_run_tag_isnt_left_stale_in_the_cache(self):
        """A request that reads the tag while the lottery's transaction is still open caches "not run"; committing
        clears that, so the page offers Undo."""
        Tag.setTag('program_size_by_grade', target=self.program, value='{"7-12": 20}')
        rec = PhaseZeroRecord(program=self.program)
        rec.save()
        rec.user.add(self.students[0])
        run_tag = Tag.objects.filter(key='student_lottery_run', object_id=self.program.id)
        with self.captureOnCommitCallbacks() as callbacks:
            self.moduleobj.lottery(self.program, str(self.program) + " Winner", {'mode': 'default'})
            # update() skips the save signals, so this caches the value another request would have seen before commit
            run_tag.update(value='False')
            self.assertFalse(Tag.getBooleanTag('student_lottery_run', self.program))
            run_tag.update(value='True')
        for callback in callbacks:
            callback()
        self.assertTrue(Tag.getBooleanTag('student_lottery_run', self.program))

    def test_undo_works_even_with_a_stale_cached_run_tag(self):
        """The management page reads whether the lottery has run from the database, so a stale cached "not run"
        doesn't hide Undo or block it."""
        Tag.setTag('program_size_by_grade', target=self.program, value='{"7-12": 20}')
        rec = PhaseZeroRecord(program=self.program)
        rec.save()
        rec.user.add(self.students[0])
        url = '/manage/%s/phasezero' % self.program.getUrlBase()
        self.client.force_login(self.admins[0])
        self.client.post(url, {'mode': 'default', 'confirm': 'on'})
        # update() skips the save signals, so this leaves "not run" cached while the database says it has run
        run_tag = Tag.objects.filter(key='student_lottery_run', object_id=self.program.id)
        run_tag.update(value='False')
        self.assertFalse(Tag.getBooleanTag('student_lottery_run', self.program))
        run_tag.update(value='True')

        self.assertTrue(self.client.get(url).context['lottery_run'])
        self.client.post(url, {'mode': 'undo', 'confirm': 'on'})
        self.assertFalse(Permission.objects.filter(program=self.program, permission_type='OverridePhaseZero').exists())

    def test_opening_all_deadlines_starts_unchecked(self):
        self.assertTrue(self.client.login(username=self.admins[0].username, password='password'))
        response = self.client.get('/manage/%s/phasezero' % self.program.getUrlBase())
        for checkbox in ('perms_default_checkbox', 'perms_manual_checkbox'):
            self.assertContains(response, '<input type="checkbox" name="perms" id="%s">' % checkbox)

    def test_default_lottery_missing_grade_caps(self):
        # No grade caps set
        # Create PhaseZeroRecord
        rec = PhaseZeroRecord(program=self.program)
        rec.save()
        rec.user.add(self.students[0])

        post = {'mode': 'default'}
        messages = self.moduleobj.lottery(self.program, str(self.program) + " Winner", post)

        self.assertIn("program_size_by_grade", messages['error'][0])
        self.assertIn("is not set", messages['error'][0])

    def test_manual_lottery_valid_usernames(self):
        # Create PhaseZeroRecord
        rec = PhaseZeroRecord(program=self.program)
        rec.save()
        rec.user.add(self.students[0])

        post = {'mode': 'manual', 'usernames': self.students[0].username, 'perms': 'on'}
        messages = self.moduleobj.lottery(self.program, str(self.program) + " Winner", post)

        self.assertEqual(len(messages['error']), 0)
        self.assertIn("The student lottery has been run successfully", messages['success'])

        # Check group
        winners_group = Group.objects.get(name=str(self.program) + " Winner")
        self.assertIn(self.students[0], winners_group.user_set.all())

    def test_manual_lottery_invalid_username(self):
        post = {'mode': 'manual', 'usernames': 'invaliduser'}
        messages = self.moduleobj.lottery(self.program, str(self.program) + " Winner", post)

        self.assertIn("Could not find a user with username invaliduser", messages['error'][0])

    def test_manual_lottery_non_student(self):
        # Make a teacher
        teacher = self.teachers[0]
        post = {'mode': 'manual', 'usernames': teacher.username}
        messages = self.moduleobj.lottery(self.program, str(self.program) + " Winner", post)

        self.assertIn(teacher.username + " is not a student", messages['error'][0])

    def test_manual_lottery_not_in_lottery(self):
        student = self.students[0]
        post = {'mode': 'manual', 'usernames': student.username}
        messages = self.moduleobj.lottery(self.program, str(self.program) + " Winner", post)

        self.assertIn(student.username + " is not in the lottery", messages['error'][0])

    def test_unsupported_mode(self):
        post = {'mode': 'invalid'}
        messages = self.moduleobj.lottery(self.program, str(self.program) + " Winner", post)

        self.assertIn("Lottery mode invalid is not supported", messages['error'][0])

    def test_lottery_statistics_percentages(self):
        """Test that Manage Program Lottery calculates % Accepted correctly."""

        # Set up an invalid grade student (grade outside program grade range)
        invalid_student = self.students[19]
        StudentInfo.objects.filter(user=invalid_student).update(graduation_year=None)

        entrants = [
            self.students[0], self.students[6],
            self.students[1], self.students[7], self.students[13],
            self.students[2], self.students[8], self.students[14],
            self.students[3], self.students[9],
            self.students[4], self.students[10],
            invalid_student,
        ]
        for student in entrants:
            rec = PhaseZeroRecord.objects.create(program=self.program)
            rec.user.add(student)

        # Set lottery as run
        Tag.setTag('student_lottery_run', target=self.program, value='True')

        # Add winners to winner group:
        # Grade 7: 1 accepted out of 2 (50.0%)
        # Grade 8: 1 accepted out of 3 (33.3%)
        # Grade 9: 2 accepted out of 3 (66.7%)
        # Grade 10: 0 accepted out of 2 (0.0%)
        # Grade 11: 2 accepted out of 2 (100.0%)
        # Grade 12: 0 in lottery ("NA")
        # Invalid Grade: 1 accepted out of 1 (100.0%)
        winners = [
            self.students[0],
            self.students[1],
            self.students[2], self.students[8],
            self.students[4], self.students[10],
            invalid_student,
        ]
        winners_group, _ = Group.objects.get_or_create(name=str(self.program) + " Winner")
        winners_group.user_set.add(*winners)

        # Login admin and access the page
        self.client.force_login(self.admins[0])
        response = self.client.get(f'/manage/{self.program.getUrlBase()}/phasezero')
        self.assertEqual(response.status_code, 200)

        stats = response.context['stats']

        # Grade 7: 1 / 2 -> 50.0
        self.assertEqual(stats[7]['in_lottery'], 2)
        self.assertEqual(stats[7]['num_accepted'], 1)
        self.assertEqual(stats[7]['per_accepted'], 50.0)

        # Grade 8: 1 / 3 -> 33.3
        self.assertEqual(stats[8]['in_lottery'], 3)
        self.assertEqual(stats[8]['num_accepted'], 1)
        self.assertEqual(stats[8]['per_accepted'], 33.3)

        # Grade 9: 2 / 3 -> 66.7
        self.assertEqual(stats[9]['in_lottery'], 3)
        self.assertEqual(stats[9]['num_accepted'], 2)
        self.assertEqual(stats[9]['per_accepted'], 66.7)

        # Grade 10: 0 / 2 -> 0.0
        self.assertEqual(stats[10]['in_lottery'], 2)
        self.assertEqual(stats[10]['num_accepted'], 0)
        self.assertEqual(stats[10]['per_accepted'], 0.0)

        # Grade 11: 2 / 2 -> 100.0
        self.assertEqual(stats[11]['in_lottery'], 2)
        self.assertEqual(stats[11]['num_accepted'], 2)
        self.assertEqual(stats[11]['per_accepted'], 100.0)

        # Grade 12: 0 / 0 -> "NA"
        self.assertEqual(stats[12]['in_lottery'], 0)
        self.assertEqual(stats[12]['per_accepted'], 'NA')

        # Invalid Grade: 1 / 1 -> 100.0
        self.assertEqual(stats['Invalid Grade']['in_lottery'], 1)
        self.assertEqual(stats['Invalid Grade']['num_accepted'], 1)
        self.assertEqual(stats['Invalid Grade']['per_accepted'], 100.0)

    def test_add_to_existing_group_moves_student_message(self):
        student1 = self.students[0]
        student2 = self.students[1]
        rec1 = PhaseZeroRecord.objects.create(program=self.program)
        rec1.user.add(student1)
        rec2 = PhaseZeroRecord.objects.create(program=self.program)
        rec2.user.add(student2)

        request = RequestFactory().post('/', {
            'mode': 'addtoexisting',
            'student_selected2': str(student1.id),
            'student_selected3': str(student2.id),
        })
        request.user = self.admins[0]
        request.session = {}
        response = self.moduleobj.phasezero(request, 'manage', 'one', 'two', None, None, self.program)
        self.assertEqual(response.status_code, 200)
        self.assertIn('has been moved to a different lottery group.', response.context_data['success'])

    def test_add_to_existing_group_adds_new_student_message(self):
        student1 = self.students[0]
        student2 = self.students[1]
        rec2 = PhaseZeroRecord.objects.create(program=self.program)
        rec2.user.add(student2)

        request = RequestFactory().post('/', {
            'mode': 'addtoexisting',
            'student_selected2': str(student1.id),
            'student_selected3': str(student2.id),
        })
        request.user = self.admins[0]
        request.session = {}
        response = self.moduleobj.phasezero(request, 'manage', 'one', 'two', None, None, self.program)
        self.assertEqual(response.status_code, 200)
        self.assertIn('has been added to the lottery group.', response.context_data['success'])
