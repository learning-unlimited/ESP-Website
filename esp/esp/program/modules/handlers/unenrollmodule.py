
__author__    = "Individual contributors (see AUTHORS file)"
__date__      = "$DATE$"
__rev__       = "$REV$"
__license__   = "AGPL v.3"
__copyright__ = """
This file is part of the ESP Web Site
Copyright (c) 2007 by the individual contributors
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
import logging
from django.contrib import messages
from django.db.models import Min, signals
from django.http import HttpResponseNotAllowed, JsonResponse
from esp.users.models import Record
from esp.program.modules.base import ProgramModuleObj, needs_admin, main_call, aux_call
from esp.program.models import StudentRegistration, RegistrationType
from esp.users.models import ESPUser
from esp.utils.decorators import cached_module_view, json_response
from esp.utils.web import render_to_response

logger = logging.getLogger(__name__)

_MAX_INT32 = 2**31 - 1


def _parse_enrollment_ids(raw):
    """Parse comma-separated enrollment IDs into a deduplicated list of ints.

    Returns ``(ids, has_invalid)`` where ``ids`` preserves input order for
    valid positive 32-bit integer IDs after stripping whitespace and skipping
    empty tokens, and ``has_invalid`` is True if any non-empty token is not
    a valid positive 32-bit integer.
    """
    ids = []
    seen = set()
    for token in raw.split(','):
        token = token.strip()
        if not token:
            continue
        if not (token.isascii() and token.isdigit()):
            return [], True
        try:
            pk = int(token)
        except ValueError:
            return [], True
        if pk < 1 or pk > _MAX_INT32:
            return [], True
        if pk not in seen:
            seen.add(pk)
            ids.append(pk)
    return ids, False


class UnenrollModule(ProgramModuleObj):
    doc = """Frontend to unenroll students from classes."""

    @classmethod
    def module_properties(cls):
        return {
            "admin_title": "Unenroll Students",
            "link_title": "Unenroll Students",
            "module_type": "onsite",
            "seq": 100,
            "choosable": 1,
        }

    class Meta:
        proxy = True
        app_label = 'modules'

    @main_call
    @needs_admin
    def unenroll_students(self, request, tl, one, two, module, extra, prog):
        """
        A form for selecting which students to kick from which sections,
        based on the students' first class times and the sections' start
        times.

        """
        context = {}
        if request.method == 'POST':
            selected_enrollments = request.POST.get('selected_enrollments', '')
            ids, has_invalid = _parse_enrollment_ids(selected_enrollments)
            if has_invalid:
                messages.error(request, 'Invalid enrollment selection.')
                context['error'] = 'Invalid enrollment selection.'
            elif not ids:
                messages.error(request, 'No enrollments selected.')
                context['error'] = 'No enrollments selected.'
            else:
                qs = StudentRegistration.objects.filter(
                    id__in=ids,
                    section__parent_class__parent_program=prog,
                ).select_related('user', 'section', 'section__parent_class')
                reg_list = list(qs)
                matched_ids = {reg.id for reg in reg_list}
                updated_ids = [reg_id for reg_id in ids if reg_id in matched_ids]
                if 'undo' in request.POST:
                    if reg_list:
                        qs.update(end_date=None)
                    logger.info("Unexpired student registrations: %s", updated_ids)
                    for reg in reg_list:
                        signals.post_save.send(sender=StudentRegistration, instance=reg)

                    # Update mailman lists for unexpired registrations (dedupe list/user pairs)
                    from esp.mailman import add_list_member

                    program_list = "%s_%s-students" % (prog.program_type, prog.program_instance)
                    mailman_adds = set()
                    for reg in reg_list:
                        user = reg.user
                        section = reg.section
                        mailman_adds.add(("%s-%s" % (section.emailcode(), "students"), user.pk))
                        mailman_adds.add(("%s-%s" % (section.parent_class.emailcode(), "students"), user.pk))
                        mailman_adds.add((program_list, user.pk))
                    users_by_id = {reg.user_id: reg.user for reg in reg_list}
                    for list_name, user_id in mailman_adds:
                        add_list_member(list_name, users_by_id[user_id])

                    context['undo'] = True
                else:
                    now = datetime.datetime.now()
                    self._expire_registrations(prog, qs, now=now)
                context['ids'] = updated_ids
                return render_to_response(
                    self.baseDir()+'result.html', request, context)

        timeslots = prog.getTimeSlotList()
        now = datetime.datetime.now()
        hour = datetime.timedelta(minutes=60)
        selections = [{
            'slot': timeslot,
            'seq': seq,
            'passed': timeslot.start < now - hour,
            'upcoming': timeslot.start >= now - hour,
        } for seq, timeslot in enumerate(timeslots)]
        context['selections'] = selections
        return render_to_response(
            self.baseDir()+'select.html', request, context)

    @staticmethod
    def _expire_registrations(prog, qs, now=None):
        """Expire registrations in ``qs`` for ``prog``, firing signals and updating mailman."""
        if now is None:
            now = datetime.datetime.now()
        reg_list = list(qs.select_related('user', 'section', 'section__parent_class'))
        if not reg_list:
            return [], set()

        reg_ids = [reg.id for reg in reg_list]
        StudentRegistration.objects.filter(id__in=reg_ids).update(end_date=now)
        logger.info("Expired student registrations: %s", reg_ids)
        for reg in reg_list:
            reg.end_date = now
            signals.post_save.send(sender=StudentRegistration, instance=reg)

        from esp.mailman import remove_list_member

        program_list = "%s_%s-students" % (prog.program_type, prog.program_instance)
        mailman_removals = set()
        for reg in reg_list:
            section = reg.section
            email = reg.user.email
            mailman_removals.add(("%s-%s" % (section.emailcode(), "students"), email))
            mailman_removals.add(("%s-%s" % (section.parent_class.emailcode(), "students"), email))
        for list_name, email in mailman_removals:
            remove_list_member(list_name, email)

        affected_user_ids = {reg.user_id for reg in reg_list}
        users_by_id = {reg.user_id: reg.user for reg in reg_list}
        for user_id in affected_user_ids:
            if not StudentRegistration.valid_objects(now).filter(
                    user_id=user_id,
                    section__parent_class__parent_program=prog,
                    relationship__name='Enrolled',
            ).exists():
                remove_list_member(program_list, users_by_id[user_id].email)

        return reg_list, affected_user_ids

    @aux_call
    @needs_admin
    def auto_unenroll(self, request, tl, one, two, module, extra, prog):
        """POST-only JSON endpoint to expire upcoming enrollments for no-show students."""
        if request.method != 'POST':
            return HttpResponseNotAllowed(['POST'])

        try:
            now = datetime.datetime.now()
            cutoff = now - datetime.timedelta(minutes=60)
            enrolled = RegistrationType.objects.get(name='Enrolled')
            relevant_sections = (
                prog.sections()
                .annotate(begin_time=Min('meeting_times__start'))
                .filter(status__gt=0, parent_class__status__gt=0)
                .exclude(parent_class__category__is_lunch=True)
            )
            passed_sections = relevant_sections.filter(begin_time__lt=cutoff)
            upcoming_sections = relevant_sections.filter(begin_time__gt=now)

            missing_students = (
                ESPUser.objects.filter(
                    studentregistration__in=StudentRegistration.valid_objects(now),
                    studentregistration__relationship=enrolled,
                    studentregistration__section__in=passed_sections,
                )
                .exclude(record__program=prog, record__event__name='attended')
                .distinct()
            )
            candidate_regs = (
                StudentRegistration.valid_objects(now)
                .filter(
                    user__in=missing_students,
                    section__in=upcoming_sections,
                    section__parent_class__parent_program=prog,
                    relationship=enrolled,
                )
                .distinct()
            )
            reg_list, affected_user_ids = self._expire_registrations(prog, candidate_regs, now=now)
            return JsonResponse({
                'status': 'ok',
                'unenrolled_registrations': len(reg_list),
                'unenrolled_students': len(affected_user_ids),
                'timestamp': now.isoformat(),
            })
        except Exception:
            logger.exception("Auto-unenroll failed for program %s", prog.id)
            return JsonResponse(
                {'status': 'error', 'error': 'Auto-unenroll failed.'},
                status=500,
            )

    @aux_call
    @json_response(None)
    @needs_admin
    @cached_module_view
    def unenroll_status(prog):
        """
        Assemble the data necessary to compute the set of enrollments to
        expire for a given combination of student first class times
        and section start times.

        Returns:
        enrollments: { enrollment id -> (user id, section id) }
        student_timeslots: { user id -> event id of first class timeslot }
        section_timeslots: { section id -> event id of first timeslot }

        """
        enrolled = RegistrationType.objects.get(name='Enrolled')

        sections = prog.sections().filter(
            status__gt=0, parent_class__status__gt=0)
        sections = sections.exclude(
            parent_class__category__is_lunch=True)

        enrollments = StudentRegistration.valid_objects().filter(
            relationship=enrolled, section__in=sections)

        # students not checked in
        students = ESPUser.objects.filter(
            id__in=enrollments.values('user'))
        records = Record.objects.filter(program=prog, event__name='attended')
        students = students.exclude(id__in=records.values('user'))

        # enrollments for those students
        relevant = enrollments.filter(user__in=students).values_list(
            'id', 'user', 'section', 'section__meeting_times')
        relevant = relevant.order_by('section__meeting_times__start')

        section_timeslots = {}  # section -> starting timeslot id
        student_timeslots = {}  # student -> starting timeslot id
        enrollments = {}        # id -> (student, section)
        for id, student, section, ts in relevant:
            if ts is None:
                continue

            if section not in section_timeslots:
                section_timeslots[section] = ts

            if student not in student_timeslots:
                student_timeslots[student] = ts

            enrollments[id] = (student, section)

        return {
            'section_timeslots': section_timeslots,
            'student_timeslots': student_timeslots,
            'enrollments': enrollments
        }
    cache = unenroll_status.method.cached_function
    cache.depend_on_row(StudentRegistration,
        lambda sr: {'prog': sr.section.parent_class.parent_program})
    cache.depend_on_row('users.Record',
        lambda record: {'prog': record.program},
        lambda record: record.event and record.event.name == 'attended')
    cache.depend_on_model('program.ClassSection')
    cache.depend_on_model('program.ClassSubject')
    cache.depend_on_model('cal.Event')
    cache.depend_on_m2m('program.ClassSection', 'meeting_times',
        lambda sec, event: {})
