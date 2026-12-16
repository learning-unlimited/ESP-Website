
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
from django.http     import Http404, HttpResponseNotAllowed, HttpResponseRedirect
from django.utils.http import url_has_allowed_host_and_scheme
from esp.users.views import search_for_user
from esp.utils.web import render_to_response
from esp.program.modules.base import ProgramModuleObj, needs_student_in_grade, needs_onsite, needs_onsite_no_switchback, main_call, aux_call
from esp.program.modules.handlers.programprintables import ProgramPrintables
from esp.users.models import ESPUser
from esp.utils.models import Printer, PrintRequest
from esp.utils.ids import get_by_id_or_404, parse_id

class OnsiteClassSchedule(ProgramModuleObj):
    doc = """Get and/or print a student's schedule for the program."""

    @classmethod
    def module_properties(cls):
        return {
            "admin_title": "Onsite Scheduling for Students",
            "link_title": "Scheduling and Class Changes",
            "module_type": "onsite",
            "seq": 30,
            "choosable": 1,
            }

    def _is_onsite_or_admin(self, request):
        """Same test as needs_onsite_no_switchback: onsite or admin, either
        directly or as the original user behind a morph."""
        user = request.user
        if user.isOnsite(self.program) or user.isAdmin(self.program):
            return True
        user.updateOnsite(request)
        ouser = user.get_old(request)
        return bool(user.other_user and (ouser.isOnsite(self.program) or ouser.isAdmin(self.program)))

    @aux_call
    @needs_student_in_grade
    def printschedule(self, request, tl, one, two, module, extra, prog):#(self, request, *args, **kwargs):
        '''Sends a schedule printing request to the schedule-printing script.  Defaults to the current (probably onsite-morphed) user, but onsite users and admins can name another user in the "user" POST parameter.  Creates a PrintRequest, so it only accepts POST.'''
        if request.method != 'POST':
            return HttpResponseNotAllowed(['POST'])

        if 'user' in request.POST:
            # Check permission before the lookup, so students can't probe which ids exist.
            if parse_id(request.POST['user']) != request.user.id and not self._is_onsite_or_admin(request):
                response = render_to_response('errors/program/notonsite.html', request, {})
                response.status_code = 403
                return response
            user = get_by_id_or_404(ESPUser, request.POST['user'])
        else:
            user = request.user

        printer = request.POST.get('printer')
        if printer is not None:
            try:
                printer = Printer.objects.get(name=printer)
            except Printer.DoesNotExist:
                raise Http404('No such printer.')

        redirectURL = request.POST.get('next')
        if not redirectURL or not url_has_allowed_host_and_scheme(
                url=redirectURL,
                allowed_hosts={request.get_host()},
                require_https=request.is_secure()):
            redirectURL = '/learn/%s/studentreg' % self.program.getUrlBase()

        PrintRequest.objects.create(user=user, printer=printer)
        return HttpResponseRedirect(redirectURL)

    @aux_call
    @needs_onsite_no_switchback
    def studentschedule(self, request, *args, **kwargs):
        if 'user' in request.GET:
            user = get_by_id_or_404(ESPUser, request.GET['user'])
        else:
            user = request.user

        #  onsite=False since we probably want a PDF
        return ProgramPrintables.get_student_schedules(request, [user], self.program, onsite=False)


    @main_call
    @needs_onsite
    def schedule_students(self, request, tl, one, two, module, extra, prog):
        """ Redirect to student registration, having morphed into the desired
        student. """

        if request.method == 'POST' and 'student_selected' in request.POST:
            student_selected = request.POST.get('student_selected', '').strip()
            if not student_selected:
                return render_to_response('program/modules/onsiteclassschedule/schedule_students.html', request, {'program': self.program, 'error': 'Please select a student.'})
            try:
                user = ESPUser.getAllOfType('Student', False).get(id=int(student_selected))
                request.user.switch_to_user(request,
                                         user,
                                         self.getCoreURL(tl),
                                         'OnSite Registration!',
                                         True)
                return HttpResponseRedirect('/learn/%s/studentreg' % self.program.getUrlBase())
            except (TypeError, ValueError, ESPUser.DoesNotExist):
                return render_to_response('program/modules/onsiteclassschedule/schedule_students.html', request, {'program': self.program, 'error': 'Invalid student selected.'})

        if 'advanced' in request.GET or request.GET.get('op') == 'usersearch' or (request.method == 'POST' and 'base_list' in request.POST):
            user, found = search_for_user(request, ESPUser.getAllOfType('Student', False), add_to_context = {'tl': 'onsite', 'module': self.module.link_title})
            if not found:
                return user

            request.user.switch_to_user(request,
                                     user,
                                     self.getCoreURL(tl),
                                     'OnSite Registration!',
                                     True)

            return HttpResponseRedirect('/learn/%s/studentreg' % self.program.getUrlBase())

        return render_to_response('program/modules/onsiteclassschedule/schedule_students.html', request, {'program': self.program})


    class Meta:
        proxy = True
        app_label = 'modules'
