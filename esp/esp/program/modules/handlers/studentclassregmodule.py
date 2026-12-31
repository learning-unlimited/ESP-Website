__author__    = "Individual contributors (see AUTHORS file)"
__date__      = "$DATE$"
__rev__       = "$REV$"
__license__   = "AGPL v.3"
__copyright__ = """
This file is part of the ESP Web Site
Copyright (c) 2008 by the individual contributors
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

import json
import logging
logger = logging.getLogger(__name__)
from datetime import datetime
from decimal import Decimal

from django.contrib.auth.models import User
from django.db import transaction
from django.db.models.query import Q, QuerySet
from django.shortcuts import get_object_or_404
from django.http import HttpResponse, Http404
from django.utils.decorators import method_decorator
from django.views.decorators.vary import vary_on_cookie
from django.utils.safestring import mark_safe

from esp.program.modules.base import ProgramModuleObj, needs_student_in_grade, meets_deadline, meets_any_deadline, aux_call, meets_cap, no_auth, list_extensions, render_deadline_for_tl
from esp.program.modules.admin_search import AdminSearchEntry, SEARCH_CATEGORY_CLASSES

from esp.program.controllers.studentclassregmodule import RegistrationTypeController as RTC
from esp.program.models  import ClassSubject, ClassSection, ClassCategories, RegistrationProfile, Program, StudentRegistration, StudentSubjectInterest, autocorrect_schedule, schedule_change_blockers, unmet_requirements
from esp.program.models.class_ import CATALOG_UNSORTABLE_FIELDS, parse_catalog_sort_fields, unresolvable_catalog_sort_fields
from esp.utils.web import render_to_response
from esp.middleware      import ESPError, ESPError_NoLog
from django.contrib import messages
from esp.qsd.models      import QuasiStaticData
from esp.users.models    import ESPUser, Permission
from esp.tagdict.models  import Tag
from esp.utils.no_autocookie import disable_csrf_cookie_update
from esp.cal.models import Event, EventType
from esp.program.templatetags.class_render import render_class_direct
from esp.middleware.threadlocalrequest import get_current_request
from esp.utils.query_utils import nest_Q
from esp.utils.ids import filter_by_id, parse_id

def json_encode(obj):
    if isinstance(obj, ClassSubject):
        return { 'id': obj.id,
                 'title': obj.title,
                 'parent_program': obj.parent_program_id,
                 'category': obj.category,
                 'class_info': obj.class_info,
#                 'allow_lateness': obj.allow_lateness,
                 'grade_min': obj.grade_min,
                 'grade_max': obj.grade_max,
                 'class_size_min': obj.class_size_min,
                 'class_size_max': obj.class_size_max,
                 'schedule': obj.schedule,
                 'prereqs': obj.prereqs,
#                 'requested_special_resources': obj.requested_special_resources,
#                 'directors_notes': obj.directors_notes,
#                 'requested_room': obj.requested_room,
                 'session_count': obj.session_count,
                 'num_students': obj.num_students(),
                 'teachers': obj._teachers,
                 'get_sections': obj._sections,
                 'num_questions': obj.numStudentAppQuestions()
                 }
    elif isinstance(obj, ClassSection):
        return { 'id': obj.id,
                 'status': obj.status,
                 'duration': obj.duration,
                 'get_meeting_times': sorted(list(obj.get_meeting_times()), key=lambda e: e.start),
                 'num_students': obj.num_students(),
                 'capacity': obj.capacity
                 }
    elif isinstance(obj, ClassCategories):
        return { 'id': obj.id,
                 'category': obj.category,
                 'symbol': obj.symbol
                 }
    elif isinstance(obj, Event):
        return { 'id': obj.id,
                 'program': obj.program_id,
                 'start': obj.start,
                 'end': obj.end,
                 'short_description': obj.description,
                 'event_type': obj.event_type,
                 'priority': obj.priority,
                 }
    elif isinstance(obj, EventType):
        return { 'id': obj.id,
                 'description': obj.description
                 }
    elif isinstance(obj, User):
        return { 'id': obj.id,
                 'first_name': obj.first_name,
                 'last_name': obj.last_name,
                 'username': obj.username,
                 }
    elif isinstance(obj, Decimal):
        return str(obj)
    elif isinstance(obj, datetime):
        return obj.strftime('%Y-%m-%dT%H:%M:%S')
    else:
        raise TypeError(repr(obj) + " is not JSON serializable")

# How long the public catalog responses may be cached.  Closing the
# Student/Catalog deadline only takes effect once these have expired in
# browser and shared caches, so keep it short.
CATALOG_CACHE_MAX_AGE = 120

# student class picker module
class ScheduleConstraintError(ESPError_NoLog):
    """ A schedule change that an enforced constraint does not allow. """
    pass

def check_schedule_constraints(request, prog, add_sections=(), remove_sections=(), webapp=False):
    """ Refuse a schedule change that an enforced constraint does not allow.
    Taking a class on is judged on repairability. Onsite-morphed admins are exempt.
    """
    if getattr(request.user, 'onsite_local', False):
        return
    blocked = schedule_change_blockers(request.user, prog, add_sections=add_sections,
                                       remove_sections=remove_sections, webapp=webapp)
    if blocked:
        raise ScheduleConstraintError("This change would leave your schedule in violation of "
                                      f"the requirement that you {blocked[0]}.")

def apply_schedule_autocorrect(request, prog, webapp=False):
    """ Repair whatever an autocorrecting constraint is missing, remembering
    what was added so the schedule can say so. """
    added = autocorrect_schedule(request.user, prog, webapp=webapp)
    if added:
        request.autocorrected_sections = getattr(request, 'autocorrected_sections', []) + added
    return added

def report_schedule_autocorrect(request):
    """ Say what was added on the next page, for views that redirect instead
    of rendering the schedule themselves. """
    for section in getattr(request, 'autocorrected_sections', []):
        messages.success(request, f"We updated your schedule: {section.title()} was added at "
                                  f"{', '.join(section.friendly_times())}, so that your schedule "
                                  "meets the program's requirements.")

class StudentClassRegModule(ProgramModuleObj):
    doc = """Allows students to directly enroll in classes."""
    permission_types = ('Student/Classes',)
    view_only_outside_window = True

    @classmethod
    def module_properties(cls):
        return [ {
            "admin_title": "Student Class Registration",
            "link_title": "Sign up for Classes",
            "module_type": "learn",
            "seq": 10,
            "inline_template": "classlist.html",
            "required": True,
            "choosable": 1
            }]

    @classmethod
    def get_admin_search_entry(cls, program, tl, view_name, pmo):
        if tl != "learn" or view_name != "catalog":
            return None
        base = program.getUrlBase()
        return AdminSearchEntry(
            id="learn_catalog",
            url="/learn/%s/catalog" % base,
            title="Student Catalog",
            # Grouped under the dashboard section where the "Catalog" button appears in directory.html.
            category=SEARCH_CATEGORY_CLASSES,
            keywords=["catalog", "classes", "student view"],
        )

    @property
    def scrmi(self):
        return self.program.studentclassregmoduleinfo

    def students(self, QObject = False):

        Enrolled = Q(studentregistration__relationship__name='Enrolled')
        Par = Q(studentregistration__section__parent_class__parent_program=self.program)
        Unexpired = nest_Q(StudentRegistration.is_valid_qobject(), 'studentregistration')
        if len(self.program.dates()) == 0: # If current program doesn't have dates set yet, there are no past programs
            past_programs = []
        else:
            past_programs = [x for x in Program.objects.all()
                             if len(x.dates()) > 0 and x.dates()[0] < self.program.dates()[0]]
        Past = Q(studentregistration__section__parent_class__parent_program__in=past_programs)

        # Force Django to generate two subqueries without joining SRs to SSIs,
        # as efficiently as possible since it's still a big query.
        sr_ids = StudentRegistration.valid_objects().filter(
            section__parent_class__parent_program=self.program
        ).values('user').distinct()
        ssi_ids = StudentSubjectInterest.valid_objects().filter(
            subject__parent_program=self.program).values('user').distinct()
        Q_classreg = Q(id__in = sr_ids) | Q(id__in = ssi_ids)
        # For past events, we want the query to be solely user based
        # so events don't have to be BOTH current and past simultaneously for combo lists
        past_enrolled_users = ESPUser.objects.filter(Enrolled & Past).values('id').distinct()
        Q_enrolled_past = Q(id__in=past_enrolled_users)
        Q_enrolled = Enrolled & Par & Unexpired
        Q_attended_past_temp = Q(record__event__name= "attended", record__program__in=past_programs)
        past_attended_users = ESPUser.objects.filter(Q_attended_past_temp).values('id').distinct()
        Q_attended_past = Q(id__in=past_attended_users)

        qobjects = {
            'enrolled': Q_enrolled,
            'classreg': Q_classreg,
            'enrolled_past': Q_enrolled_past,
            'attended_past': Q_attended_past
        }

        if QObject:
            return qobjects

        else:
            return {k: ESPUser.objects.filter(v).distinct()
                    for k, v in qobjects.items()}

    def studentDesc(self):
        #   Label these heading nicely like the user registration form
        role_choices = ESPUser.getAllUserTypes()
        role_dict = {}
        for item in role_choices:
            role_dict[item[0]] = item[1]

        return {'classreg': """Students who signed up for at least one class""",
                'enrolled': """Students who are enrolled in at least one class""",
                'enrolled_past': """Students who have enrolled in a past program""",
                'attended_past': """Students who have attended a past program"""}

    def isCompleted(self, user=None):
        user = self._resolve_user(user)
        # Before the module opens, saved class lottery preferences aren't classes yet
        verbs = ['Enrolled'] if self.start_date and self.start_date > datetime.now() else None
        return user.getSectionsFromProgram(self.program, verbs=verbs).exclude(
            parent_class__category__is_lunch=True).exists()

    def opens_at(self, user=None):
        """When class registration opens for the user: the module's own start,
        or their next Student/Classes deadline's if that is later."""
        user = self._resolve_user(user)
        if Permission.user_has_perm(user, 'Student/Classes', program=self.program):
            return self.start_date
        starts = Permission.q_permissions_on_program(
            Q(user=user) | Q(user=None), 'Student/Classes', self.program, is_valid=False,
        ).filter(start_date__gt=datetime.now()).order_by('start_date').values_list('start_date', flat=True).distinct()
        next_deadline = next((start for start in starts if Permission.user_has_perm(
            user, 'Student/Classes', program=self.program, when=start)), None)
        return max(filter(None, [self.start_date, next_deadline]), default=None)

    def opens_later(self, user=None):
        """opens_at() if that is still to come, otherwise None."""
        opens = self.opens_at(user)
        return opens if opens and opens > datetime.now() else None

    def omits_schedule_intro(self):
        """Whether to leave out the text above the schedule: outside the module's window or before the student's
        deadline opens, the default text (about adding classes and confirming) doesn't apply, but text the
        program wrote may."""
        if not (self.view_only or self.opens_later()):
            return False
        url = QuasiStaticData.prog_qsd_url(self.program, 'class_schedule_header_text')
        return QuasiStaticData.objects.get_by_url(url) is None

    def makeSelfCheckinLink(self):
        if self.deadline_met():
            text = self.module.link_title
        else:
            text = "Class changes is currently closed, please contact the admin team to register for classes"
        link = '<a href="%sstudentonsite" title="%s" class="vModuleLink" >%s</a>' % \
            (self.program.get_learn_url(), text, text)
        return mark_safe(link)

    def deadline_met(self, extension=None):
        #   Allow default extension to be overridden if necessary
        if extension is not None:
            return super().deadline_met(extension)
        else:
            return not self.view_only and super().deadline_met('/Classes')

    def deadline_met_or_lottery_open(self, extension=None):
        #   Allow default extension to be overridden if necessary
        if extension is not None:
            return self.deadline_met(extension)
        else:
            return not self.view_only and (self.deadline_met(extension) or
                                           super().deadline_met('/Classes/Lottery'))

    def _catalog_deadline_closed(self, prog):
        """Return True if a Student/Catalog deadline exists and is currently closed."""
        deadlines = list(Permission.objects.filter(
            permission_type='Student/Catalog',
            program=prog,
            user__isnull=True,
        ))
        # If no deadline is configured, keep catalog endpoints open.
        if not deadlines:
            return False
        # If any deadline is valid, the catalog is open.
        return not any(deadline.is_valid() for deadline in deadlines)

    def _may_view_closed_catalog(self, request):
        """Return True if this user may see the catalog while it is closed."""
        # Only consulted once the deadline is known to be closed, so the open
        # (publicly cached) path never reads request.user or the session.
        return request.user.isAdmin(self.program)

    @staticmethod
    def _catalog_cache_control(closed):
        """Return the Cache-Control header for a catalog response."""
        # A closed catalog is only ever served to an admin, so it must not be
        # stored in a shared cache and handed to students afterwards.
        if closed:
            return 'no-store'
        return 'public, max-age=%d' % CATALOG_CACHE_MAX_AGE

    def prepare(self, context=None):
        if context is None:
            context = {}
        user = get_current_request().user
        program = self.program
        scrmi = self.program.studentclassregmoduleinfo
        if self.view_only and not self.has_ended():
            # Before the module opens, saved class lottery preferences aren't classes yet
            context = self.prepare_static(user, program, context=context, scrm = self, verbs=['Enrolled'])
            context['allow_removal'] = False
            return context
        return self.prepare_static(user, program, context=context, scrm = self)

    @staticmethod
    def prepare_static(user, program, context=None, scrm = "", verbs=None):
        if context is None:
            context = {}
        from esp.program.controllers.studentclassregmodule import RegistrationTypeController as RTC
        if verbs is None:
            verbs = RTC.getVisibleRegistrationTypeNames(prog=program)
        regProf = RegistrationProfile.getLastForProgram(user, program)
        timeslots = program.getTimeSlots(types=['Class Time Block', 'Compulsory'])
        classList = ClassSection.prefetch_catalog_data(regProf.preregistered_classes(verbs=verbs))

        prevTimeSlot = None
        blockCount = 0

        is_onsite = user.isOnsite(program)
        scrmi = program.studentclassregmoduleinfo

        #   Filter out volunteer timeslots
        timeslots = [x for x in timeslots if x.event_type.description != 'Volunteer']

        schedule = []
        timeslot_dict = {}
        # Use program-specific tolerance for determining contiguous timeblocks,
        # falling back to Event.contiguous default (20 minutes) if unavailable.
        contiguous_tolerance = Tag.getProgramTag('timeblock_contiguous_tolerance', program=program, default=20)
        try:
            contiguous_tolerance = int(contiguous_tolerance)
        except (ValueError, TypeError):
            contiguous_tolerance = 20

        for sec in classList:
            #   Get the verbs all the time in order for the schedule to show
            #   the student's detailed enrollment status.  (Performance hit, I know.)
            #   - Michael P, 6/23/2009
            #   if scrmi.use_priority:
            sec.verbs = sec.getRegVerbs(user, allowed_verbs=verbs)
            sec.verb_names = [v.name for v in sec.verbs]
            sec.is_enrolled = True if "Enrolled" in sec.verb_names else False

            # Track contiguous groups per section so we only mark later
            # contiguous blocks as "continued". Non-contiguous recurring
            # meetings (e.g. Mon+Wed) should each be treated as a first meeting.
            previous_meeting_time = None
            first_entry_in_group = None

            for mt in sec.get_meeting_times().order_by('start'):
                first_meeting_time = (
                    previous_meeting_time is None or
                    not Event.contiguous(previous_meeting_time, mt, tol=contiguous_tolerance)
                )
                if first_meeting_time:
                    section_dict = {'section': sec, 'first_meeting_time': True, 'meeting_span': 1}
                    first_entry_in_group = section_dict
                else:
                    section_dict = {'section': sec, 'first_meeting_time': False, 'meeting_span': 0}
                    first_entry_in_group['meeting_span'] += 1
                if mt.id in timeslot_dict:
                    timeslot_dict[mt.id].append(section_dict)
                else:
                    timeslot_dict[mt.id] = [section_dict]
                previous_meeting_time = mt

        for i in range(len(timeslots)):
            timeslot = timeslots[i]
            daybreak = False
            if prevTimeSlot is not None:
                if not Event.contiguous(prevTimeSlot, timeslot):
                    blockCount += 1
                    daybreak = True

            if timeslot.id in timeslot_dict:
                cls_list = timeslot_dict[timeslot.id]
                doesnt_have_enrollment = not any(sec['section'].is_enrolled
                                                 for sec in cls_list)
                schedule.append((timeslot, cls_list, blockCount + 1,
                                 doesnt_have_enrollment))
            else:
                schedule.append((timeslot, [], blockCount + 1, False))

            prevTimeSlot = timeslot

        context['num_classes'] = len(classList)
        context['timeslots'] = schedule
        context['use_priority'] = scrmi.use_priority
        context['unmet_requirements'] = unmet_requirements(user, program)
        context['autocorrected_sections'] = getattr(get_current_request(), 'autocorrected_sections', [])
        if scrm:
            context['allow_removal'] = scrm.deadline_met('/Removal')

        return context

    @aux_call
    @needs_student_in_grade
    def ajax_schedule(self, request, tl, one, two, module, extra, prog):
        import json as json
        from django.template.loader import render_to_string
        context = self.prepare({})
        context['prog'] = self.program
        context['one'] = one
        context['two'] = two
        context['reg_open'] = bool(Permission.user_has_perm(request.user, {'learn':'Student','teach':'Teacher'}[tl]+"/Classes", prog))

        schedule_str = render_to_string('users/student_schedule_inline.html', context)

        remove_links = []
        if context.get('allow_removal'):
            url_base = self.program.getUrlBase()
            for entry in context['timeslots']:
                timeslot, cls_list = entry[0], entry[1]
                for cls in cls_list:
                    remove_links.append({
                        'id': 'remove_%d_%d' % (timeslot.id, cls['section'].id),
                        'url': '/learn/%s/ajax_clearslot/%d?sec_id=%d' % (
                            url_base, timeslot.id, cls['section'].id),
                    })

        json_data = {
            'student_schedule_html': schedule_str,
            'links': remove_links,
            'callbacks': [{
                'name': 'student_schedule',
                'args': [{
                    'reg_open': context['reg_open'],
                    'onsite_local': bool(getattr(request.user, 'onsite_local', False)),
                }],
            }],
        }

        #   Look at the 'extra' data and act appropriately:
        #   -   List, query set, or comma-separated ID list of class sections:
        #       Add the buttons for those class sections to the returned data.
        #   -   String 'all':
        #       Add the buttons for all of the student's class sections to the returned data
        #   -   Anything else:
        #       Don't do anything.
        #   Rewrite registration button if a particular section was named.  (It will be in extra).
        sec_ids = []
        if extra == 'all':
            # TODO(benkraft): this branch of the if was broken for 5 years and
            # nobody noticed, so we may be able to remove it entirely.
            sec_ids = self.user.getSections(self.program).values_list('id', flat=True)
        elif isinstance(extra, list) or isinstance(extra, QuerySet):
            sec_ids = list(extra)
        else:
            try:
                sec_ids = [int(x) for x in extra.split(',')]
            except (ValueError, TypeError, AttributeError):
                pass

        for sec_id in sec_ids:
            try:
                section = ClassSection.objects.get(id=sec_id)
                cls = section.parent_class
                button_context = {'sec': section, 'cls': cls}
                if section in request.user.getEnrolledSections(self.program):
                    button_context['label'] = 'Registered!'
                    button_context['disabled'] = True
                addbutton_str1 = render_to_string(self.baseDir()+'addbutton_fillslot.html', button_context)
                addbutton_str2 = render_to_string(self.baseDir()+'addbutton_catalog.html', button_context)
                json_data['addbutton_fillslot_sec%d_html' % sec_id] = addbutton_str1
                json_data['addbutton_catalog_sec%d_html' % sec_id] = addbutton_str2
            except ClassSection.DoesNotExist:
                # Section doesn't exist, skip it
                continue
            except Exception:
                return HttpResponse(
                    json.dumps({'status': 200, 'error': 'Encountered an error retrieving updated buttons.'}),
                    content_type='application/json'
                )

        return HttpResponse(json.dumps(json_data), content_type='application/json')

    @staticmethod
    def addclass_logic(request, tl, one, two, module, extra, prog, webapp=False):
        """ Pre-register the student for the class section in POST['section_id'].
            Return True if there are no errors.
        """
        scrmi = prog.studentclassregmoduleinfo

        #   Explicitly set the user's onsiteness, since we refer to it soon.
        if not hasattr(request.user, "onsite_local"):
            request.user.onsite_local = False

        try:
            classid = int(request.POST['class_id'])
            sectionid = int(request.POST['section_id'])
        except (KeyError, ValueError, TypeError):
            raise ESPError("We've lost track of your chosen class's ID!  Please try again; make sure that you've clicked the \"Add Class\" button, rather than just typing in a URL.  Also, please make sure that your Web browser has JavaScript enabled.", log=False)

        with transaction.atomic():
            #   Validate that the section belongs to the expected class and program
            #   while still taking a row lock, so concurrent registrations serialize
            #   on the capacity checks below.
            section = get_object_or_404(
                ClassSection.objects.select_for_update(),
                id=sectionid,
                parent_class__id=classid,
                parent_class__parent_program=prog,
            )
            section_error = section.cannotAdd(request.user, scrmi.enforce_max, webapp=webapp)
            if not scrmi.use_priority:
                error = section_error
            if scrmi.use_priority or not section_error:
                cobj = ClassSubject.objects.select_for_update().get(id=classid)
                cobj_error = cobj.cannotAdd(request.user, scrmi.enforce_max, webapp=webapp)
                error = cobj_error or section_error

            if not error and not request.user.onsite_local:
                blocked = schedule_change_blockers(request.user, prog, add_sections=[section],
                                                   webapp=webapp)
                if blocked:
                    raise ScheduleConstraintError(
                        f"Adding {section.title()} to your schedule would leave you no way to "
                        f"{blocked[0]}.")

            if scrmi.use_priority:
                priority = request.user.getRegistrationPriority(prog, section.meeting_times.all())
            else:
                priority = 1

            if error and not request.user.onsite_local:
                raise ESPError(error, log=False)

            #   Desired priority level is 1 above current max
            if section.preregister_student(request.user, request.user.onsite_local, priority, webapp=webapp):
                apply_schedule_autocorrect(request, prog, webapp=webapp)
                return True
            else:
                raise ESPError('According to our latest information, this class is full. Please go back and choose another class.', log=False)

    @aux_call
    @needs_student_in_grade
    @meets_deadline('/Classes')
    @meets_cap
    def addclass(self, request, tl, one, two, module, extra, prog):
        """ Preregister a student for the specified class, then return to the studentreg page """
        from django.db import transaction
        try:
            if request.POST.get('force_replace') == 'true':
                with transaction.atomic():
                    sectionid = request.POST.get('section_id')
                    if sectionid:
                        section = ClassSection.objects.filter(id=sectionid, parent_class__parent_program=prog).first()
                        if section:
                            conflicts = section.get_conflicts(request.user)
                            verbs = RTC.getVisibleRegistrationTypeNames(prog)
                            check_schedule_constraints(request, prog, add_sections=[section],
                                                       remove_sections=conflicts)
                            for conflict in conflicts:
                                conflict.unpreregister_student(request.user, verbs)
                    success = self.addclass_logic(request, tl, one, two, module, extra, prog)
                    if not success:
                        transaction.set_rollback(True)
            else:
                success = self.addclass_logic(request, tl, one, two, module, extra, prog)

            if success:
                report_schedule_autocorrect(request)
                return self.goToCore(tl)

        except ScheduleConstraintError as inst:
            messages.error(request, str(inst))
            return self.goToCore(tl)

        except ESPError_NoLog as inst:
            # Check for schedule conflicts
            error_msg = str(inst)
            if 'conflict' in error_msg.lower():
                sectionid = request.POST.get('section_id')
                classid = request.POST.get('class_id')
                if sectionid:
                    try:
                        section = ClassSection.objects.get(id=sectionid, parent_class__parent_program=prog)
                        conflicts = section.get_conflicts(request.user)
                        if conflicts:
                            conflict_titles = ", ".join([str(c.title()) for c in conflicts])
                            confirm_msg = "This class conflicts with your schedule! If you add this class, you will be removed from %s. Do you want to proceed?" % conflict_titles

                            context = {'program': prog, 'user': request.user, 'one': one, 'two': two}
                            context['confirm_msg'] = confirm_msg
                            context['section_id'] = sectionid
                            context['class_id'] = classid
                            context['prereg_url'] = prog.get_learn_url() + 'addclass'
                            from django.template.context_processors import csrf
                            context.update(csrf(request))
                            return render_to_response(self.baseDir()+'conflict_confirm.html', request, context)
                    except (ClassSection.DoesNotExist, ValueError):
                        pass
            raise

    @aux_call
    @needs_student_in_grade
    @meets_deadline('/Classes')
    @meets_cap
    def ajax_addclass(self, request, tl, one, two, module, extra, prog):
        """ Preregister a student for the specified class and return an updated inline schedule """
        if not request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            return self.addclass(request, tl, one, two, module, extra, prog)
        try:
            from django.db import transaction
            # Handle force replace atomically so conflicting classes are only dropped
            # if the replacement registration succeeds.
            if request.POST.get('force_replace') == 'true':
                with transaction.atomic():
                    sectionid = request.POST.get('section_id')
                    if sectionid:
                        section = ClassSection.objects.filter(id=sectionid, parent_class__parent_program=prog).first()
                        if section:
                            conflicts = section.get_conflicts(request.user)
                            verbs = RTC.getVisibleRegistrationTypeNames(prog)
                            check_schedule_constraints(request, prog, add_sections=[section],
                                                       remove_sections=conflicts)
                            for conflict in conflicts:
                                conflict.unpreregister_student(request.user, verbs)
                    success = self.addclass_logic(request, tl, one, two, module, extra, prog)
                    if not success:
                        transaction.set_rollback(True)
            else:
                success = self.addclass_logic(request, tl, one, two, module, extra, prog)

            if 'no_schedule' in request.POST:
                resp = HttpResponse(content_type='application/json')
                json.dump({'status': success}, resp)
                return resp
            if success:
                try:
                    #   Rewrite the registration button if possible.  This requires telling
                    #   the ajax_schedule view what section was added/changed.
                    extra = request.POST['section_id']
                except KeyError:
                    pass
                return self.ajax_schedule(request, tl, one, two, module, extra, prog)
        except ESPError_NoLog as inst:
            error_message = inst.args[0] if inst.args else "An error occurred."
            return HttpResponse(json.dumps({'status' : 200, 'error': str(error_message)}), content_type='application/json')

    @staticmethod
    def sort_categories(classes, prog, force_sort=False):
        categories = {}
        for cls in classes:
            categories[cls.category_id] = {'id':cls.category_id, 'category':cls.category_txt if hasattr(cls, 'category_txt') else cls.category.category, 'symbol':cls.category.symbol}

        # Is the catalog sorted by category? If so, by which aspect of category?
        # Default is to sort by category symbol
        catalog_sort = 'category__symbol'
        # Follow the order the catalog actually uses (see ClassManager.catalog_cached)
        order_args = [f for f in parse_catalog_sort_fields(Tag.getProgramTag('catalog_sort_fields', prog))
                      if f.lstrip('-') not in CATALOG_UNSORTABLE_FIELDS]
        if order_args and unresolvable_catalog_sort_fields(order_args):
            catalog_sort = 'id'
        elif order_args:
            catalog_sort = order_args[0]

        # A leading '-' sorts the categories in descending order, as it does the classes
        descending = catalog_sort.startswith('-')
        if descending:
            catalog_sort = catalog_sort[1:]
        # A bare 'category' sorts classes by category ID
        if catalog_sort == 'category':
            catalog_sort = 'category__id'
        if catalog_sort in ['category__id', 'category__category', 'category__symbol']:
            sort_field = catalog_sort.split('__')[1]
        elif force_sort:
            # Separate catalog pages always need a category list, even when class sorting
            # is not category-based.
            sort_field = 'symbol'
            descending = False
        else:
            return None
        return sorted(list(categories.values()), key = lambda cat: cat[sort_field], reverse=descending)

    @aux_call
    @needs_student_in_grade
    @meets_deadline('/Classes')
    @meets_cap
    def fillslot(self, request, tl, one, two, module, extra, prog):
        """ Display the page to fill the timeslot for a program """
        from esp.cal.models import Event

        try:
            extra = int(extra)
        except (ValueError, TypeError):
            raise ESPError('Please use the link at the main registration page.', log=False)
        user = request.user
        ts = Event.objects.filter(id=extra, program=prog)
        if len(ts) < 1:
            raise Http404()

        ts = ts[0]

        user_grade = user.getGrade(self.program)
        user.updateOnsite(request)
        is_onsite = user.isOnsite(self.program)

        #   Override both grade limits and size limits during onsite registration
        #   Classes are sorted like the catalog
        classes = list(ClassSubject.objects.catalog(self.program, ts))
        should_filter_invalid = (not is_onsite) or ('filter' in request.GET)
        if should_filter_invalid:
            if user_grade != 0:
                classes = [c for c in classes if c.grade_min <= user_grade and c.grade_max >= user_grade]
            classes = [c for c in classes if not c.isRegClosed()]

        categories_sort = self.sort_categories(classes, self.program)

        return render_to_response(self.baseDir()+'fillslot.html', request, {'classes':    classes,
                                                                            'one':        one,
                                                                            'two':        two,
                                                                            'categories': categories_sort,
                                                                            'timeslot': ts})

    # This function actually renders the catalog
    def catalog_render(self, request, tl, one, two, module, extra, prog, timeslot=None):
        """ Return the program class catalog """
        # using .extra() to select all the category text simultaneously
        classes = ClassSubject.objects.catalog(self.program)
        separate_catalog = Tag.getBooleanTag('separate_catalog_pages', prog)
        is_category_page = separate_catalog and bool(extra)
        categories_sort = self.sort_categories(classes, self.program, force_sort=separate_catalog)

        # Allow tag configuration of whether class descriptions get collapsed
        # when the class is full (default: yes)
        collapse_full = Tag.getBooleanTag('collapse_full_classes', prog)

        selected_category = None
        if separate_catalog:
            if is_category_page:
                try:
                    category_id = int(extra)
                    category_qs = ClassSubject.objects.filter(category_id=category_id)
                    classes = ClassSubject.objects.catalog(self.program, initial_queryset=category_qs)
                    for cat in categories_sort:
                        if cat['id'] == category_id:
                            selected_category = cat
                            break
                except ValueError:
                    classes = []
            else:
                classes = []

        context = {
            'classes': classes,
            'one': one,
            'two': two,
            'categories': categories_sort,
            'collapse_full': collapse_full,
            'separate_catalog': separate_catalog,
            'selected_category': selected_category,
            'category_page': is_category_page,
        }

        scrmi = prog.studentclassregmoduleinfo
        context['register_from_catalog'] = scrmi.register_from_catalog

        prog_color = prog.getColor()
        collapse_full_classes = Tag.getBooleanTag('collapse_full_classes', prog)
        class_blobs = []

        category_list_href = "#top"
        if separate_catalog:
            category_list_href = f"/learn/{prog.getUrlBase()}/catalog"

        category_header_str = """
    <div class="cat_wrapper" data-category="{cat_id}">
      <hr size="1"/>
      <a name="cat{cat_id}"></a>
        <p style="font-size: 1.2em;" class="category">
           {cat_name}
        </p>
        <p class="linktop">
           <a href="{category_list_href}">[ Return to Category List ]</a>
        </p>
"""

        prev_category_id = None
        for cls in classes:
            if categories_sort and cls.category.id != prev_category_id:
                if prev_category_id is not None:
                    class_blobs.append('</div>')
                prev_category_id = cls.category.id
                class_blobs.append(category_header_str.format(cat_id=prev_category_id, cat_name=cls.category.category, category_list_href=category_list_href))
            class_blobs.append(render_class_direct(cls))
            class_blobs.append('<br />')
        if prev_category_id is not None:
            class_blobs.append('</div>')
        context['class_descs'] = ''.join(class_blobs)
        context['difficulty_choices'] = Tag.getDifficultyChoices()
        #   Include the program explicitly; this is a cached page, without RequestContext
        context['program'] = self.program

        return render_to_response(self.baseDir()+'catalog.html', request, context, use_request_context=False)

    def catalog_javascript(self, request, tl, one, two, module, extra, prog, timeslot=None):
        return render_to_response(self.baseDir()+'catalog_javascript.html', request, {
                'one':        one,
                'two':        two,
                })

    """@cache_control(public=True, max_age=3600)
    def timeslots_json(self, request, tl, one, two, module, extra, prog, timeslot=None):
        \"\"\"Return the program timeslot names for the tabs in the lottery interface\"\"\"
        # using .extra() to select all the category text simultaneously
        timeslots = self.program.getTimeSlots()

        resp = HttpResponse(content_type='application/json')

        json.dump(list(timeslots), resp, default=json_encode)

        return resp"""

    @aux_call
    @no_auth
    def catalog_json(self, request, tl, one, two, module, extra, prog, timeslot=None):
        """ Return the program class catalog """
        # If a Student/Catalog deadline exists and is closed, return a non-cacheable error.
        closed = self._catalog_deadline_closed(prog)
        if closed and not self._may_view_closed_catalog(request):
            response = HttpResponse(json.dumps({'error': 'Catalog is closed'}),
                                    content_type='application/json', status=403)
            response['Cache-Control'] = 'no-store'
            return response
        # using .extra() to select all the category text simultaneously
        classes = ClassSubject.objects.catalog(self.program)

        resp = HttpResponse(content_type='application/json')
        resp['Cache-Control'] = self._catalog_cache_control(closed)

        json.dump(list(classes), resp, default=json_encode)

        return resp

    def catalog_student_count_json(self, request, tl, one, two, module, extra, prog, timeslot=None):
        clean_counts = prog.student_counts_by_section_id()
        resp = HttpResponse(content_type='application/json')
        json.dump(clean_counts, resp)
        return resp

    @aux_call
    @needs_student_in_grade
    @method_decorator(vary_on_cookie)
    def catalog_registered_classes_json(self, request, tl, one, two, module, extra, prog, timeslot=None):
        reg_bits = StudentRegistration.valid_objects().filter(user=request.user, section__parent_class__parent_program=prog).select_related()

        reg_bits_data = [
            { 'user': b.user.username,
              'section_id': b.section_id,
              'type': b.relationship.name
              }
            for b in reg_bits ]

        resp = HttpResponse(content_type='application/json')
        json.dump(reg_bits_data, resp)
        return resp

    @aux_call
    @no_auth
    @disable_csrf_cookie_update
    def catalog(self, request, tl, one, two, module, extra, prog, timeslot=None):
        closed = self._catalog_deadline_closed(prog)
        if closed and not self._may_view_closed_catalog(request):
            response = render_deadline_for_tl('learn', request,
                    {'extension': list_extensions('learn', ['/Catalog']), 'moduleObj': self})
            response['Cache-Control'] = 'no-store'
            return response
        response = self.catalog_render(request, tl, one, two, module, extra, prog, timeslot)
        response['Cache-Control'] = self._catalog_cache_control(closed)
        return response

    @aux_call
    @no_auth
    @disable_csrf_cookie_update
    def catalog_pdf(self, request, tl, one, two, module, extra, prog):
        closed = self._catalog_deadline_closed(prog)
        if closed and not self._may_view_closed_catalog(request):
            response = render_deadline_for_tl('learn', request,
                    {'extension': list_extensions('learn', ['/Catalog']), 'moduleObj': self})
            response['Cache-Control'] = 'no-store'
            return response
        #   Get the ProgramPrintables module for the program
        from esp.program.modules.handlers.programprintables import ProgramPrintables
        for module in prog.getModules():
            if isinstance(module, ProgramPrintables):
                #   Use it to generate a PDF catalog with the default settings
                response = module.render_course_catalog(public=True)
                response['Cache-Control'] = self._catalog_cache_control(closed)
                return response
        raise ESPError('Unable to generate a PDF catalog because the ProgramPrintables module is not installed for this program.', log=False)

    @aux_call
    @needs_student_in_grade
    def class_docs(self, request, tl, one, two, module, extra, prog):
        clsid = 0
        if 'clsid' in request.POST:
            clsid = request.POST['clsid']
        else:
            clsid = extra

        classes = filter_by_id(ClassSubject.objects, clsid)

        if not classes.exists():
            raise Http404("Class not found")

        target_class = classes[0]

        context = {'cls': target_class, 'module': self}

        return render_to_response(self.baseDir()+'class_docs.html', request, context)

    @staticmethod
    def clearslot_logic(request, tl, one, two, module, extra, prog):
        """ Clear the specified timeslot from a student registration and return the IDs of the removed sections """
        verbs = RTC.getVisibleRegistrationTypeNames(prog)
        slot_id = parse_id(extra)
        if slot_id is None:
            raise Http404("Invalid timeslot ID")
        #   Get the sections that the student is registered for in the specified timeslot.
        oldclasses = request.user.getSections(prog).filter(meeting_times=slot_id)
        #   Narrow this down to one class if we're using the priority system.
        if 'sec_id' in request.GET:
            sec_id = parse_id(request.GET['sec_id'])
            if sec_id is None:
                raise Http404("Invalid section ID")
            oldclasses = oldclasses.filter(id=sec_id)
        #   Collect the IDs as a list in case the queryset changes.
        oldclasses = list(oldclasses)
        removed_ids = [sec.id for sec in oldclasses]
        check_schedule_constraints(request, prog, remove_sections=oldclasses)
        #   Take the student out.
        for sec in oldclasses:
            sec.unpreregister_student(request.user, verbs)
        #   Return the IDs of the classes that were removed.
        return removed_ids

    @aux_call
    @needs_student_in_grade
    @meets_any_deadline(['/Classes', '/Removal'])
    def clearslot(self, request, tl, one, two, module, extra, prog):
        """ Clear the specified timeslot from a student registration and go back to the same page """
        try:
            self.clearslot_logic(request, tl, one, two, module, extra, prog)
        except ScheduleConstraintError as inst:
            messages.error(request, str(inst))
        return self.goToCore(tl)

    @aux_call
    @needs_student_in_grade
    @meets_any_deadline(['/Classes', '/Removal'])
    def ajax_clearslot(self, request, tl, one, two, module, extra, prog):
        """ Clear the specified timeslot from a student registration and return an updated inline schedule """
        if not request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            return self.clearslot(request, tl, one, two, module, extra, prog)

        try:
            cleared_ids = self.clearslot_logic(request, tl, one, two, module, extra, prog)
        except ScheduleConstraintError as inst:
            #   Matches the shape ajax_addclass uses, so the page can show it inline.
            return HttpResponse(json.dumps({'status': 200, 'error': str(inst)}),
                                content_type='application/json')

        if 'no_schedule' in request.POST:
            resp = HttpResponse(content_type='application/json')
            json.dump({'status': True, 'cleared_ids': cleared_ids}, resp)
            return resp

        if len(cleared_ids) > 0:
            #   The 'extra' value should be the ID list
            return self.ajax_schedule(request, tl, one, two, module, cleared_ids, prog)

    @aux_call
    @needs_student_in_grade
    @meets_any_deadline(['/Classes', '/Removal'])
    def cancel_day(self, request, tl, one, two, module, extra, prog):
        """Cancel all registrations for a specific day.

        Expects `extra` to be a date string in YYYY-MM-DD format.
        If the date is missing or invalid, redirect back to the core page.
        """
        import datetime

        # extra may be None or a non-date value when probed generically (e.g. by tests).
        # Treat a missing/invalid date as a no-op and redirect rather than crashing.
        if not extra or not isinstance(extra, str):
            return self.goToCore(tl)

        try:
            target_date = datetime.datetime.strptime(extra, '%Y-%m-%d').date()
        except ValueError:
            raise ESPError("Invalid date format. Expected YYYY-MM-DD.", log=False)

        verbs = RTC.getVisibleRegistrationTypeNames(prog)
        sections = request.user.getSections(prog).filter(meeting_times__start__date=target_date).distinct()

        if not sections.exists():
            raise ESPError("No registrations found for this day.", log=False)

        try:
            check_schedule_constraints(request, prog, remove_sections=sections)
        except ScheduleConstraintError as inst:
            messages.error(request, str(inst))
            return self.goToCore(tl)

        for sec in sections:
            sec.unpreregister_student(request.user, verbs)

        return self.goToCore(tl)

    @aux_call
    @no_auth
    def openclasses(self, request, tl, one, two, module, extra, prog):
        """ A publicly viewable version of the onsite class list.
            Should be revisited in the future, as this was a temporary
            hack created for Stanford Splash in fall 2013. """

        module = prog.getModule('OnSiteClassList')
        if module:
            # Forward only supported public filtering params to avoid exposing
            # internal classList options.
            options = {}
            for key in ('start', 'end', 'sorting'):
                if key in request.GET:
                    options[key] = request.GET.get(key)
            return module.classList_base(request, tl, one, two, module, 'by_time', prog, options=options, template_name='openclasses.html')

        #  Otherwise this will be a 404
        return None

    class Meta:
        proxy = True
        app_label = 'modules'
