"""
Tests for the lottery gates in the required-module flow: the student lottery
(phase zero) holds students until they are selected, and the class lottery
(two-phase) holds them until it closes, and the registration checklist says so.
"""

from datetime import datetime, timedelta
from unittest.mock import patch

import numpy
from django.contrib.auth.models import Group
from django.db.models import Q, QuerySet
from django.db.models.signals import post_save

from esp.program.controllers.lottery import LotteryAssignmentController
from esp.program.models import PhaseZeroRecord, Program, RegistrationType, StudentRegistration
from esp.program.modules.base import ProgramModuleObj
from esp.program.modules.checklist import get_checklist_context, get_checklist_progress
from esp.program.modules.tests.studentregtwophase import StudentRegTwoPhaseBaseTest
from esp.qsd.models import QuasiStaticData
from esp.tagdict.models import Tag
from esp.users.models import ESPUser, Permission, PersistentQueryFilter, Record, RecordType


class LotteryGateTest(StudentRegTwoPhaseBaseTest):
    """A program with both lotteries as required modules, forced in order."""

    def setUp(self, *args, **kwargs):
        super().setUp(*args, **kwargs)
        self.phasezero = self._module('StudentRegPhaseZero')
        self.twophase = self._module('StudentRegTwoPhase')
        for pmo in (self.phasezero, self.twophase):
            pmo.required = True
            pmo.save()
        scrmi = self.program.studentclassregmoduleinfo
        scrmi.force_show_required_modules = True
        scrmi.save()
        Tag.setTag('student_lottery_group_max', target=self.program, value='1')
        Permission.objects.get_or_create(role=Group.objects.get(name='Student'),
                                         permission_type='Student/PhaseZero', program=self.program)
        self.student = self.students[0]
        self.assertTrue(self.client.login(username=self.student.username, password='password'))
        self.studentreg = '/learn/%s/studentreg' % self.program.getUrlBase()

    def _module(self, handler):
        return ProgramModuleObj.objects.get(program=self.program, module__handler=handler)

    def _gate_status(self, handler):
        """gate_status from the module's handler class, as findModule sees it."""
        module = next(m for m in self.program.getModules() if m.module.handler == handler)
        return module.gate_status(self.student)

    def _enter_student_lottery(self):
        record = PhaseZeroRecord.objects.create(program=self.program)
        record.user.add(self.student)

    def _select_student(self):
        Permission.objects.create(user=self.student, permission_type='OverridePhaseZero', program=self.program)

    def _close(self, pmo):
        pmo.end_date = datetime.now() - timedelta(hours=1)
        pmo.save()

    def test_student_lottery_holds_students_who_have_entered(self):
        self._enter_student_lottery()
        self.assertEqual(self._gate_status('StudentRegPhaseZero'), 'waiting')
        response = self.client.get(self.studentreg)
        self.assertContains(response, 'This is confirmation that you are entered into our student lottery')
        self.assertContains(response, "You're entered in the student lottery")
        self.assertContains(response, 'After the student lottery')

    def test_student_lottery_still_holds_unselected_students_once_closed(self):
        """Closing phase zero must not let students who weren't selected through."""
        self._enter_student_lottery()
        Tag.setTag('student_lottery_run', target=self.program, value='True')
        self._close(self.phasezero)
        response = self.client.get(self.studentreg)
        self.assertContains(response, 'not selected')
        self.assertContains(response, "You weren't selected in the student lottery")
        # The steps after the lottery are hidden from students who can't take them.
        self.assertNotContains(response, 'Two-Phase Student Registration')

    def test_selected_students_reach_the_class_lottery(self):
        self._enter_student_lottery()
        self._select_student()
        response = self.client.get(self.studentreg)
        self.assertContains(response, 'Star all classes you are interested in taking')
        self.assertContains(response, 'Submit my preferences')

    def test_submitting_class_preferences_keeps_students_at_the_class_lottery(self):
        self._select_student()
        self.client.post('/learn/%s/confirm_registration' % self.program.getUrlBase())
        self.assertEqual(self._gate_status('StudentRegTwoPhase'), 'waiting')
        response = self.client.get(self.studentreg)
        self.assertContains(response, 'Star all classes you are interested in taking')
        self.assertContains(response, "You're all set until the class lottery")
        self.assertContains(response, 'Email me an updated summary')

    def test_class_preferences_dont_mark_later_steps_done(self):
        """Two-phase preferences count as signing up for classes, but class registration comes after the class
        lottery, so the checklist doesn't show it done, or count it, while the class lottery holds the student."""
        classreg = self._module('StudentClassRegModule')
        classreg.required = True
        classreg.save()
        self._select_student()
        sec = next(s for s in self.program.sections() if s.get_meeting_times().exists())
        StudentRegistration.objects.create(user=self.student, section=sec,
                                           relationship=RegistrationType.objects.get(name='Priority/1'))
        self.client.post('/learn/%s/confirm_registration' % self.program.getUrlBase())
        checklist = get_checklist_context(self.student, self.program, 'learn')
        signup = next(m for m in checklist['modules'] if m.module.handler == 'StudentClassRegModule')
        self.assertTrue(signup.isCompleted())
        self.assertEqual(signup.after_gate.module.handler, 'StudentRegTwoPhase')
        progress = get_checklist_progress(checklist)
        self.assertLess(progress['done'], progress['total'])
        response = self.client.get(self.studentreg)
        self.assertContains(response, "You're all set until the class lottery")
        self.assertNotContains(response, '%d of %d registration requirements done' % (progress['total'], progress['total']))

    def test_class_lottery_holds_students_before_it_opens(self):
        self._select_student()
        self.twophase.start_date = datetime.now() + timedelta(days=1)
        self.twophase.save()
        self.assertEqual(self._gate_status('StudentRegTwoPhase'), 'waiting')
        response = self.client.get(self.studentreg)
        self.assertNotContains(response, 'Student registration for')
        # A page saying when it opens, with the checklist, not the deadline error page.
        self.assertContains(response, 'The class lottery opens on')
        self.assertContains(response, 'Two-Phase Student Registration opens on')
        self.assertNotContains(response, 'Registration Closed')

    def test_closing_the_class_lottery_lets_students_through(self):
        self._select_student()
        self._close(self.twophase)
        self.assertEqual(self._gate_status('StudentRegTwoPhase'), 'passed')
        response = self.client.get(self.studentreg)
        self.assertContains(response, 'Student registration for')
        self.assertContains(response, 'Two-Phase Student Registration')
        self.assertContains(response, '(closed)')

    def test_closing_the_lottery_deadline_lets_students_through(self):
        """Without a close time of its own, the class lottery ends with its deadline."""
        self._select_student()
        self.client.post('/learn/%s/confirm_registration' % self.program.getUrlBase())
        Permission.objects.filter(program=self.program, permission_type='Student/Classes/Lottery').delete()
        Permission.objects.create(role=Group.objects.get(name='Student'), permission_type='Student/Classes/Lottery',
                                  program=self.program, start_date=datetime.now() - timedelta(days=7),
                                  end_date=datetime.now() - timedelta(hours=1))
        self.assertEqual(self._gate_status('StudentRegTwoPhase'), 'passed')
        response = self.client.get(self.studentreg)
        self.assertContains(response, 'Student registration for')

    def _set_lottery_deadline(self, start, end, user=None):
        """Replace the Student/Classes/Lottery deadline (as the deadlines page
        would, leaving the module's own schedule open)."""
        Permission.objects.filter(program=self.program, permission_type='Student/Classes/Lottery', user=user).delete()
        if user is None:
            Permission.objects.create(role=Group.objects.get(name='Student'), permission_type='Student/Classes/Lottery',
                                      program=self.program, start_date=start, end_date=end)
        else:
            Permission.objects.create(user=user, permission_type='Student/Classes/Lottery',
                                      program=self.program, start_date=start, end_date=end)

    def test_class_lottery_deadline_opening_later_shows_when_it_opens(self):
        """A Lottery deadline starting after the module opens holds students
        on the waiting page, with the deadline's opening date."""
        self._select_student()
        opens = datetime.now() + timedelta(days=2)
        self._set_lottery_deadline(opens, opens + timedelta(days=7))
        response = self.client.get(self.studentreg)
        self.assertContains(response, 'The class lottery opens on %s' % opens.strftime('%B %-d'))
        self.assertNotContains(response, 'Registration Closed')

    def test_an_individual_extension_keeps_the_class_lottery_open(self):
        """A student given their own Lottery deadline stays at the class
        lottery after everyone else's closes."""
        self._select_student()
        self.client.post('/learn/%s/confirm_registration' % self.program.getUrlBase())
        self._set_lottery_deadline(datetime.now() - timedelta(days=7), datetime.now() - timedelta(hours=1))
        self._set_lottery_deadline(datetime.now() - timedelta(days=7), datetime.now() + timedelta(days=1),
                                   user=self.student)
        response = self.client.get(self.studentreg)
        self.assertContains(response, 'Email me an updated summary')
        self.assertNotContains(response, 'Student registration for')

    def test_another_roles_lottery_deadline_doesnt_end_the_class_lottery(self):
        """Only deadlines for the student or their roles count."""
        self._select_student()
        self.client.post('/learn/%s/confirm_registration' % self.program.getUrlBase())
        Permission.objects.filter(program=self.program, permission_type='Student/Classes/Lottery').delete()
        Permission.objects.create(role=Group.objects.get(name='Teacher'), permission_type='Student/Classes/Lottery',
                                  program=self.program, start_date=datetime.now() - timedelta(days=7),
                                  end_date=datetime.now() - timedelta(hours=1))
        response = self.client.get(self.studentreg)
        self.assertContains(response, 'Email me an updated summary')
        self.assertNotContains(response, 'Student registration for')

    def test_a_lottery_deadline_for_a_user_filter_isnt_the_whole_roles(self):
        """A Student deadline that also has a user filter belongs to the filter's members."""
        member = self.students[1]
        pqf = PersistentQueryFilter.getFilterFromQ(Q(id=member.id), ESPUser)
        perm = Permission.objects.create(role=Group.objects.get(name='Student'), user_filter=pqf,
                                         permission_type='Student/Classes/Lottery', program=self.program)
        module = next(m for m in self.program.getModules() if m.module.handler == 'StudentRegTwoPhase')
        self.assertNotIn(perm, module._lottery_deadlines(self.student))
        self.assertIn(perm, module._lottery_deadlines(member))

    def test_students_who_skipped_the_class_lottery_can_confirm_once_its_deadline_closes(self):
        """With the module's own schedule still open, the class lottery stops
        being a required step once its deadline closes."""
        self._select_student()
        Permission.objects.filter(program=self.program, permission_type='Student/Classes/Lottery').delete()
        Permission.objects.create(role=Group.objects.get(name='Student'), permission_type='Student/Classes/Lottery',
                                  program=self.program, start_date=datetime.now() - timedelta(days=7),
                                  end_date=datetime.now() - timedelta(hours=1))
        self.assertTrue(get_checklist_context(self.student, self.program, 'learn')['completedAll'])
        self.client.post('/learn/%s/confirmreg' % self.program.getUrlBase())
        self.assertTrue(Record.user_completed(self.student, 'reg_confirmed', self.program))

    def test_steps_after_the_class_lottery_show_when_they_open(self):
        """A step opening after the lottery closes shows its own opening date."""
        self._select_student()
        self.twophase.end_date = datetime(2099, 11, 10)
        self.twophase.save()
        ack = self._module('StudentAcknowledgementModule')
        ack.start_date = datetime(2099, 11, 12)
        ack.save()
        response = self.client.get(self.studentreg)
        self.assertContains(response, 'After the class lottery')
        self.assertContains(response, 'Opens Nov 12')

    def _between_class_lottery_and_class_registration(self):
        """Close the class lottery and open class registration in 2099."""
        self._select_student()
        self._close(self.twophase)
        classreg = self._module('StudentClassRegModule')
        classreg.required = True
        classreg.start_date = datetime(2099, 11, 12, 9, 30)
        classreg.save()

    def _register(self, relationship):
        sec = next(s for s in self.program.sections() if s.get_meeting_times().exists())
        StudentRegistration.objects.create(user=self.student, section=sec,
                                           relationship=RegistrationType.objects.get(name=relationship))
        return sec

    def _open_only(self, *permission_types):
        """Replace the program's student deadlines with these ones."""
        Permission.objects.filter(program=self.program, permission_type__startswith='Student/').delete()
        for name in permission_types:
            Permission.objects.create(role=Group.objects.get(name='Student'), permission_type=name, program=self.program)

    def _after_class_registration(self, *also_open):
        self._select_student()
        self._close(self.twophase)
        self._close(self._module('StudentClassRegModule'))
        self._open_only('Student/MainPage', *also_open)

    def _assert_schedule_is_view_only(self, response):
        self.assertContains(response, 'Classes for %s' % self.student.first_name)
        for url in ('/clearslot/', '/fillslot/', '/cancel_day/'):
            self.assertNotContains(response, url)
        self.assertNotContains(response, 'Your space in a class is saved immediately')

    def test_class_lottery_results_show_before_class_registration_opens(self):
        self._between_class_lottery_and_class_registration()
        sec = self._register('Enrolled')
        response = self.client.get(self.studentreg)
        self._assert_schedule_is_view_only(response)
        self.assertContains(response, sec)
        self.assertContains(response, 'Class registration opens on November 12 at 9:30 AM.')
        self.assertContains(response, '(opens Nov 12)')

    def test_classes_still_show_after_class_registration_closes(self):
        self._after_class_registration()
        response = self.client.get(self.studentreg)
        self.assertContains(response, 'No classes')
        sec = self._register('Enrolled')
        response = self.client.get(self.studentreg)
        self._assert_schedule_is_view_only(response)
        self.assertContains(response, sec)
        self.assertContains(response, 'Student registration is no longer open.')
        self.assertNotContains(response, 'You can still click')
        self.assertNotContains(response, 'Class registration opens')

    def test_a_programs_own_schedule_text_still_shows_after_class_registration_closes(self):
        self._after_class_registration()
        QuasiStaticData.objects.create(
            url=QuasiStaticData.prog_qsd_url(self.program, 'class_schedule_header_text'), name='', title='Schedule',
            content='Bring a printed copy of this.', author=self.admins[0])
        self.assertContains(self.client.get(self.studentreg), 'Bring a printed copy of this.')

    def test_students_can_confirm_after_class_registration_closes_if_confirming_is_open(self):
        self._after_class_registration('Student/Confirm')
        self._register('Enrolled')
        response = self.client.get(self.studentreg)
        self.assertContains(response, 'to confirm your registration.')
        self.client.get('/learn/%s/confirmreg' % self.program.getUrlBase())
        self.assertContains(self.client.get(self.studentreg), 'to view your receipt.')

    def test_confirmed_students_with_a_step_left_are_told_how_to_view_their_receipt(self):
        self._after_class_registration('Student/Confirm', 'Student/Finaid')
        finaid = self._module('FinancialAidAppModule')
        finaid.required = True
        finaid.save()
        scrmi = self.program.studentclassregmoduleinfo
        scrmi.force_show_required_modules = False
        scrmi.save()
        self.assertNotContains(self.client.get(self.studentreg), 'You can still click')
        Record.objects.create(user=self.student, program=self.program, event=RecordType.objects.get(name='reg_confirmed'))
        self.assertContains(self.client.get(self.studentreg), 'to view your receipt.')

    def test_classes_can_be_removed_after_class_registration_closes_if_removal_is_open(self):
        self._after_class_registration('Student/Removal')
        sec = self._register('Enrolled')
        response = self.client.get(self.studentreg)
        url = '/learn/%s/clearslot/%d?sec_id=%d' % (self.program.getUrlBase(), sec.get_meeting_times()[0].id, sec.id)
        self.assertContains(response, 'href="%s"' % url)
        self.assertNotContains(response, '/fillslot/')
        self.assertNotContains(self.client.get(url, follow=True), sec)

    def test_classes_cant_be_removed_before_class_registration_opens(self):
        self._between_class_lottery_and_class_registration()
        self._open_only('Student/MainPage', 'Student/Removal')
        sec = self._register('Enrolled')
        response = self.client.get(self.studentreg)
        self._assert_schedule_is_view_only(response)
        self.assertContains(response, sec)

    def test_classes_cant_be_changed_outside_the_modules_window_even_if_the_deadline_is_open(self):
        """Such as for winners given Student/All."""
        self._between_class_lottery_and_class_registration()
        self._open_only('Student/All')
        self._register('Enrolled')
        self._assert_schedule_is_view_only(self.client.get(self.studentreg))

    def test_class_preferences_arent_shown_as_classes_before_results_are_saved(self):
        self._between_class_lottery_and_class_registration()
        Tag.setTag('display_registration_names', target=self.program, value='["Priority/1"]')
        sec = self._register('Priority/1')
        response = self.client.get(self.studentreg)
        self.assertContains(response, 'No classes')
        self.assertNotContains(response, sec)
        self.assertContains(response, 'Sign up for Classes opens on November 12.')
        self.assertNotContains(response, 'All registration requirements are done')

    def test_a_later_class_registration_deadline_sets_the_opening_date(self):
        """The date shown is when students can sign up, even if the module's window opens first."""
        self._between_class_lottery_and_class_registration()
        Permission.objects.filter(program=self.program, permission_type__in=['Student/All', 'Student/Classes']).delete()
        Permission.objects.create(role=Group.objects.get(name='Student'), permission_type='Student/MainPage',
                                  program=self.program)
        Permission.objects.create(role=Group.objects.get(name='Student'), permission_type='Student/Classes',
                                  program=self.program, start_date=datetime(2099, 11, 20, 9, 30))
        self.assertContains(self.client.get(self.studentreg), 'Class registration opens on November 20 at 9:30 AM')

    def test_a_students_own_earlier_deadline_sets_their_opening_date(self):
        self._between_class_lottery_and_class_registration()
        Permission.objects.filter(program=self.program, permission_type__in=['Student/All', 'Student/Classes']).delete()
        student_role = Group.objects.get(name='Student')
        Permission.objects.create(role=student_role, permission_type='Student/MainPage', program=self.program)
        Permission.objects.create(role=student_role, permission_type='Student/Classes', program=self.program,
                                  start_date=datetime(2099, 11, 20, 9, 30))
        Permission.objects.create(user=self.students[1], permission_type='Student/Classes', program=self.program,
                                  start_date=datetime(2099, 11, 13, 9, 30))
        self.assertContains(self.client.get(self.studentreg), 'Class registration opens on November 20 at 9:30 AM')
        Permission.objects.create(user=self.student, permission_type='Student/Classes', program=self.program,
                                  start_date=datetime(2099, 11, 15, 9, 30))
        self.assertContains(self.client.get(self.studentreg), 'Class registration opens on November 15 at 9:30 AM')

    def test_rerunning_the_class_lottery_clears_the_classes_shown(self):
        self._between_class_lottery_and_class_registration()
        sec = self._register('Enrolled')
        self.assertContains(self.client.get(self.studentreg), sec)
        lottery = LotteryAssignmentController.__new__(LotteryAssignmentController)
        lottery.program = self.program
        lottery.clear_saved_assignments()
        self.assertNotContains(self.client.get(self.studentreg), sec)

    def _save_results_and_cache_old_enrollments(self):
        """Until the save commits, other requests still read, and can cache, the old enrollments."""
        lost, won = self.program.sections()[:2]
        StudentRegistration.objects.create(user=self.student, section=lost,
                                           relationship=RegistrationType.objects.get(name='Enrolled'))
        lottery = LotteryAssignmentController.__new__(LotteryAssignmentController)
        lottery.program = self.program
        lottery.options = {'stats_display': False}
        lottery.student_ids = numpy.array([self.students[1].id])
        lottery.section_ids = numpy.array([won.id])
        lottery.student_sections = numpy.array([[True]])
        with self.captureOnCommitCallbacks() as callbacks:
            lottery.save_assignments(try_mailman=False)
        cached = ESPUser.getEnrolledSectionsFromProgram
        cached.set([self.student, self.program], [lost])
        cached.set([self.students[1], self.program], [])
        self.assertEqual(self.student.getEnrolledSectionsFromProgram(self.program), [lost])
        self.assertEqual(self.students[1].getEnrolledSectionsFromProgram(self.program), [])
        return callbacks, won

    def _assert_enrollments_are_current(self, won):
        self.assertEqual(self.student.getEnrolledSectionsFromProgram(self.program), [])
        self.assertEqual(self.students[1].getEnrolledSectionsFromProgram(self.program), [won])

    def test_classes_cached_while_results_are_saved_are_cleared_on_commit(self):
        callbacks, won = self._save_results_and_cache_old_enrollments()
        for callback in callbacks:
            callback()
        self._assert_enrollments_are_current(won)

    def test_a_cache_failure_after_results_are_saved_doesnt_stop_the_rest(self):
        callbacks, won = self._save_results_and_cache_old_enrollments()

        def fail(**kwargs):
            raise ConnectionError('cache is down')

        post_save.connect(fail, sender=StudentRegistration)
        self.addCleanup(post_save.disconnect, fail, sender=StudentRegistration)
        with self.assertLogs('django.dispatch', 'ERROR') as logs:
            for callback in callbacks:
                callback()
        self.assertEqual(len(logs.records), 2)
        self._assert_enrollments_are_current(won)

    def test_clearing_class_lottery_results_includes_ones_saved_just_before(self):
        """Such as by another run that finishes between this one's queries."""
        self._register('Enrolled')
        lottery = LotteryAssignmentController.__new__(LotteryAssignmentController)
        lottery.program = self.program
        enrolled = RegistrationType.objects.get(name='Enrolled')
        section = self.program.sections()[0]
        update = QuerySet.update

        def save_another_then_update(queryset, **kwargs):
            if queryset.model is StudentRegistration:
                StudentRegistration.objects.create(user=self.students[1], section=section, relationship=enrolled,
                                                   start_date=datetime(2000, 1, 1))
            return update(queryset, **kwargs)

        with patch.object(QuerySet, 'update', save_another_then_update):
            lottery.clear_saved_assignments()
        self.assertFalse(StudentRegistration.valid_objects().filter(
            section__parent_class__parent_program=self.program, relationship=enrolled).exists())

    def test_a_deadline_still_to_open_isnt_described_as_closed(self):
        """With only the deadline set, the usual schedule shows when class registration opens."""
        self._select_student()
        self._close(self.twophase)
        Permission.objects.filter(program=self.program, permission_type__startswith='Student/').delete()
        for name, start in (('Student/MainPage', datetime(2000, 1, 1)), ('Student/Classes', datetime(2099, 11, 20, 9, 30))):
            Permission.objects.create(role=Group.objects.get(name='Student'), permission_type=name,
                                      program=self.program, start_date=start)
        response = self.client.get(self.studentreg)
        self.assertContains(response, 'Class registration opens on November 20 at 9:30 AM')
        self.assertNotContains(response, 'registration is no longer open')
        self.assertNotContains(response, 'Your space in a class is saved immediately')

    def test_students_with_only_preferences_cant_confirm_before_the_class_registration_deadline_opens(self):
        self._select_student()
        self._close(self.twophase)
        classreg = self._module('StudentClassRegModule')
        classreg.required = True
        classreg.save()
        Permission.objects.filter(program=self.program, permission_type__startswith='Student/').delete()
        for name, start in (('Student/MainPage', datetime(2000, 1, 1)), ('Student/Confirm', datetime(2000, 1, 1)),
                            ('Student/Classes', datetime(2099, 11, 20, 9, 30))):
            Permission.objects.create(role=Group.objects.get(name='Student'), permission_type=name,
                                      program=self.program, start_date=start)
        self._register('Priority/1')
        response = self.client.get('/learn/%s/confirmreg' % self.program.getUrlBase())
        self.assertContains(response, 'Still to open: Sign up for Classes', status_code=500)
        self.assertFalse(Record.objects.filter(user=self.student, program=self.program, event__name='reg_confirmed').exists())

    def test_confirming_isnt_listed_as_opening_before_class_registration(self):
        self._select_student()
        self.twophase.end_date = datetime(2099, 11, 10)
        self.twophase.save()
        classreg = self._module('StudentClassRegModule')
        classreg.start_date = datetime(2099, 11, 12)
        classreg.save()
        checklist = get_checklist_context(self.student, self.program, 'learn')
        opens = {m.module.handler: m.opens_on for m in checklist['modules']}
        self.assertEqual(opens['StudentRegConfirm'], opens['StudentClassRegModule'])

    def test_the_checklist_uses_a_class_registration_deadline_after_the_class_lottery(self):
        self._select_student()
        self.twophase.end_date = datetime(2099, 11, 10)
        self.twophase.save()
        Permission.objects.filter(program=self.program, permission_type__in=['Student/All', 'Student/Classes']).delete()
        Permission.objects.create(role=Group.objects.get(name='Student'), permission_type='Student/Classes',
                                  program=self.program, start_date=datetime(2099, 11, 20))
        checklist = get_checklist_context(self.student, self.program, 'learn')
        opens = {m.module.handler: m.opens_on for m in checklist['modules']}
        self.assertEqual(opens['StudentClassRegModule'], datetime(2099, 11, 20))
        self.assertEqual(opens['StudentRegConfirm'], datetime(2099, 11, 20))

    def test_submitting_class_preferences_doesnt_show_the_required_banner(self):
        self._select_student()
        self.assertContains(self.client.get(self.studentreg), 'You must complete it to proceed')
        response = self.client.post('/learn/%s/confirm_registration' % self.program.getUrlBase())
        self.assertContains(response, 'Preferences Submitted')
        self.assertNotContains(response, 'You must complete it to proceed')

    def test_a_student_who_entered_alone_isnt_called_a_group(self):
        self._enter_student_lottery()
        self._run_student_lottery()
        self.assertContains(self.client.get(self.studentreg), '<u>you were not selected</u>', html=True)
        PhaseZeroRecord.objects.get(user=self.student).user.add(self.students[1])
        self.assertContains(self.client.get(self.studentreg), '<u>your group was not selected</u>', html=True)

    def test_the_group_script_only_comes_with_its_button(self):
        self._enter_student_lottery()
        self.assertNotContains(self.client.get(self.studentreg), 'toggle.addEventListener')
        Tag.setTag('student_lottery_group_max', target=self.program, value='4')
        self.assertContains(self.client.get(self.studentreg), 'toggle.addEventListener')
        self._run_student_lottery()
        self.assertNotContains(self.client.get(self.studentreg), 'toggle.addEventListener')

    def _later_pages(self):
        """Class registration pages after the student lottery, as students reach them by their addresses."""
        base, slot = self.program.getUrlBase(), self.timeslots[0]
        return ['/learn/%s/studentreg2phase' % base, '/learn/%s/mark_classes' % base,
                '/learn/%s/rank_classes/%d' % (base, slot.id), '/learn/%s/fillslot/%d' % (base, slot.id)]

    def _assert_sent_to_main_page(self, url):
        response = self.client.get(url)
        self.assertRedirects(response, self.studentreg, fetch_redirect_response=False, msg_prefix=url)

    def _run_student_lottery(self):
        Tag.setTag('student_lottery_run', target=self.program, value='True')

    def test_unselected_students_cant_open_the_pages_after_the_student_lottery(self):
        self._enter_student_lottery()
        self._run_student_lottery()
        for url in self._later_pages():
            self._assert_sent_to_main_page(url)

    def test_students_who_didnt_enter_cant_open_the_pages_after_the_student_lottery(self):
        self._run_student_lottery()
        for url in self._later_pages():
            self._assert_sent_to_main_page(url)

    def test_entered_students_cant_open_the_pages_after_the_student_lottery_before_it_runs(self):
        self._enter_student_lottery()
        for url in self._later_pages():
            self._assert_sent_to_main_page(url)

    def test_selected_students_can_open_the_pages_after_the_student_lottery(self):
        self._enter_student_lottery()
        self._run_student_lottery()
        self._select_student()
        for url in self._later_pages():
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200, url)

    def test_a_page_at_the_same_seq_as_the_student_lottery_is_held_too(self):
        self.twophase.seq = self.phasezero.seq
        self.twophase.save()
        self._run_student_lottery()
        self._assert_sent_to_main_page('/learn/%s/studentreg2phase' % self.program.getUrlBase())

    def test_unselected_students_cant_open_the_donation_page(self):
        """The donation page checks the student lottery too, though it doesn't use needs_student_in_grade."""
        self._run_student_lottery()
        self._assert_sent_to_main_page('/learn/%s/donation' % self.program.getUrlBase())

    def test_onsite_staff_registering_an_unselected_student_arent_sent_away(self):
        self._run_student_lottery()
        session = self.client.session
        session['user_morph'] = {'onsite': True, 'olduser_id': self.admins[0].id, 'retTitle': 'OnSite Registration!'}
        session.save()
        response = self.client.get(self._later_pages()[-1])
        self.assertEqual(response.status_code, 200)

    def _morph_as_onsite_staff(self, staff):
        session = self.client.session
        session['user_morph'] = {'onsite': True, 'olduser_id': staff.id, 'retTitle': 'OnSite Registration!'}
        session.save()

    def test_onsite_staff_of_this_program_registering_an_unselected_student_arent_sent_away(self):
        staff = ESPUser.objects.create_user(username='onsite_here', password='password')
        Permission.objects.create(user=staff, permission_type='Onsite', program=self.program)
        self._run_student_lottery()
        self._morph_as_onsite_staff(staff)
        response = self.client.get(self._later_pages()[-1])
        self.assertEqual(response.status_code, 200)

    def test_onsite_staff_of_another_program_dont_skip_this_programs_student_lottery(self):
        other = Program.objects.create(name='Other Program', url='Other/Program', grade_min=7, grade_max=12)
        staff = ESPUser.objects.create_user(username='onsite_elsewhere', password='password')
        Permission.objects.create(user=staff, permission_type='Onsite', program=other)
        self._run_student_lottery()
        self._morph_as_onsite_staff(staff)
        self._assert_sent_to_main_page(self._later_pages()[-1])

    def test_the_catalog_stays_open_to_unselected_students(self):
        self._run_student_lottery()
        response = self.client.get('/learn/%s/catalog' % self.program.getUrlBase())
        self.assertEqual(response.status_code, 200)

    def test_pages_stay_open_when_registration_doesnt_hold_students_at_the_student_lottery(self):
        """The student lottery only keeps students out while the main page holds them at it."""
        self._run_student_lottery()
        self.phasezero.required = False
        self.phasezero.save()
        response = self.client.get(self._later_pages()[1])
        self.assertEqual(response.status_code, 200)


