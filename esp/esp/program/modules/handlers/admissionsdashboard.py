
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

from esp.program.modules.base import ProgramModuleObj, needs_teacher, main_call, aux_call
from esp.utils.web import render_to_response
from esp.utils.decorators import json_response
from esp.application.models import StudentProgramApp, StudentClassApp

from django.http import HttpResponse, Http404
import json
from esp.utils.ids import filter_by_id, get_by_id_or_404, parse_id

class AdmissionsDashboard(ProgramModuleObj):
    doc = """A dashboard for Junction core teachers to review applications for their class.
    Not to be confused with TeacherReviewApps, the app questions module."""

    @classmethod
    def module_properties(cls):
        return [{
                "admin_title": "Teacher Admissions Dashboard",
                "link_title": "Admissions Dashboard",
                "module_type": "teach",
                "choosable": 0,
                },
                {
                "admin_title": "Admin Admissions Dashboard",
                "link_title": "Admissions Dashboard",
                "module_type": "manage",
                "choosable": 0,
                }]

    @staticmethod
    def reviewable_apps(user, prog):
        """The program's class applications that user may view and update."""
        classapps = StudentClassApp.objects.filter(app__program=prog)
        if not user.isAdmin(prog):
            classapps = classapps.filter(subject__in=user.getTaughtClassesFromProgram(prog),
                                         app__admin_status=StudentProgramApp.APPROVED)
        return classapps

    @main_call
    @needs_teacher
    def admissions(self, request, tl, one, two, module, extra, prog):
        if request.user.isAdmin(prog):
            classes = prog.classes()
        else:
            classes = request.user.getTaughtClassesFromProgram(prog)
        admin_status_choices = StudentProgramApp._meta.get_field('admin_status').choices
        teacher_rating_choices = StudentClassApp._meta.get_field('teacher_rating').choices
        decision_action_choices = [('admit', 'Admit'), ('unadmit', 'Unadmit'), ('waitlist', 'Waitlist')]
        return render_to_response(self.baseDir() + 'admissions.html',
                                  request,
                                  {'classes': classes,
                                   'admin_status_choices': admin_status_choices,
                                   'teacher_rating_choices': teacher_rating_choices,
                                   'decision_action_choices': decision_action_choices})

    @aux_call
    @needs_teacher
    @json_response(None)
    def apps(self, request, tl, one, two, module, extra, prog):
        classapps = self.reviewable_apps(request.user, prog)
        if extra:
            subject_id = parse_id(extra)
            if subject_id is not None:
                classapps = classapps.filter(subject__id=subject_id)
            else:
                classapps = classapps.none()
        if tl != 'manage':
            classapps = classapps.filter(app__admin_status=StudentProgramApp.APPROVED)

        show_admin_details = tl == 'manage' and request.user.isAdmin(prog)
        # Read only the fields needed for the JSON response. Constructing a
        # StudentClassApp would access its app in __init__, even with select_related.
        fields = ('id', 'app_id', 'app__user_id', 'app__user__first_name', 'app__user__last_name',
                  'subject_id', 'subject__title', 'teacher_rating', 'teacher_ranking',
                  'teacher_comment', 'student_preference')
        if show_admin_details:
            fields += ('app__admin_status', 'app__admin_comment')
        classapps = list(classapps.values(*fields))

        if show_admin_details:
            # Include decisions for all choices of each listed application,
            # even if the listing is filtered to a single subject.
            decision_lines = {classapp['app_id']: [] for classapp in classapps}
            decisions = StudentClassApp.objects.filter(
                app_id__in=decision_lines.keys(),
                admission_status__in=(StudentClassApp.ADMITTED, StudentClassApp.WAITLIST),
            ).order_by('admission_status', 'pk').values_list('app_id', 'admission_status', 'subject__title')
            for app_id, status, title in decisions:
                lines = decision_lines[app_id]
                if status == StudentClassApp.ADMITTED:
                    # ADMITTED sorts before WAITLIST; as in admitted_to_class(),
                    # an application must not have more than one admission.
                    assert not lines
                    lines.append(f'Admitted: {title}')
                else:
                    lines.append(f'Waitlisted: {title}')
            decision_status = {app_id: '\n'.join(lines) for app_id, lines in decision_lines.items()}

        results = []
        for classapp in classapps:
            result = {}
            result['id'] = classapp['id']
            # Match ESPUser.name(), including the space when a name is blank.
            result['user'] = {'id': classapp['app__user_id'],
                              'name': f"{classapp['app__user__first_name']} {classapp['app__user__last_name']}"}
            result['subject'] = {'id': classapp['subject_id'],
                                 'title': classapp['subject__title']}
            result['teacher_rating'] = classapp['teacher_rating']
            result['teacher_ranking'] = classapp['teacher_ranking']
            result['teacher_comment'] = classapp['teacher_comment']
            result['student_preference'] = classapp['student_preference']
            if show_admin_details:
                result['admin_status'] = classapp['app__admin_status']
                result['admin_comment'] = classapp['app__admin_comment']
                result['decision_status'] = decision_status[classapp['app_id']]
            results.append(result)
        return {'apps': results}

    @aux_call
    @needs_teacher
    def app(self, request, tl, one, two, module, extra, prog):
        try:
            classapp = get_by_id_or_404(self.reviewable_apps(request.user, prog), extra)
        except Http404:
            return self.goToCore(tl) # XXX: more useful error here.
        content = classapp.get_teacher_view(prog)
        return HttpResponse(content)

    @aux_call
    @needs_teacher
    @json_response(None)
    def update_apps(self, request, tl, one, two, module, extra, prog):
        if request.method == 'POST':
            updated = []

            changes_data = request.POST.get('changes')
            if not changes_data:
                return {'success': 0, 'error': 'Missing changes data'}

            try:
                changes = json.loads(changes_data)
            except (ValueError, TypeError):
                return {'success': 0, 'error': 'Invalid JSON data'}

            classapps = self.reviewable_apps(request.user, prog)
            for app_id, change in changes.items():
                classapp = filter_by_id(classapps, app_id).first()
                if classapp is None:
                    continue

                classapp.teacher_rating = change.get('teacher_rating', classapp.teacher_rating)
                classapp.teacher_ranking = change.get('teacher_ranking', classapp.teacher_ranking)
                classapp.teacher_comment = change.get('teacher_comment', classapp.teacher_comment)
                classapp.save()

                if request.user.isAdmin(prog):
                    app = classapp.app
                    app.admin_status = change.get('admin_status', app.admin_status)
                    app.admin_comment = change.get('admin_comment', app.admin_comment)
                    app.save()
                    decision_action = change.get('decision_action')
                    if decision_action == 'admit':
                        classapp.admit()
                    elif decision_action == 'unadmit':
                        classapp.unadmit()
                    elif decision_action == 'waitlist':
                        classapp.waitlist()

                updated.append(app_id)

            return {'success': 1, 'updated': updated}

    def isStep(self):
        return False

    class Meta:
        proxy = True
        app_label = 'modules'
