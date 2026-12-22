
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
from collections import defaultdict

from esp.program.modules.base    import ProgramModuleObj, needs_teacher, meets_deadline, main_call, aux_call, user_passes_test
from esp.program.modules.forms.teacherreg   import TeacherClassRegForm, TeacherOpenClassRegForm
from esp.program.class_status import ClassStatus
from esp.program.models          import ClassSubject, ClassSection, Program, ProgramModule, StudentRegistration, RegistrationType, ClassFlagType, RegistrationProfile, ScheduleMap
from esp.program.controllers.classreg import ClassCreationController, ClassCreationValidationError, get_custom_fields
from esp.program.controllers.studentclassregmodule import RegistrationTypeController as RTC
from esp.resources.models        import ResourceRequest
from esp.tagdict.models          import Tag
from esp.utils.web               import render_to_response
from esp.dbmail.models           import send_mail
from esp.middleware              import ESPError
from django.db.models            import Count, Q
from esp.users.models            import ESPUser, Record, RecordType, TeacherInfo
from esp.resources.forms         import ResourceRequestFormSet
from esp.mailman                 import add_list_members
from django.conf                 import settings
from django.contrib              import messages
from django.http                 import HttpResponse, HttpResponseRedirect, JsonResponse
from django.db                   import models
from django.forms.utils          import ErrorDict
from django.template.loader      import render_to_string
from esp.program.modules.admin_search import AdminSearchEntry
import json
import re
import datetime
from esp.utils.ids import filter_by_id