class ScheduledRequiredModuleTest(StudentRegTwoPhaseBaseTest):
    """Required modules outside their schedule window aren't forced, but are
    still listed in the checklist."""

    def setUp(self, *args, **kwargs):
        super().setUp(*args, **kwargs)
        self.ack = ProgramModuleObj.objects.get(program=self.program, module__handler='StudentAcknowledgementModule')
        self.ack.required = True
        scrmi = self.program.studentclassregmoduleinfo
        scrmi.force_show_required_modules = True
        scrmi.save()
        student = self.students[0]
        self.assertTrue(self.client.login(username=student.username, password='password'))
        self.studentreg = '/learn/%s/studentreg' % self.program.getUrlBase()

    def test_open_required_module_is_forced(self):
        self.ack.save()
        response = self.client.get(self.studentreg)
        self.assertNotContains(response, 'Student registration for')

    def test_closed_required_module_is_listed_as_closed(self):
        self.ack.end_date = datetime.now() - timedelta(hours=1)
        self.ack.save()
        response = self.client.get(self.studentreg)
        self.assertContains(response, 'Student registration for')
        self.assertContains(response, 'Student Acknowledgement <i>(closed)</i>', html=False)

    def test_upcoming_required_module_is_listed_with_its_opening_date(self):
        self.ack.start_date = datetime(2099, 3, 14)
        self.ack.save()
        response = self.client.get(self.studentreg)
        self.assertContains(response, 'Student registration for')
        self.assertContains(response, 'Opens Mar 14')
