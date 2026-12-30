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

import datetime
import json
import logging
logger = logging.getLogger(__name__)

from django.conf import settings
from django.contrib import messages
from django.db.models import F, Min, Q
from django.http import HttpResponse, HttpResponseBadRequest, Http404
from django.template.loader import render_to_string

from esp.cal.models import Event
from esp.middleware import ESPError
from esp.middleware.threadlocalrequest import get_current_request
from esp.program.models import ClassCategories, ClassSection, ClassSubject, RegistrationType, StudentRegistration, StudentSubjectInterest
from esp.program.modules.base import ProgramModuleObj, main_call, aux_call, meets_deadline, needs_student_in_grade, meets_cap, no_auth
from esp.users.models import Permission, Record, RecordType, ESPUser
from esp.dbmail.models import send_mail
from esp.tagdict.models import Tag
from esp.utils.web import render_to_response
from esp.utils.ids import filter_by_id
from esp.utils.query_utils import nest_Q


def _parse_json_id(value):
    """Return a JSON int or digit string as an int id, or None (e.g. for 'abc', 1.5 or true)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    # int() also accepts '+12', ' 12 ' and '1_2', so check the characters first.
    if isinstance(value, str) and value.isascii() and value.isdigit():
        return int(value)
    return None


class StudentRegTwoPhase(ProgramModuleObj):
    doc = """Allows students to set preferences for the class lottery."""

    # Closing a deadline before it opens leaves it ending before it starts, so it never opens
    _NOT_CANCELLED = Q(start_date=None) | Q(end_date=None) | Q(start_date__lte=F('end_date'))

    def students(self, QObject = False):
        q_sr = Q(studentregistration__section__parent_class__parent_program=self.program) & nest_Q(StudentRegistration.is_valid_qobject(), 'studentregistration')
        q_ssi = Q(studentsubjectinterest__subject__parent_program=self.program) & nest_Q(StudentSubjectInterest.is_valid_qobject(), 'studentsubjectinterest')
        if QObject:
            return {'twophase_star_students': q_ssi,
                    'twophase_priority_students' : q_sr}
        else:
            return {'twophase_star_students': ESPUser.objects.filter(q_ssi).distinct(),
                    'twophase_priority_students': ESPUser.objects.filter(q_sr).distinct()}

    def studentDesc(self):
        return {'twophase_star_students': "Students who have starred classes in the two-phase lottery",
                'twophase_priority_students': "Students who have marked choices in the two-phase lottery"}

    #   The module's schedule is the class lottery's: students who have
    #   submitted their preferences stay here until it closes.
    permission_types = ('Student/Classes/Lottery',)
    gate_lifts = 'closed'
    gate_label = 'the class lottery'

    def _lottery_deadlines(self, user):
        """The Student/Classes/Lottery deadlines that apply to ``user``: their
        own and their roles', as Permission.user_has_perm matches them first.
        A role's deadline with a user filter counts only for the filter's
        members; deadlines for a user filter alone aren't counted."""
        if user is None or not user.is_authenticated:
            return Permission.objects.none()
        deadlines = Permission.objects.filter(program=self.program, permission_type='Student/Classes/Lottery')
        role_filter_ids = [perm.id for perm in deadlines.filter(user=None, role__in=user.groups.all(), user_filter__isnull=False)
                           .select_related('user_filter') if Permission.matches_filter(user, perm.user_filter)]
        applies = Q(user=user) | Q(user=None, role__in=user.groups.all(), user_filter__isnull=True) | Q(id__in=role_filter_ids)
        return deadlines.filter(applies)

    def _lottery_state(self, user=None):
        """Where the class lottery's own deadlines stand for ``user`` (by
        default the current request's): 'open', 'upcoming', 'ended', or None
        without any.  Deadlines changed on the deadlines page, including one
        student's extension, don't change the module's own schedule, so the
        module checks them too.  Broader permissions like Student/All aren't
        counted, since programs usually leave those open."""
        if user is None:
            user = getattr(get_current_request(), 'user', None)
        now = datetime.datetime.now()
        deadlines = self._lottery_deadlines(user)
        if deadlines.filter(Permission.is_valid_qobject(now)).exists():
            return 'open'
        if deadlines.filter(self._NOT_CANCELLED, start_date__gt=now).exists():
            return 'upcoming'
        if deadlines.filter(end_date__lt=now).exists():
            return 'ended'
        return None

    def _deadlines_opened_before(self, user):
        """Student/All doesn't open the class lottery, so an earlier one doesn't count (see _lottery_state)."""
        return self._lottery_deadlines(user).filter(self._NOT_CANCELLED, end_date__lt=datetime.datetime.now()).exists()

    def is_open(self, user=None):
        return super().is_open(user) and self._lottery_state(user) in ('open', None)

    def has_ended(self, user=None):
        return super().has_ended(user) or self._lottery_state(user) == 'ended'

    def opens_at(self, user=None):
        if self._lottery_state(user) != 'upcoming':
            return self.start_date
        if user is None:
            user = getattr(get_current_request(), 'user', None)
        starts = self._lottery_deadlines(user).filter(self._NOT_CANCELLED, start_date__gt=datetime.datetime.now()).aggregate(Min('start_date'))
        # The deadline may have just opened or been removed
        return max(filter(None, [self.start_date, starts['start_date__min']]), default=None)

    def isCompleted(self, user=None):
        user = self._resolve_user(user)
        records = Record.objects.filter(user=user,
                                        event__name="twophase_reg_done",
                                        program=self.program)
        return records.exists()

    @classmethod
    def module_properties(cls):
        return {
            "link_title": "Two-Phase Student Registration",
            "admin_title": "Two-Phase Student Registration",
            "module_type": "learn",
            "seq": 3,
            "required": True,
            "choosable": 0,
            }

    @main_call
    @needs_student_in_grade
    @meets_deadline('/Classes/Lottery')
    @meets_cap
    def studentreg2phase(self, request, tl, one, two, module, extra, prog):
        """
        Serves the two-phase student reg page. This page includes instructions
        for registration, and links to the phase1/phase2 sub-pages.
        """

        context = {}
        timeslot_dict = {}
        # Populate the timeslot dictionary with the priority to class title
        # mappings for each timeslot.
        priority_regs = StudentRegistration.valid_objects().filter(
            user=request.user, relationship__name__startswith='Priority')
        priority_regs = priority_regs.select_related(
            'relationship', 'section', 'section__parent_class')
        for student_reg in priority_regs:
            rel = student_reg.relationship.name
            title = student_reg.section.parent_class.title
            sec = student_reg.section
            times = sec.meeting_times.all().order_by('start')
            if times.count() == 0:
                continue
            timeslot = times[0].id
            if not timeslot in timeslot_dict:
                timeslot_dict[timeslot] = {rel: title}
            else:
                timeslot_dict[timeslot][rel] = title

        star_counts = {}
        interests = StudentSubjectInterest.valid_objects().filter(
            user=request.user, subject__parent_program=prog)
        interests = interests.select_related(
            'subject').prefetch_related('subject__sections__meeting_times')
        for interest in interests:
            cls = interest.subject
            for sec in cls.sections.all():
                times = sec.meeting_times.all()
                if len(times) == 0:
                    continue
                timeslot = min(times, key=lambda t: t.start).id
                if not timeslot in star_counts:
                    star_counts[timeslot] = 1
                else:
                    star_counts[timeslot] += 1

        # Iterate through timeslots and create a list of tuples of information
        prevTimeSlot = None
        blockCount = 0
        schedule = []
        timeslots = prog.getTimeSlots(types=['Class Time Block', 'Compulsory'])

        context['num_priority'] = prog.priorityLimit()
        context['num_star'] = int(Tag.getProgramTag("num_stars", program = prog))
        context['min_classes'] = int(Tag.getProgramTag("twophase_min_classes", program=prog, default=0))

        for i in range(len(timeslots)):
            timeslot = timeslots[i]
            if prevTimeSlot is not None:
                if not Event.contiguous(prevTimeSlot, timeslot):
                    blockCount += 1

            if timeslot.id in timeslot_dict:
                priority_dict = timeslot_dict[timeslot.id]
            else:
                priority_dict = {}
            temp_list = []
            for i in range(1, context['num_priority'] + 1):
                priority_name = 'Priority/%s' % i
                reg_type, created = RegistrationType.objects.get_or_create(name = priority_name, category = "student")
                if priority_name in priority_dict:
                    temp_list.append((reg_type, priority_dict[priority_name]))
                else:
                    temp_list.append((reg_type, ""))
            priority_list = temp_list
            star_count = 0
            if timeslot.id in star_counts:
                star_count = star_counts[timeslot.id]
            schedule.append((timeslot, priority_list, blockCount + 1, star_count, float(star_count)/context['num_star']*100))

            prevTimeSlot = timeslot

        context['timeslots'] = schedule
        context['is_confirmed'] = self.isCompleted()
        context['twophase_closes'] = self.end_date

        return render_to_response(
            self.baseDir()+'studentregtwophase.html', request, context)

    def catalog_context(self, request, tl, one, two, module, extra, prog):
        """
        Builds context specific to the catalog. Used by all views which render
        the catalog. This is not a view in itself.
        """
        # Fail loudly if the JSON Data Module isn't enabled.
        if not prog.hasModule('JSONDataModule'):
            raise ESPError(
                "The Two-Phase Student Registration module requires the "
                "'JSON Data Module' to also be enabled for this program, "
                "but it isn't. Please tell an admin to add the JSON Data "
                "Module to this program's modules and try again.", log=False)

        context = {}
        # FIXME(gkanwar): This is a terrible hack, we should find a better way
        # to filter out certain categories of classes
        context['open_class_category_id'] = prog.open_class_category.id
        lunch_category = ClassCategories.get_lunch()
        if lunch_category:
            context['lunch_category_id'] = lunch_category.id
        else:
            context['lunch_category_id'] = -1
        return context

    @aux_call
    @no_auth
    def view_classes(self, request, tl, one, two, module, extra, prog):
        """
        Displays a filterable catalog that anyone can view.
        """
        # get choices for filtering options
        context = {}

        def group_columns(items):
            # collect into groups of 5
            cols = []
            for i, item in enumerate(items):
                if i % 5 == 0:
                    col = []
                    cols.append(col)
                col.append(item)
            return cols

        category_choices = []
        for category in prog.class_categories.all():
            if category.is_lunch:
                continue
            category_choices.append((category.id, category.category))
        context['category_choices'] = group_columns(category_choices)

        grade_choices = []
        grade_choices.append(('ALL', 'All'))
        for grade in range(prog.grade_min, prog.grade_max + 1):
            grade_choices.append((grade, grade))
        context['grade_choices'] = group_columns(grade_choices)

        catalog_context = self.catalog_context(
            request, tl, one, two, module, extra, prog)
        context.update(catalog_context)

        return render_to_response(self.baseDir() + 'view_classes.html', request, context)

    @aux_call
    @needs_student_in_grade
    @meets_deadline('/Classes/Lottery')
    @meets_cap
    def mark_classes(self, request, tl, one, two, module, extra, prog):
        """
        Displays a filterable catalog which allows starring classes that the
        user is interested in.
        """
        # get choices for filtering options
        context = {}

        def group_columns(items):
            # collect into groups of 5
            cols = []
            for i, item in enumerate(items):
                if i % 5 == 0:
                    col = []
                    cols.append(col)
                col.append(item)
            return cols

        category_choices = []
        for category in prog.class_categories.all():
            if category.is_lunch:
                continue
            category_choices.append((category.id, category.category))
        context['category_choices'] = group_columns(category_choices)

        catalog_context = self.catalog_context(
            request, tl, one, two, module, extra, prog)
        context.update(catalog_context)

        return render_to_response(self.baseDir() + 'mark_classes.html', request, context)

    @aux_call
    @needs_student_in_grade
    @meets_deadline('/Classes/Lottery')
    @meets_cap
    def mark_classes_interested(self, request, tl, one, two, module, extra, prog):
        """
        Saves the set of classes marked as interested by the student.

        Ex: request.POST['json_data'] = {
            'interested': [1,5,3,9],
            'not_interested': [4,6,10]
        }
        """
        if not 'json_data' in request.POST:
            return HttpResponseBadRequest('JSON data not included in request.')
        try:
            json_data = json.loads(request.POST['json_data'])
        except ValueError:
            return HttpResponseBadRequest('JSON data mis-formatted.')
        if not isinstance(json_data, dict) or \
           not isinstance(json_data.get('interested'), list) or \
           not isinstance(json_data.get('not_interested'), list):
            return HttpResponseBadRequest('JSON data mis-formatted.')
        interested = [_parse_json_id(x) for x in json_data['interested']]
        not_interested = [_parse_json_id(x) for x in json_data['not_interested']]
        if None in interested or None in not_interested:
            return HttpResponseBadRequest('JSON data mis-formatted.')

        # Determine which of the given class ids are valid
        valid_classes = ClassSubject.objects.filter(
            pk__in=interested,
            parent_program=prog,
            status__gte=0,
            grade_min__lte=request.user.getGrade(prog),
            grade_max__gte=request.user.getGrade(prog))
        # Unexpire any matching SSIs that exist already (to avoid
        # creating duplicate objects).
        to_unexpire = StudentSubjectInterest.objects.filter(
            user=request.user,
            subject__in=valid_classes)
        to_unexpire.update(end_date=None)
        # Determine which valid ids haven't had SSIs created yet
        # and bulk create those objects.
        valid_ids = valid_classes.values_list('pk', flat=True)
        existing_ids = to_unexpire.values_list('subject__pk', flat=True)
        to_create_ids = set(valid_ids) - set(existing_ids)
        StudentSubjectInterest.objects.bulk_create([
            StudentSubjectInterest(
                user=request.user,
                subject_id=subj_id)
            for subj_id in to_create_ids])
        # Expire any matching SSIs that are in 'not_interested'
        to_expire = StudentSubjectInterest.objects.filter(
            user=request.user,
            subject__pk__in=not_interested)
        to_expire.update(end_date=datetime.datetime.now())

        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            return HttpResponse()
        else:
            return self.goToCore(tl)

    @aux_call
    @needs_student_in_grade
    @meets_deadline('/Classes/Lottery')
    @meets_cap
    def rank_classes(self, request, tl, one, two, module, extra, prog):
        """
        Displays a filterable catalog including only class subjects for which
        the student has a StudentSubjectInterest. The sticky on top
        of the catalog lets the student order the top N priorities of classes
        for this particular timeslot. The timeslot is specified through extra.
        """
        try:
            timeslot = Event.objects.get(pk=int(extra), program=prog)
        except (TypeError, ValueError, Event.DoesNotExist) as e:
            raise Http404
        context = dict()
        context['timeslot'] = timeslot
        context['num_priorities'] = prog.priorityLimit()
        context['priorities'] = []
        for rel_index in range(1, prog.priorityLimit()+1):
            rel_name = 'Priority/%s' % rel_index
            rel, created = RegistrationType.objects.get_or_create(
                name=rel_name, category='student')
            context['priorities'].append((rel_index, rel))

        catalog_context = self.catalog_context(
            request, tl, one, two, module, extra, prog)
        context.update(catalog_context)

        return render_to_response(
            self.baseDir() + 'rank_classes.html', request, context)

    @aux_call
    @needs_student_in_grade
    @meets_deadline('/Classes/Lottery')
    @meets_cap
    def save_priorities(self, request, tl, one, two, module, extra, prog):
        """
        Saves the priority preferences for student registration phase 2.
        """
        if not 'json_data' in request.POST:
            return HttpResponseBadRequest('JSON data not included in request.')
        try:
            json_data = json.loads(request.POST['json_data'])
        except ValueError:
            return HttpResponseBadRequest('JSON data mis-formatted.')
        if not isinstance(json_data, dict):
            return HttpResponseBadRequest('JSON data mis-formatted.')
        try:
            [timeslot_id] = list(json_data.keys())
        except ValueError:
            return HttpResponseBadRequest('JSON data mis-formatted.')
        if not isinstance(json_data[timeslot_id], dict):
            return HttpResponseBadRequest('JSON data mis-formatted.')

        timeslot = filter_by_id(
            Event.objects.all(), timeslot_id, program=prog).first()
        if timeslot is None:
            return HttpResponseBadRequest('JSON data mis-formatted.')
        # Check every rank and class id before saving anything, so a bad one
        # doesn't leave the earlier ranks half-saved.
        valid_ranks = {str(i) for i in range(1, prog.priorityLimit() + 1)}
        choices = []
        for rel_index, cls_id in json_data[timeslot_id].items():
            if rel_index not in valid_ranks:
                return HttpResponseBadRequest('JSON data mis-formatted.')
            try:
                rel = RegistrationType.objects.get(
                    name='Priority/%s' % rel_index, category='student')
            except RegistrationType.DoesNotExist:
                return HttpResponseBadRequest('JSON data mis-formatted.')
            if cls_id != '':
                cls_id = _parse_json_id(cls_id)
                if cls_id is None:
                    return HttpResponseBadRequest('JSON data mis-formatted.')
            choices.append((rel, cls_id))

        for rel, cls_id in choices:
            # Pull up any registrations that exist (including expired ones)
            srs = StudentRegistration.objects.annotate(
                Min('section__meeting_times__start'))
            srs = srs.filter(
                user=request.user,
                section__parent_class__parent_program=prog,
                section__meeting_times__start__min=timeslot.start,
                relationship=rel)

            if cls_id == '':
                # Blank: nothing selected, expire existing registrations
                for sr in srs:
                    sr.expire()
                continue

            # Parallel sections: prefer an approved one, then the lowest id.
            sec = ClassSection.objects.annotate(Min('meeting_times__start'))
            sec = sec.filter(parent_class=cls_id,
                             parent_class__parent_program=prog,
                             meeting_times__start__min=timeslot.start)
            sec = sec.order_by('-status', 'id').first()
            if sec is None:
                logger.warning("Could not save priority for class %s in "
                               "timeblock %s", cls_id, timeslot_id)
                continue
            # sanity checks
            if (not sec.status > 0 or not sec.parent_class.status > 0):
                logger.warning("Class '%s' was not approved.  Not letting "
                               "user '%s' register.", sec, request.user)
                continue
            if (not sec.parent_class.grade_min <= request.user.getGrade(prog)
                or not sec.parent_class.grade_max >= request.user.getGrade(prog)):
                logger.warning("User '%s' not in class grade range; not "
                               "letting them register.", request.user)
                continue

            if not srs.exists():
                # Create a new registration
                sr = StudentRegistration(
                    user=request.user,
                    relationship=rel)
            else:
                # Keep the oldest StudentRegistration, expire the others.
                # Order and evaluate the queryset once so the row we keep
                # can't also be one of the rows we expire.
                sr, *duplicates = srs.order_by('id')
                for duplicate in duplicates:
                    duplicate.expire()

            # Always use the chosen section; the old one may be unapproved.
            sr.section = sec
            sr.unexpire(save=False)
            sr.save()

        return self.goToCore(tl)

    @aux_call
    @needs_student_in_grade
    @meets_deadline('/Classes/Lottery')
    @meets_cap
    def confirm_registration(self, request, tl, one, two, module, extra, prog):
        """
        Confirms the student's lottery preferences. Creates a twophase_reg_done
        Record, sends a confirmation email, and shows a confirmation page.
        """
        if request.method != 'POST':
            return self.goToCore(tl)

        # Gather the student's current preferences for the confirmation page/email
        priority_regs = StudentRegistration.valid_objects().filter(
            user=request.user,
            relationship__name__startswith='Priority',
            section__parent_class__parent_program=prog,
        )
        priority_regs = priority_regs.select_related(
            'relationship', 'section', 'section__parent_class').prefetch_related('section__meeting_times')

        # Build timeslot -> priority list mapping
        timeslot_dict = {}
        for student_reg in priority_regs:
            rel = student_reg.relationship.name
            title = student_reg.section.parent_class.title
            sec = student_reg.section

            # Using sorting to avoid an extra DB query per section.
            times = list(sec.meeting_times.all())
            times.sort(key=lambda t: t.start)

            if len(times) == 0:
                continue
            timeslot = times[0]
            if timeslot.id not in timeslot_dict:
                timeslot_dict[timeslot.id] = {'timeslot': timeslot, 'priorities': {}}
            timeslot_dict[timeslot.id]['priorities'][rel] = title

        # Get starred classes
        interests = StudentSubjectInterest.valid_objects().filter(
            user=request.user, subject__parent_program=prog)
        interests = interests.select_related('subject')
        starred_classes = [interest.subject.title for interest in interests]

        # Check optional minimum class requirement
        min_classes = int(Tag.getProgramTag("twophase_min_classes", program=prog, default=0))
        total_classes = len(starred_classes)
        if min_classes > 0 and total_classes < min_classes:
            messages.error(
                request,
                'You must star at least %d classes before submitting your preferences. '
                'You currently have %d starred.' % (min_classes, total_classes)
            )
            return self.goToCore(tl)

        # Build sorted schedule for display
        num_priority = prog.priorityLimit()
        schedule = []
        timeslots = prog.getTimeSlots(types=['Class Time Block', 'Compulsory'])
        for timeslot in timeslots:
            # Get any existing priorities for this timeslot; default to none
            entry = timeslot_dict.get(timeslot.id, {'priorities': {}})
            priorities = []
            for i in range(1, num_priority + 1):
                priority_name = 'Priority/%s' % i
                if priority_name in entry['priorities']:
                    priorities.append(('Priority %s' % i, entry['priorities'][priority_name]))
                else:
                    priorities.append(('Priority %s' % i, '(not set)'))
            schedule.append((timeslot, priorities))

        # Create or update the twophase_reg_done Record
        rt = RecordType.objects.get(name="twophase_reg_done")
        Record.objects.get_or_create(
            user=request.user,
            event=rt,
            program=prog,
        )
        # The step is done now, so don't show the "required" banner set before this ran
        request.mod_required = False

        # Send confirmation email
        self.send_confirmation_email(request.user, schedule, starred_classes)

        context = {
            'program': prog,
            'schedule': schedule,
            'starred_classes': starred_classes,
            'num_starred': len(starred_classes),
        }

        return render_to_response(
            self.baseDir() + 'confirmation.html', request, context)

    def send_confirmation_email(self, student, schedule, starred_classes):
        """Send a confirmation email with the student's lottery preferences."""
        email_title = 'Lottery Preferences Confirmation for %s: %s' % (
            self.program.niceName(), student.name())
        email_from = '%s Registration System <server@%s>' % (
            self.program.program_type, settings.EMAIL_HOST_SENDER)
        email_context = {
            'student': student,
            'program': self.program,
            'schedule': schedule,
            'starred_classes': starred_classes,
            'curtime': datetime.datetime.now(),
            'DEFAULT_HOST': settings.DEFAULT_HOST,
        }
        email_contents = render_to_string(
            'program/modules/studentregtwophase/confirmation_email.txt',
            email_context)
        email_to = [student.get_email_sendto_address()]
        send_mail(email_title, email_contents, email_from, email_to, False)

    class Meta:
        proxy = True
        app_label = 'modules'