class TeacherClassRegModule(ProgramModuleObj):
    doc = """Allows teachers to register and manage classes and view their enrolled students."""
    permission_types = ('Teacher/Classes/All',)

    """ This program module allows teachers to register classes, and for them to modify classes/view class statuses
        as the program goes on. It is suggested, though not required, that this module is used in conjunction with
        StudentClassRegModule. Please be mindful of all the options of this module. """
    @classmethod
    def module_properties(cls):
        return {
            "admin_title": "Teacher Class Registration",
            "link_title": "Register Your Classes",
            "module_type": "teach",
            "seq": 10,
            "inline_template": "listclasses.html",
            "choosable": 1,
            }

    @classmethod
    def get_admin_search_entry(cls, program, tl, view_name, pmo):
        # We only want to surface the main entry point to register a class,
        # which is the 'makeaclass' or 'copyclasses' view.
        # Everything else (ajaxstudentattendance, editclass, etc.) should be hidden.
        if view_name not in ["makeaclass", "copyclasses"]:
            return None

        base = program.getUrlBase()

        entries = {
            "makeaclass": ("Register Your Classes (Teacher Lookup)", "Other", ["teacher", "classes", "registration", "lookup", "add"]),
            "copyclasses": ("Copy Your Classes", "Other", ["teacher", "classes", "registration", "copy"]),
        }

        title, category, keywords = entries[view_name]
        return AdminSearchEntry(
            id="teach_%s" % view_name,
            url="/teach/%s/%s" % (base, view_name),
            title=title,
            category=category,
            keywords=keywords,
        )

    @property
    def crmi(self):
        return self.program.classregmoduleinfo

    def prepare(self, context=None):
        """ prepare returns the context for the main teacherreg page. """
        if context is None:
            context = {}
        user = self._resolve_user(None)

        context['can_edit'] = self.deadline_met('/Classes/Edit')
        context['can_create'] = self.any_reg_is_open()
        context['can_create_class'] = self.class_reg_is_open()
        context['can_create_open_class'] = self.open_class_reg_is_open()
        context['can_req_cancel'] = self.deadline_met('/Classes/CancelReq')
        context['can_view_schedule'] = self.deadline_met('/Classes/Schedule')
        context['survey_results'] = (self.program.getSurveys().filter(category = "learn", questions__per_class=True).exists() and
                                     self.program.getTimeSlots()[0].start < datetime.datetime.now())
        context['crmi'] = self.crmi
        context['clslist'] = self.clslist(user)
        context['modlist'] = user.getModeratingSectionsFromProgram(self.program)
        context['friendly_times_with_date'] = Tag.getBooleanTag('friendly_times_with_date', self.program)
        context['open_class_category'] = self.program.open_class_category.category
        return context


    def noclasses(self, user=None):
        """ Returns true if there are no registered classes in this program """
        user = self._resolve_user(user)
        return not self.clslist(user).exclude(status=ClassStatus.DRAFT).exists()

    def isCompleted(self, user=None):
        return not self.noclasses(user)

    def get_resource_pairs(self):
        items = []
        for res_type in self.program.getResourceTypes():
            possible_values = res_type.resourcerequest_set.values_list('desired_value', flat=True).distinct()
            for i in range(len(possible_values)):
                val = possible_values[i]
                label = f'teacher_res_{res_type.id}_{i}'
                full_description = f'Teachers who requested "{val}" for their {res_type.name}'
                query = Q(classsubject__sections__resourcerequest__res_type=res_type, classsubject__sections__resourcerequest__desired_value=val, classsubject__sections__parent_class__parent_program=self.program)
                items.append((label, full_description, query))
        return items

    def _get_full_and_nearly_full_class_ids(self):
        """Return (nearly_full_ids, full_ids) for accepted classes in this program.

        Equivalent to ClassSubject.is_nearly_full() and ClassSubject.isFull(),
        in a single pass over the sections and without building the catalog.
        """
        capacity_factor = ClassSubject.get_capacity_factor()
        # Shared by every section below, so that computing an uncached capacity
        # doesn't reload the program and its settings each time.
        program = Program.objects.get(id=self.program.id)

        nearly_full_ids = set()
        # Classes are full unless a section shows otherwise.
        full_ids = set(
            ClassSubject.objects.filter(
                parent_program=program,
                status=ClassStatus.ACCEPTED,
            ).values_list('id', flat=True)
        )
        # Sections of any status count, as in the model methods.
        sections = (
            ClassSection.objects.filter(
                parent_class__parent_program=program,
                parent_class__status=ClassStatus.ACCEPTED,
            )
            .select_related('parent_class')
            .annotate(_num_meeting_times=Count('meeting_times'))
        )
        for sec in sections:
            sec.parent_class.parent_program = program
            enrolled, capacity = sec.enrolled_students, sec.capacity
            if enrolled > capacity_factor * capacity:
                nearly_full_ids.add(sec.parent_class_id)
            # Matches ClassSection.isFull(ignore_changes=False, webapp=False):
            # unscheduled sections (0 meeting_times) are full; otherwise a
            # section is not full iff enrolled < capacity or enrolled == capacity == 0.
            if sec._num_meeting_times > 0 and (enrolled < capacity or enrolled == capacity == 0):
                full_ids.discard(sec.parent_class_id)

        return nearly_full_ids, full_ids

    def teachers(self, QObject = False):
        fields_to_defer = [x.name for x in ClassSubject._meta.fields if isinstance(x, models.TextField)]
        classes_qs = self.program.classes().defer(*fields_to_defer)
        draft_classes_qs = self.program.classes(include_drafts=True).filter(status=ClassStatus.DRAFT)

        Q_isteacher = Q(classsubject__in=classes_qs)
        Q_draft_teacher = Q(classsubject__in=draft_classes_qs)
        Q_rejected_teacher = Q(classsubject__in=classes_qs.filter(status__in=[ClassStatus.REJECTED, ClassStatus.CANCELLED])) & Q_isteacher
        Q_approved_teacher = Q(classsubject__in=classes_qs.filter(status__gt=0, sections__status__gt=0)) & Q_isteacher
        Q_proposed_teacher = Q(classsubject__in=classes_qs.filter(status=0)) & Q_isteacher

        ## is_nearly_full() means at least one section is more than float(ClassSubject.get_capacity_factor()) full
        ## isFull() means that all *scheduled* sections are full
        nearly_full_ids, full_ids = self._get_full_and_nearly_full_class_ids()
        Q_nearly_full_teacher = Q(classsubject__in=nearly_full_ids) & Q_isteacher
        Q_full_teacher = Q(classsubject__in=full_ids) & Q_isteacher

        if len(self.program.dates()) == 0: # If current program doesn't have dates set yet, there are no past programs
            previous_programs = []
        else:
            previous_programs = [x for x in Program.objects.all()
                                 if len(x.dates()) > 0 and x.dates()[0] < self.program.dates()[0]]
        Q_taught_before_temp = Q(classsubject__status=ClassStatus.ACCEPTED, classsubject__parent_program__in=previous_programs)
        taught_before_users = ESPUser.objects.filter(Q_taught_before_temp).values('id').distinct()
        # For past events, we want the query to be solely user based
        # so events don't have to be BOTH current and past simultaneously for combo lists
        Q_taught_before = Q(id__in=taught_before_users)

        #   Add dynamic queries for checking for teachers with particular resource requests
        additional_qs = {}
        for item in self.get_resource_pairs():
            additional_qs[item[0]] = Q_isteacher & (Q_rejected_teacher | Q_approved_teacher | Q_proposed_teacher) & item[2]

        qobjects = {
                'class_submitted': Q_isteacher,
                'class_draft': Q_draft_teacher,
                'class_approved': Q_approved_teacher,
                'class_proposed': Q_proposed_teacher,
                'class_rejected': Q_rejected_teacher,
                'class_nearly_full': Q_nearly_full_teacher,
                'class_full': Q_full_teacher,
                'taught_before': Q_taught_before,
        }

        if QObject:
            result = qobjects
            for key in additional_qs:
                result[key] = additional_qs[key]
        else:
            result = {k: ESPUser.objects.filter(v).distinct()
                      for k, v in qobjects.items()}
            for key in additional_qs:
                result[key] = ESPUser.objects.filter(additional_qs[key]).distinct()

        return result

    def teacherDesc(self):
        capacity_factor = ClassSubject.get_capacity_factor()
        result = {
            'class_submitted': """Teachers who have submitted at least one class""",
            'class_draft': """Teachers with an unsubmitted class draft""",
            'class_approved': """Teachers teaching an approved class""",
            'class_proposed': """Teachers teaching an unreviewed class""",
            'class_rejected': """Teachers teaching a rejected class""",
            'class_full': """Teachers teaching a completely full class""",
            'class_nearly_full': f"""Teachers teaching a nearly-full class (>{int(100 * capacity_factor)}% of capacity)""",
            'taught_before': """Teachers who have taught for a previous program""",
        }
        for item in self.get_resource_pairs():
            result[item[0]] = item[1]
        return result

    def deadline_met(self, extension=''):
        tmpModule = super()
        if len(extension) > 0:
            return tmpModule.deadline_met(extension)
        else:
            return (self.any_reg_is_open()
                    or tmpModule.deadline_met('/Classes/Edit'))

    def class_reg_is_open(self):
        return self.deadline_met('/Classes/Create/Class')

    def open_class_reg_is_open(self):
        return (self.crmi.open_class_registration
                and self.deadline_met('/Classes/Create/OpenClass'))

    reg_is_open_methods = defaultdict(
        (lambda: (lambda self: False)),
        {
            'Class': class_reg_is_open,
            'OpenClass': open_class_reg_is_open,
        },
    )

    def reg_is_open(self, reg_type='Class'):
        return self.reg_is_open_methods[reg_type](self)

    def any_reg_is_open(self):
        return any(map(self.reg_is_open, list(self.reg_is_open_methods.keys())))

    def clslist(self, user):
        #   Teachers see their own drafts here so they can pick them back up.
        return user.getTaughtClasses(program = self.program, include_rejected = True, include_drafts = True)

    @aux_call
    @needs_teacher
    @meets_deadline("/Classes/View")
    def section_attendance(self, request, tl, one, two, module, extra, prog):
        context = {'program': prog, 'tl': tl, 'one': one, 'two': two}

        user = request.user
        context['sched_sections'] = [sec for sec in user.getTaughtOrModeratingSectionsFromProgram(program = prog) if sec.meeting_times.count() > 0]

        secid = 0
        if 'secid' in request.POST:
            secid = request.POST['secid']
        elif 'secid' in request.GET:
            secid = request.GET['secid']
        else:
            secid = extra
        sections = filter_by_id(ClassSection.objects, secid)
        if len(sections) == 1:
            if not request.user.canEdit(sections[0].parent_class) and not request.user.canMod(sections[0]):
                return render_to_response(self.baseDir()+'cannoteditclass.html', request, {})
            else:
                section = sections[0]
                context['section'], context['not_found'] = self.process_attendance(section, request, prog)

        return render_to_response(self.baseDir()+'section_attendance.html', request, context)

    @staticmethod
    def process_attendance(section, request, prog):
        today_min = datetime.datetime.combine(datetime.date.today(), datetime.time.min)
        today_max = datetime.datetime.combine(datetime.date.today(), datetime.time.max)
        attended = RegistrationType.objects.get_or_create(name = 'Attended', category = "student")[0]
        enrolled = RegistrationType.objects.get_or_create(name='Enrolled', category = "student")[0]
        onsite = RegistrationType.objects.get_or_create(name='OnSite/AttendedClass', category = "student")[0]
        not_found = []
        verbs = RTC.getVisibleRegistrationTypeNames(prog)
        if request.POST and 'submitted' in request.POST:
            # split with delimiters comma, semicolon, and space followed by any amount of extra whitespace
            misc_students = [_f for _f in re.split(r'[;,\s]\s*', request.POST.get('misc_students')) if _f]
            for code in misc_students:
                try:
                    student = ESPUser.objects.get(id=code)
                except (ValueError, ESPUser.DoesNotExist):
                    try:
                        student = ESPUser.objects.get(username=code)
                    except (ValueError, ESPUser.DoesNotExist):
                        not_found.append(code)
                        continue
                if student.isStudent():
                    if not prog.isCheckedIn(student):
                        rt = RecordType.objects.get(name="attended")
                        rec = Record(user=student, program=prog, event=rt)
                        rec.save()
                    sr = StudentRegistration.objects.get_or_create(user = student, section = section, relationship = attended, start_date__range=(today_min, today_max))[0]
                    sr.end_date = today_max
                    sr.save()
                    if student not in section.students():
                        if 'unenroll' in request.POST:
                            sm = ScheduleMap(student, prog)
                            for ts in [ts.id for ts in section.get_meeting_times()]:
                                if ts in sm.map and len(sm.map[ts]) > 0:
                                    for sm_sec in sm.map[ts]:
                                        sm_sec.unpreregister_student(student, verbs)
                        if 'enroll' in request.POST:
                            for rt in [enrolled, onsite]:
                                srs = StudentRegistration.objects.filter(user = student, section = section, relationship = rt)
                                if srs.count() > 0:
                                    sr = srs[0]
                                    sr.unexpire()
                                else:
                                    sr = StudentRegistration.objects.create(user = student, section = section, relationship = rt)
                                if rt.name=='OnSite/AttendedClass':
                                    sr.end_date = today_max
                                    sr.save()

        section.enrolled_list = []
        section.attended_list = []
        for student in section.students():
            student.checked_in = prog.isCheckedIn(student)
            student.attended = StudentRegistration.valid_objects().filter(user = student, section = section, relationship = attended).exists()
            section.enrolled_list.append(student)
        section.enrolled_list.sort(key=lambda student: student.last_name)
        for student in section.students(["Attended"]):
            if student not in section.students():
                student.checked_in = prog.isCheckedIn(student)
                student.attended = StudentRegistration.valid_objects().filter(user = student, section = section, relationship = attended).exists()
                section.attended_list.append(student)
        return (section, not_found)

    @aux_call
    @needs_teacher
    def ajaxstudentattendance(self, request, tl, one, two, module, extra, prog):
        """
        POST to this view to change the attendance status of a student for a given section.
        POST data:
          'student':              The teacher's username.
          'secid':                The section ID.
          'undo' (optional):      If 'true', expires all attendance registrations
                                  for the student for the section.
                                  Otherwise, the student is marked as attending the section.
          'enroll' (optional):    If 'false', does not enroll the student in the section.
                                  Otherwise, enrolls the student if they are not already enrolled.
          'unenroll' (optional):  If 'false', does not unenroll the student from conflicting sections.
                                  Otherwise, unenrolls the student from conflicting sections.
        """
        json_data = {}
        today_min = datetime.datetime.combine(datetime.date.today(), datetime.time.min)
        today_max = datetime.datetime.combine(datetime.date.today(), datetime.time.max)
        attended = RegistrationType.objects.get_or_create(name = 'Attended', category = "student")[0]
        enrolled = RegistrationType.objects.get_or_create(name='Enrolled', category = "student")[0]
        onsite = RegistrationType.objects.get_or_create(name='OnSite/AttendedClass', category = "student")[0]
        verbs = RTC.getVisibleRegistrationTypeNames(prog)
        if 'student' in request.POST and 'secid' in request.POST:
            students = ESPUser.objects.filter(username=request.POST['student'])
            if not students.exists():
                json_data['error'] = 'User with username %s not found!' % request.POST['student']
            else:
                student = students[0]
                json_data['name'] = student.name()
                sections = ClassSection.objects.filter(id=request.POST['secid'])
                if not sections.exists():
                    json_data['error'] = 'Section with ID %s not found!' % request.POST['secid']
                else:
                    section = sections[0]
                    if not (request.user.canEdit(section.parent_class) or request.user.canMod(section)):
                        json_data['error'] = 'You do not have permission to modify attendance for this section.'
                        return HttpResponse(json.dumps(json_data), content_type='text/json')
                    json_data['secid'] = section.id
                    if request.POST.get('undo', 'false').lower() == 'true':
                        srs = StudentRegistration.valid_objects().filter(user = student, section = section, relationship = attended)
                        if srs.exists():
                            for sr in srs:
                                sr.expire()
                            json_data['message'] = '%s is no longer marked as attending.' % student.name()
                        else:
                            json_data['message'] = '%s was not marked as attending.' % student.name()
                        if request.POST.get('undo_checkin', 'false').lower() == 'true':
                            rt = RecordType.objects.get(name="attended")
                            # Undo only the most recent check-in
                            rec = Record.objects.filter(user=student, program=prog, event=rt).order_by('-id').first()
                            if rec is not None:
                                rec.delete()
                                json_data['uncheckedin'] = True
                    else:
                        if not prog.isCheckedIn(student):
                            rt = RecordType.objects.get(name="attended")
                            rec = Record(user=student, program=prog, event=rt)
                            rec.save()
                            json_data['checkedin'] = True
                        sr = StudentRegistration.objects.get_or_create(user = student, section = section, relationship = attended, start_date__range=(today_min, today_max))[0]
                        sr.end_date = today_max
                        sr.save()
                        if student not in section.students():
                            if request.POST.get('unenroll', 'true').lower() == 'true':
                                sm = ScheduleMap(student, prog)
                                for ts in [ts.id for ts in section.get_meeting_times()]:
                                    if ts in sm.map and len(sm.map[ts]) > 0:
                                        for sm_sec in sm.map[ts]:
                                            sm_sec.unpreregister_student(student, verbs)
                            if request.POST.get('enroll', 'true').lower() == 'true':
                                for rt in [enrolled, onsite]:
                                    srs = StudentRegistration.objects.filter(user = student, section = section, relationship = rt)
                                    if srs.count() > 0:
                                        sr = srs[0]
                                        sr.unexpire()
                                    else:
                                        sr = StudentRegistration.objects.create(user = student, section = section, relationship = rt)
                                    if rt.name=='OnSite/AttendedClass':
                                        sr.end_date = today_max
                                        sr.save()
                        json_data['message'] = '%s is marked as attending.' % student.name()
        return HttpResponse(json.dumps(json_data), content_type='text/json')

    @aux_call
    @needs_teacher
    @meets_deadline("/Classes/View")
    def section_students(self, request, tl, one, two, module, extra, prog):
        secid = 0
        if 'secid' in request.POST:
            secid = request.POST['secid']
        else:
            secid = extra
        sections = filter_by_id(ClassSection.objects, secid)
        if len(sections) != 1 or not (request.user.canEdit(sections[0].parent_class) or request.user.canMod(sections[0])):
            return render_to_response(self.baseDir()+'cannoteditclass.html', request, {})
        section = sections[0]

        return render_to_response(self.baseDir()+'class_students.html', request, {'section': section, 'cls': section})

    @aux_call
    @needs_teacher
    @meets_deadline("/Classes/View")
    def class_students(self, request, tl, one, two, module, extra, prog):
        clsid = 0
        if 'clsid' in request.POST:
            clsid = request.POST['clsid']
        else:
            clsid = extra
        classes = filter_by_id(ClassSubject.objects, clsid)
        if len(classes) != 1 or not request.user.canEdit(classes[0]):
            return render_to_response(self.baseDir()+'cannoteditclass.html', request, {})
        cls = classes[0]

        return render_to_response(self.baseDir()+'class_students.html', request, {'cls': cls})

    @aux_call
    @needs_teacher
    def cancelrequest(self, request, tl, one, two, module, extra, prog):
        if request.method == "POST" and 'reason' in request.POST:
            classes = filter_by_id(ClassSubject.objects, request.POST.get('cls'), parent_program=prog)
            if len(classes) != 1 or not request.user.canEdit(classes[0]):
                return render_to_response(self.baseDir()+'cannoteditclass.html', request, {})
            cls = classes[0]
            reason = request.POST['reason']
            request_teacher = request.user

            email_title = f'[{self.program.niceName()}] Class Cancellation Request for {cls.emailcode()}: {cls.title}'
            email_from = f'{self.program.program_type} Registration System <server@{settings.EMAIL_HOST_SENDER}>'
            email_context = {'request_teacher': request_teacher,
                             'program': self.program,
                             'cls': cls,
                             'reason': reason,
                             'DEFAULT_HOST': settings.DEFAULT_HOST,
                             'one': cls.parent_program.program_type,
                             'two': cls.parent_program.program_instance}

            #Send email to all teachers confirming cancellation request
            email_contents = render_to_string('program/modules/teacherclassregmodule/cancelrequest.txt', email_context)
            for teacher in cls.get_teachers():
                email_to = [teacher.get_email_sendto_address()]
                send_mail(email_title, email_contents, email_from, email_to, False)

            #Send email to admin with link to manageclass page
            email_context['admin'] = True
            email_contents = render_to_string('program/modules/teacherclassregmodule/cancelrequest.txt', email_context)
            email_to = [ESPUser.email_sendto_address(cls.parent_program.director_email, 'Directors')]
            send_mail(email_title, email_contents, email_from, email_to, False)

        return self.goToCore(tl)

    @aux_call
    @needs_teacher
    @meets_deadline("/Classes/View")
    def class_status(self, request, tl, one, two, module, extra, prog):
        clsid = 0
        if 'clsid' in request.POST:
            clsid = request.POST['clsid']
        else:
            clsid = extra
        classes = filter_by_id(ClassSubject.objects, clsid)
        if len(classes) != 1 or not request.user.canEdit(classes[0]):
            return render_to_response(self.baseDir()+'cannoteditclass.html', request, {})
        cls = classes[0]

        context = {'cls': cls, 'module': self,
                   'can_view_schedule': self.deadline_met('/Classes/Schedule')}

        return render_to_response(self.baseDir()+'class_status.html', request, context)

    @aux_call
    @needs_teacher
    @meets_deadline("/MainPage")
    def class_docs(self, request, tl, one, two, module, extra, prog):
        from esp.web.forms.fileupload_form import FileUploadForm, FileRenameForm
        from esp.qsdmedia.models import Media
        from django.contrib.contenttypes.models import ContentType
        import os
        from django.core.files import File
        clsid = 0
        if 'clsid' in request.POST:
            clsid = request.POST['clsid']
        else:
            clsid = extra
        classes = filter_by_id(ClassSubject.objects, clsid)
        if len(classes) != 1 or not request.user.canEdit(classes[0]):
            return render_to_response(self.baseDir()+'cannoteditclass.html', request, {})

        target_class = classes[0]
        context_form = FileUploadForm()
        context_rename_form = FileRenameForm()
        copy_message = ''
        classsubject_ct = ContentType.objects.get_for_model(ClassSubject)

        if request.method == 'POST':
            if request.POST['command'] == 'delete':
                docid = request.POST['docid']
                try:
                    media = Media.objects.get(
                        id=docid,
                        owner_type=classsubject_ct,
                        owner_id=target_class.id,
                    )
                    media.delete()
                except Media.DoesNotExist:
                    pass
            elif request.POST['command'] == 'add':
                form = FileUploadForm(request.POST, request.FILES)

                if form.is_valid():
                    media = Media(friendly_name = form.cleaned_data['title'], owner = target_class)
                    ufile = form.cleaned_data['uploadedfile']

                    #	Append the class code on the filename
                    desired_filename = f'{target_class.emailcode()}_{ufile.name}'
                    media.handle_file(ufile, desired_filename)

                    media.format = ''
                    media.save()
                else:
                    context_form = form
            elif request.POST['command'] == 'rename':
                form = FileRenameForm(request.POST, request.FILES)
                if form.is_valid():
                    docid = request.POST['docid']
                    try:
                        media = Media.objects.get(
                            id=docid,
                            owner_type=classsubject_ct,
                            owner_id=target_class.id,
                        )
                        media.rename(form.cleaned_data['title'])
                        media.save()
                    except Media.DoesNotExist:
                        pass
                else:
                    context_rename_form = form
            elif request.POST['command'] == 'copy_doc':
                docid = request.POST.get('docid')
                try:
                    source_media = Media.objects.get(id=docid)
                    # Verify the teacher owns the source document's class
                    taught_ids = request.user.getTaughtClasses().values_list('id', flat=True)
                    if source_media.owner_type_id == classsubject_ct.id and source_media.owner_id in taught_ids:
                        source_path = source_media.get_uploaded_filename()
                        if os.path.isfile(source_path):
                            with open(source_path, 'rb') as f:
                                django_file = File(f)
                                django_file.content_type = source_media.mime_type or 'application/octet-stream'
                                django_file.size = source_media.size or 0
                                new_media = Media(friendly_name=source_media.friendly_name, owner=target_class)
                                original_name = source_media.file_name or 'document'
                                # Strip old class code prefix if present
                                parts = original_name.split('_', 1)
                                base_name = parts[1] if len(parts) > 1 else original_name
                                desired_filename = '%s_%s' % (target_class.emailcode(), base_name)
                                new_media.handle_file(django_file, desired_filename)
                                new_media.format = source_media.format or ''
                                new_media.save()
                                copy_message = 'Successfully copied "%s" to this class.' % source_media.friendly_name
                        else:
                            copy_message = 'Source file not found on disk.'
                    else:
                        copy_message = 'You do not have permission to copy this document.'
                except Media.DoesNotExist:
                    copy_message = 'Document not found.'

        # Fetch previous documents in a single query (avoids N+1)
        previous_class_ids = list(
            request.user.getTaughtClasses()
            .exclude(id=target_class.id)
            .values_list('id', flat=True)
        )
        if previous_class_ids:
            previous_docs = list(Media.objects.filter(
                owner_type=classsubject_ct,
                owner_id__in=previous_class_ids,
            ).select_related('owner_type').order_by('-id'))
        else:
            previous_docs = []

        # Build owner title lookup to avoid N+1 on owner access in template
        owner_titles = {}
        if previous_docs:
            owner_ids = set(doc.owner_id for doc in previous_docs)
            for cls_obj in ClassSubject.objects.filter(id__in=owner_ids):
                owner_titles[cls_obj.id] = cls_obj.title
        for doc in previous_docs:
            doc.owner_title = owner_titles.get(doc.owner_id, '')

        context = {
            'cls': target_class,
            'uploadform': context_form,
            'module': self,
            'renameform': context_rename_form,
            'previous_docs': previous_docs,
            'copy_message': copy_message,
        }

        return render_to_response(self.baseDir()+'class_docs.html', request, context)

    @staticmethod
    def coteachers_logic(cls, request, prog, template, ajax, is_admin = False):
        # set txtTeachers and coteachers from the database, never from POST.
        coteachers = list(cls.get_teachers())
        if not is_admin:
            coteachers = [user for user in coteachers if user.id != request.user.id]
        txtTeachers = ",".join([str(user.id) for user in coteachers])

        op = ''
        if 'op' in request.POST:
            op = request.POST['op']

        error = False

        old_coteachers_set = set(cls.get_teachers())
        ccc = ClassCreationController(prog)

        conflictinguser = None
        unavailableuser = None
        noavailuser = None
        fullybookeduser = None
        unavailabletimes = []
        unavailabletimesWithClass = []

        if op == 'add':
            if len(request.POST['teacher_selected'].strip()) == 0:
                error = 'Error - Please click on the name when it drops down.'
            elif not is_admin and request.POST['teacher_selected'] == str(request.user.id):
                error = 'Error - You cannot select yourself as a coteacher!'
            elif request.POST['teacher_selected'] in txtTeachers.split(','):
                error = 'Error - You already added this teacher as a coteacher!'

            if error:
                return render_to_response(template, request, {'class': cls,
                                                              'ajax': ajax,
                                                              'txtTeachers': txtTeachers,
                                                              'coteachers': coteachers,
                                                              'error': error,
                                                              'conflict': []})

            teacher = ESPUser.objects.get(id = request.POST['teacher_selected'])

            # ignores classes because that's what the conflicts logic does!
            availability = teacher.getAvailableTimes(prog, ignore_classes=True, ignore_moderation=True)
            #checks that the teacher has listed any availability
            if not availability:
                noavailuser = teacher
            else:
                # determines if the teacher is already booked even if the current class is not yet scheduled
                availabilityWithClass = teacher.getAvailableTimes(prog)
                if not availabilityWithClass:
                    fullybookeduser = teacher
                # check that the teacher is available for all meeting_times
                for sec in cls.sections.all():
                    for time in sec.meeting_times.all():
                        if time not in availability:
                            unavailabletimes.append(time)
                        if time not in availabilityWithClass and time in availability:
                            unavailabletimesWithClass.append(time)
                if unavailabletimes:
                    unavailableuser = teacher
                # check that the teacher doesn't have a conflicting schedule, provided the class is scheduled
                if unavailabletimesWithClass:
                    conflictinguser = teacher
                # uses conflicts logic to check if the teacher is overbooked
                if not conflictinguser and not unavailableuser and not noavailuser and not fullybookeduser and cls.conflicts(teacher):
                    fullybookeduser = teacher
            # make them a coteacher
            if not conflictinguser and not unavailableuser and not noavailuser and not fullybookeduser:
                lastProf = RegistrationProfile.getLastForProgram(teacher, prog)
                if not lastProf.teacher_info:
                    anyInfo = teacher.getLastProfile().teacher_info
                    if anyInfo:
                        lastProf.teacher_info = TeacherInfo.addOrUpdate(teacher, lastProf,
                                                                        {'graduation_year': anyInfo.graduation_year,
                                                                         'affiliation': anyInfo.affiliation,
                                                                         'major': anyInfo.major,
                                                                         'shirt_size': anyInfo.shirt_size,
                                                                         'shirt_type': anyInfo.shirt_type})
                    else:
                        lastProf.teacher_info = TeacherInfo.addOrUpdate(teacher, lastProf, {})
                lastProf.save()
                coteachers.append(teacher)
                txtTeachers = ",".join([str(coteacher.id) for coteacher in coteachers ])
                ccc.associate_teacher_with_class(cls, teacher)
                ccc.send_class_mail_to_directors(cls)

        elif op == 'del':
            ids = request.POST.getlist('delete_coteachers')
            newcoteachers = []
            for coteacher in coteachers:
                if str(coteacher.id) not in ids:
                    newcoteachers.append(coteacher)

            coteachers = newcoteachers
            txtTeachers = ",".join([str(coteacher.id) for coteacher in coteachers ])

            new_coteachers_set = set(coteachers)
            to_be_deleted = old_coteachers_set - new_coteachers_set

            if not is_admin and request.user in to_be_deleted:
                to_be_deleted.remove(request.user)

            for teacher in to_be_deleted:
                cls.removeTeacher(teacher)

            ccc.send_class_mail_to_directors(cls)

        elif is_admin and op == "addmod":
            if len(request.POST['moderator_selected'].strip()) == 0:
                error = 'Error - Please click on the name when it drops down.'

            elif request.POST['moderator_selected'] in request.POST.get('moderators', '').split(','):
                error = 'Error - You already added this ' + prog.getModeratorTitle().lower() + ' to this section!'

            sections = ClassSection.objects.filter(id = request.POST.get('secid'))
            if len(sections) != 1:
                error = 'Error - Please use the form to add a ' + prog.getModeratorTitle().lower() + '.'
            else:
                section = sections[0]

            if error:
                return render_to_response(template, request, {'class': cls,
                                                              'ajax': ajax,
                                                              'txtTeachers': txtTeachers,
                                                              'coteachers': coteachers,
                                                              'error': error,
                                                              'conflict': []})

            # add schedule conflict checking here...
            moderator = ESPUser.objects.get(id = request.POST['moderator_selected'])

            if section.conflicts(moderator):
                conflictinguser = moderator
            else:
                lastProf = RegistrationProfile.getLastForProgram(moderator, prog)
                if not lastProf.teacher_info:
                    anyInfo = moderator.getLastProfile().teacher_info
                    if anyInfo:
                        lastProf.teacher_info = TeacherInfo.addOrUpdate(moderator, lastProf,
                                                                        {'graduation_year': anyInfo.graduation_year,
                                                                         'affiliation': anyInfo.affiliation,
                                                                         'major': anyInfo.major,
                                                                         'shirt_size': anyInfo.shirt_size,
                                                                         'shirt_type': anyInfo.shirt_type})
                    else:
                        lastProf.teacher_info = TeacherInfo.addOrUpdate(moderator, lastProf, {})
                lastProf.save()
                section.moderators.add(moderator)
                # should we send the moderator or directors an email?

        elif is_admin and op == "delmod":
            sections = ClassSection.objects.filter(id = request.POST.get('secid'))
            if len(sections) != 1:
                error = 'Error - Please use the form to add a ' + prog.getModeratorTitle().lower() + '.'
            else:
                section = sections[0]
            if error:
                return render_to_response(template, request, {'class': cls,
                                                              'ajax': ajax,
                                                              'txtTeachers': txtTeachers,
                                                              'coteachers': coteachers,
                                                              'error': error,
                                                              'conflict': []})
            ids = request.POST.getlist('delete_moderators')
            newmoderators = []
            for moderator in section.get_moderators():
                if str(moderator.id) not in ids:
                    newmoderators.append(moderator)
            new_moderators_set = set(newmoderators)
            to_be_deleted = set(section.get_moderators()) - new_moderators_set
            for moderator in to_be_deleted:
                section.moderators.remove(moderator)
            # should we send the moderator or directors an email?

        # Ensure all current teachers are present on the program-level teacher list
        # using server-side teacher data.
        if request.POST and op in ('add', 'del'):
            add_list_members("%s_%s-teachers" % (prog.program_type, prog.program_instance), cls.get_teachers())

        return render_to_response(template, request, {'class': cls,
                                                      'ajax': ajax,
                                                      'txtTeachers': txtTeachers,
                                                      'coteachers': coteachers,
                                                      'conflict': conflictinguser,
                                                      'unavailableuser': unavailableuser,
                                                      'unavailabletimes': unavailabletimes,
                                                      'unavailabletimesWithClass': unavailabletimesWithClass,
                                                      'noavailuser': noavailuser,
                                                      'fullybookeduser': fullybookeduser})

    @aux_call
    @needs_teacher
    @meets_deadline('/Classes/Coteachers')
    def coteachers(self, request, tl, one, two, module, extra, prog):
        if 'clsid' in request.GET:
            classes = filter_by_id(ClassSubject.objects, request.GET['clsid'])
        elif 'clsid' in request.POST:
            classes = filter_by_id(ClassSubject.objects, request.POST['clsid'])
        else:
            return self.goToCore(tl) # just fails.

        if extra == 'nojs':
            ajax = False
        else:
            ajax = True

        if len(classes) != 1 or not request.user.canEdit(classes[0]):
            return render_to_response(self.baseDir()+'cannoteditclass.html', request, {})

        cls = classes[0]

        return self.coteachers_logic(cls, request, prog, self.baseDir()+'coteachers.html', ajax)

    @aux_call
    @needs_teacher
    @meets_deadline("/Classes/Edit")
    def editclass(self, request, tl, one, two, module, extra, prog):
        try:
            int(extra)
        except (ValueError, TypeError):
            raise ESPError(f"Invalid integer for class ID! Got `{extra}`", log=False)

        classes = ClassSubject.objects.filter(id = extra)
        if len(classes) == 0:
            raise ESPError(f"No class found matching this ID (ID={extra})!", log=False)

        if len(classes) != 1 or not request.user.canEdit(classes[0]):
            return render_to_response(self.baseDir()+'cannoteditclass.html', request, {})
        cls = classes[0]

        if cls.category == self.program.open_class_category:
            action = 'editopenclass'
        else:
            action = 'edit'

        return self.makeaclass_logic(request, tl, one, two, module, extra, prog, cls, action)

    @main_call
    @needs_teacher
    @meets_deadline('/Classes/Create/Class')
    def makeaclass(self, request, tl, one, two, module, extra, prog, newclass = None):
        return self.makeaclass_logic(request, tl, one, two, module, extra, prog, newclass = None)

    @aux_call
    @needs_teacher
    @meets_deadline('/Classes/Create/Class')
    def copyaclass(self, request, tl, one, two, module, extra, prog):
        if request.method == 'POST':
            action = 'create'
            if 'category' in request.POST and self.program.open_class_registration:
                category = request.POST['category']
                if category.isdigit() and int(category) == int(self.program.open_class_category.id):
                    action = 'createopenclass'
            return self.makeaclass_logic(request, tl, one, two, module, extra, prog, action=action)
        cls_id = request.GET.get('cls')
        if not cls_id:
            raise ESPError("No class specified!", log=False)

        # Select the class
        try:
            cls_id = int(cls_id)
        except (ValueError, TypeError):
            raise ESPError("Invalid integer for class ID!", log=False)

        classes = ClassSubject.objects.filter(id=cls_id)
        if len(classes) == 0:
            raise ESPError("No class found matching this ID!", log=False)
        if len(classes) != 1:
            raise ESPError("Something weird happened, more than one class found matching this ID.", log=False)
        cls = classes[0]

        if not request.user.canEdit(cls):
            return render_to_response(self.baseDir()+'cannoteditclass.html', request, {})

        # Select the correct action
        if cls.category == self.program.open_class_category:
            action = 'editopenclass'
        else:
            action = 'edit'

        return self.makeaclass_logic(request, tl, one, two, module, extra, prog, cls, action, populateonly = True)

    @aux_call
    @needs_teacher
    @meets_deadline('/Classes/Create/Class')
    def copyclasses(self, request, tl, one, two, module, extra, prog):
        context = {}
        context['all_class_list'] = request.user.getTaughtClasses()
        context['noclasses'] = (len(context['all_class_list']) == 0)
        return render_to_response(self.baseDir()+'listcopyclasses.html', request, context)

    @aux_call
    @needs_teacher
    @user_passes_test(
        lambda moduleObj, request: moduleObj.open_class_reg_is_open(),
        (
            'the deadline Teacher/Classes/Create/OpenClass '
            'or the setting ClassRegModuleInfo.open_class_registration were'
        ),
    )
    def makeopenclass(self, request, tl, one, two, module, extra, prog, newclass = None):
        return self.makeaclass_logic(request, tl, one, two, module, extra, prog, newclass = None, action = 'createopenclass')

    def makeaclass_logic(self, request, tl, one, two, module, extra, prog, newclass = None, action = 'create', populateonly = False):
        """
        The logic for the teacher class registration form.

        A brief description of some of the key arguments:
        - newclass -- The class object from which to fill in the data
        - action -- What action is the form performing? Options are 'create',
              'createopenclass', 'edit', 'editopenclass'
        - populateonly -- If True and newclass is specified, the form will only
              populate the fields, rather than keeping track of which class they
              came from and saving edits back to that. This is used for the class
              copying logic.
        """

        context = {'module': self}

        if request.method == 'POST' and 'class_reg_page' in request.POST:
            if not self.deadline_met():
                return self.goToCore(tl)

            ccc = ClassCreationController(self.program)

            try:
                save_action = request.POST.get('save_action', 'submit')

                if save_action in ('draft', 'discard_draft'):
                    # Draft actions are only allowed in create flows or when
                    # editing an existing draft.  Reject for non-draft edits.
                    if action not in ('create', 'createopenclass'):
                        if newclass is None or newclass.status != ClassStatus.DRAFT:
                            raise ESPError(
                                "Draft saving is only available when creating a new class or editing a class in draft status.",
                                log=False)

                if save_action == 'discard_draft':
                    if newclass is not None:
                        draft = newclass
                    else:
                        draft = (ccc.get_draft_by_id(request.user, request.POST.get('class_id'))
                                 or ccc.get_existing_draft(request.user, action))
                    if draft is not None and draft.status == ClassStatus.DRAFT:
                        draft.delete()
                    if action in ('create', 'createopenclass'):
                        # Send the teacher back to an empty form for this flow.
                        return HttpResponseRedirect(request.path + '?draft_discarded=true')
                    # The edit URL points at the class we just deleted.
                    return self.goToCore(tl)
                elif save_action == 'draft':
                    newclass = ccc.save_class_draft(request.user, request.POST, extra, action)
                    # For drafts, return to the form with a success message.
                    # Use request.path (no query string) to avoid accumulating
                    # duplicate draft_saved params on repeated saves.
                    return HttpResponseRedirect(request.path + '?draft_saved=true')
                else:
                    # If an existing draft is being submitted, validate and
                    # promote it via submit_draft to avoid orphaned drafts.
                    if newclass is None and action in ('create', 'createopenclass'):
                        # The form posts class_id only when it was populated from a
                        # draft, so the class-copy flow still creates a new class.
                        newclass = ccc.get_draft_by_id(request.user, request.POST.get('class_id'))
                    if newclass is not None and newclass.status == ClassStatus.DRAFT:
                        if action in ('create', 'edit'):
                            newclass = ccc.submit_draft(request.user, request.POST, newclass.id)
                        elif action in ('createopenclass', 'editopenclass'):
                            newclass = ccc.submit_draft(request.user, request.POST, newclass.id, form_class=TeacherOpenClassRegForm)
                    elif action == 'create':
                        newclass = ccc.makeaclass(request.user, request.POST)
                    elif action == 'createopenclass':
                        newclass = ccc.makeaclass(request.user, request.POST, form_class=TeacherOpenClassRegForm)
                    elif action == 'edit':
                        newclass = ccc.editclass(request.user, request.POST, extra)
                    elif action == 'editopenclass':
                        newclass = ccc.editclass(request.user, request.POST, extra, form_class=TeacherOpenClassRegForm)

                    for sec in ccc.undeleted_sections:
                        num_students = sec.num_students()
                        messages.warning(request, f"Could not remove section {sec.emailcode()}: {num_students} student{'s are' if num_students != 1 else ' is'} enrolled in it.")

                    do_question = bool(ProgramModule.objects.filter(handler="TeacherReviewApps", program=self.program))

                    if do_question:
                        return HttpResponseRedirect(newclass.parent_program.get_teach_url() + "app_questions")
                    if request.POST.get('manage') == 'manage':
                        if request.POST['manage_submit'] == 'reload':
                            return HttpResponseRedirect(request.get_full_path()+'?manage=manage')
                        elif request.POST['manage_submit'] == 'manageclass':
                            return HttpResponseRedirect(f'/manage/{self.program.getUrlBase()}/manageclass/{extra}')
                        elif request.POST['manage_submit'] == 'dashboard':
                            return HttpResponseRedirect('/manage/%s/dashboard' % self.program.getUrlBase())
                        elif request.POST['manage_submit'] == 'main':
                            return HttpResponseRedirect('/manage/%s/main' % self.program.getUrlBase())
                    return self.goToCore(tl)

            except ClassCreationValidationError as e:
                reg_form = e.reg_form
                resource_formset = e.resource_formset
                #   Set context['class'] to prevent creating a second class.
                if newclass is not None:
                    context['class'] = newclass

        else:
            # Resume an existing draft for create actions.
            if action in ['create', 'createopenclass'] and newclass is None:
                newclass = ClassCreationController(self.program).get_existing_draft(request.user, action)

            # With static resource requests, we need to display a form
            # each available type --- there's no way to add the types
            # that we didn't start out with
            # Thus, if default_restype isn't set, we display everything
            # potentially relevant
            resource_types = prog.getResourceTypes(include_classroom=True,
                                                   include_global=Tag.getBooleanTag('allow_global_restypes'),
                                                   include_hidden=False)
            resource_types = list(resource_types)
            resource_types.reverse()

            if newclass is not None:
                current_data = newclass.__dict__
                # Duration can end up with rounding errors. Pick the closest.
                old_delta = None
                # Technically, this is a "backwards compatibility" field, so we put in a hack
                # for the "correct" usage. This feels silly. Why are ClassSections allowed different
                # durations when every interface assumes they're identical?
                current_duration = current_data['duration'] or newclass.sections.all()[0].duration
                rounded_duration = 0
                for k, v in self.crmi.getDurations() + [(0, '')]:
                    new_delta = abs( k - current_duration )
                    if old_delta is None or new_delta < old_delta:
                        old_delta = new_delta
                        rounded_duration = k
                current_data['duration'] = rounded_duration
                current_data['category'] = newclass.category.id
                current_data['num_sections'] = newclass.sections.count()
                current_data['allow_lateness'] = newclass.allow_lateness
                current_data['title'] = newclass.title
                current_data['url']   = newclass.emailcode()
                min_grade = newclass.grade_min
                max_grade = newclass.grade_max
                if Tag.getProgramTag('grade_ranges', prog):
                    current_data['grade_range'] = str([min_grade, max_grade])
                for field_name in get_custom_fields():
                    if field_name in newclass.custom_form_data:
                        current_data[field_name] = newclass.custom_form_data[field_name]
                if newclass.optimal_class_size_range:
                    current_data['optimal_class_size_range'] = newclass.optimal_class_size_range.id
                if newclass.allowable_class_size_ranges.all():
                    current_data['allowable_class_size_ranges'] = list(newclass.allowable_class_size_ranges.all().values_list('id', flat=True))

                # Makes importing a class from a previous program work
                # These are the only three fields that can currently be hidden
                # If another one is added later, this will need to be changed
                hidden_fields = Tag.getProgramTag('teacherreg_hide_fields', prog)
                if hidden_fields:
                    if 'grade_min' in hidden_fields:
                        current_data['grade_min'] = Tag.getProgramTag('teacherreg_default_min_grade', prog)
                    if 'grade_max' in hidden_fields:
                        current_data['grade_max'] = Tag.getProgramTag('teacherreg_default_max_grade', prog)
                    if 'class_size_max' in hidden_fields:
                        current_data['class_size_max'] = Tag.getProgramTag('teacherreg_default_class_size_max', prog)

                if not populateonly:
                    context['class'] = newclass

                if action=='edit':
                    reg_form = TeacherClassRegForm(self.crmi, initial=current_data)
                elif action=='editopenclass':
                    reg_form = TeacherOpenClassRegForm(self.crmi, initial=current_data)
                elif action=='create':
                    reg_form = TeacherClassRegForm(self.crmi, initial=current_data)
                elif action=='createopenclass':
                    reg_form = TeacherOpenClassRegForm(self.crmi, initial=current_data)

                #   Todo...
                ds = newclass.default_section()
                class_requests = ResourceRequest.objects.filter(target=ds)
                #   Program the multiple-checkbox forms if static requests are used.
                resource_formset = ResourceRequestFormSet(resource_type=resource_types, prefix='request')
                initial_requests = {}
                for x in class_requests:
                    if x.res_type.name not in initial_requests:
                        initial_requests[x.res_type.name]  = []
                    initial_requests[x.res_type.name].append(x.desired_value)
                for form in resource_formset.forms:
                    field = form.fields['desired_value']
                    if field.label in initial_requests:
                        field.initial = initial_requests[field.label]
                        if form.resource_type.only_one and len(field.initial):
                            field.initial = field.initial[0]

            else:
                if action=='create':
                    reg_form = TeacherClassRegForm(self.crmi)
                elif action=='createopenclass':
                    reg_form = TeacherOpenClassRegForm(self.crmi)

                #   Provide initial forms: a request for each provided type, but no requests for new types.
                resource_formset = ResourceRequestFormSet(resource_type=resource_types, prefix='request')

        context['tl'] = 'teach'
        context['one'] = one
        context['two'] = two
        context['form'] = reg_form
        context['formset'] = resource_formset
        context['resource_types'] = self.program.getResourceTypes(include_classroom=True)
        context['classroom_form_advisories'] = 'classroom_form_advisories'
        context['grade_range_popup'] = Tag.getBooleanTag('grade_range_popup', self.program)

        if newclass is None:
            context['addoredit'] = 'Add'
        else:
            context['addoredit'] = 'Edit'

        context['classes'] = {
            0: {
                'type': 'class',
                'link': 'makeaclass',
                'reg_open': self.class_reg_is_open(),
            },
            1: {
                'type': self.program.open_class_category.category,
                'link': 'makeopenclass',
                'reg_open': self.open_class_reg_is_open(),
            }
        }
        if action == 'create' or action == 'edit':
            context['isopenclass'] = 0
        elif action == 'createopenclass' or action == 'editopenclass':
            context['isopenclass'] = 1
            context['grade_range_popup'] = False
            context['classroom_form_advisories'] += '__open_class'
        context['classtype'] = context['classes'][context['isopenclass']]['type']
        context['otherclass'] = context['classes'][1 - context['isopenclass']]
        context['qsd_name'] = 'classedit_' + context['classtype']

        # Show the draft button in create flows, and also when editing a class
        # that is still in draft status (but not when editing an already-submitted class).
        context['show_draft_button'] = (
            action in ('create', 'createopenclass')
            or (newclass is not None and newclass.status == ClassStatus.DRAFT)
        )
        # Only offer to discard once something has actually been saved.
        context['has_draft'] = (
            not populateonly
            and newclass is not None
            and newclass.status == ClassStatus.DRAFT
        )
        context['manage'] = False
        context['sectionNums'] = prog.countTimeSlots()
        context['no_durations'] = len(context['sectionNums']) == 0
        context['is_admin'] = request.user.isAdministrator()

        if ((request.method == "POST" and request.POST.get('manage') == 'manage') or
            (request.method == "GET" and request.GET.get('manage') == 'manage') or
            (tl == 'manage' and 'class' in context)) and request.user.isAdministrator():
            context['manage'] = True
            if self.program.program_modules.filter(handler='ClassFlagModule').exists():
                context['show_flags'] = True
                context['flag_types'] = ClassFlagType.get_flag_types(self.program)

        return render_to_response(self.baseDir() + 'classedit.html', request, context)

    @aux_call
    @needs_teacher
    def teacherlookup(self, request, tl, one, two, module, extra, prog, newclass = None):

        # Search for teachers with names that start with search string
        if 'name' not in request.GET and 'name' not in request.POST:
            return self.goToCore(tl)

        return TeacherClassRegModule.teacherlookup_logic(request, tl, one, two, module, extra, prog, newclass)

    @staticmethod
    def teacherlookup_logic(request, tl, one, two, module, extra, prog, newclass = None):
        limit = 10
        Q_teacher = Q(groups__name="Teacher")

        queryset = ESPUser.objects.filter(Q_teacher)

        if not 'name' in request.GET:
            startswith = request.POST['name']
        else:
            startswith = request.GET['name']
        s = ''
        spaces = ''
        after_comma = False
        for char in startswith:
            if char == ' ':
                if not after_comma:
                    spaces += ' '
            elif char == ',':
                s += ','
                spaces = ''
                after_comma = True
            else:
                s += spaces + char
                spaces = ''
                after_comma = False
        startswith = s
        parts = [x.strip('*') for x in startswith.split(',')]

        #   Don't return anything if there's no input.
        if len(parts[0]) > 0:
            Q_name = Q(last_name__istartswith=parts[0])

            if len(parts) > 1:
                Q_name = Q_name & Q(first_name__istartswith=parts[1])

            # Isolate user objects
            queryset = queryset.filter(Q_name)[:(limit*10)]
            user_dict = {}
            for user in queryset:
                user_dict[user.id] = user
            users = list(user_dict.values())

            # Construct combo-box items
            obj_list = [{'name': f"{user.last_name}, {user.first_name}", 'username': user.username, 'id': user.id} for user in users]
        else:
            obj_list = []

        return JsonResponse(obj_list, safe=False)

    def get_msg_vars(self, user, key):
        if key == 'full_classes':
            return user.getFullClasses_pretty(self.program)

        return ''

    class Meta:
        proxy = True
        app_label = 'modules'
