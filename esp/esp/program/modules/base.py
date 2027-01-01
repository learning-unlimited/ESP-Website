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
""" This module houses the base ProgramModuleObj from which all module handlers are derived.
    There are many useful and magical functions provided in here, most of which can be called
    from within the program handler.
"""
from datetime import datetime
from functools import wraps
import logging
logger = logging.getLogger(__name__)

from django.db import models
from django.db.models import Q
from django.contrib.auth.models import Group
from django.utils.html import format_html

from esp.program.models import Program, ProgramModule
from esp.users.models import ESPUser, Permission, Record
from esp.utils.expirable_model import ExpirableModel
from esp.utils.web import render_to_response
from argcache import cache_function
from django.http import HttpResponseRedirect, Http404
from django.contrib.auth import REDIRECT_FIELD_NAME
from django.conf import settings
from urllib.parse import quote
from django.template.loader import get_template
from django.template import TemplateDoesNotExist

from django.core.exceptions import ImproperlyConfigured
from esp.middleware import ESPError
from esp.middleware.threadlocalrequest import get_current_request

def _login_redirect(request):
    return HttpResponseRedirect(
        f'{settings.LOGIN_URL}?{REDIRECT_FIELD_NAME}={quote(request.get_full_path())}')

class CoreModule(object):
    """
    All core modules should derive from this.
    """
    # Views that users can open before completing the required modules; see findModule.
    views_before_required_modules = ()

class ProgramModuleObj(ExpirableModel):
    # Class-level attributes that subclasses can override.
    # Use immutable defaults to avoid accidental cross-module mutation.
    always_enabled = False
    seq_locked = False
    conflicts_with = ()
    permission_types = ()
    # Whether the student registration main page still shows the module outside its window, without ways to
    # change anything. get_checklist_context() sets view_only on the modules this applies to.
    view_only_outside_window = False
    view_only = False

    def get_permission_types(self):
        """
        Return a list or tuple of Permission strings from PERMISSION_CHOICES_FLAT
        associated with this module.
        Subclasses can override the class attribute `permission_types` or this method.
        """
        return self.permission_types

    def sync_permissions(self):
        """
        Synchronize this module's start_date and end_date with the backend Permission table
        for all associated permission_types.
        Skips synchronization if get_permission_types() returns empty.
        """
        perm_types = self.get_permission_types()
        if not perm_types:
            return

        tl_to_role = {'learn': 'Student', 'teach': 'Teacher', 'volunteer': 'Volunteer'}
        for perm_type in perm_types:
            role_name = None
            if perm_type.startswith("Student"):
                role_name = "Student"
            elif perm_type.startswith("Teacher"):
                role_name = "Teacher"
            elif perm_type.startswith("Volunteer"):
                role_name = "Volunteer"
            elif hasattr(self.module, 'module_type') and self.module.module_type in tl_to_role:
                role_name = tl_to_role[self.module.module_type]

            if not role_name:
                logger.warning(
                    "sync_permissions: could not determine role for permission_type=%s (module=%s)",
                    perm_type,
                    getattr(self.module, 'handler', getattr(self.module, 'id', None)),
                )
                continue

            group = Group.objects.filter(name=role_name).first()
            if not group:
                logger.warning(
                    "sync_permissions: group %s not found; skipping permission_type=%s",
                    role_name,
                    perm_type,
                )
                continue

            perms = Permission.objects.filter(
                program=self.program,
                role=group,
                permission_type=perm_type,
                user__isnull=True,
                user_filter__isnull=True
            )
            if perms.exists():
                perms.update(start_date=self.start_date, end_date=self.end_date)
            else:
                Permission.objects.create(
                    program=self.program,
                    role=group,
                    permission_type=perm_type,
                    start_date=self.start_date,
                    end_date=self.end_date,
                    user=None,
                    user_filter=None
                )

    start_date = models.DateTimeField(blank=True, null=True, default=None,
                                      help_text="If blank, has always started.")
    program  = models.ForeignKey(Program, on_delete=models.CASCADE)
    module   = models.ForeignKey(ProgramModule, on_delete=models.CASCADE)
    seq      = models.IntegerField()
    required = models.BooleanField(default=False)
    required_label = models.CharField(max_length=80, blank=True, null=False, default="")
    link_title = models.CharField(max_length=64, blank=True, null=False, default="",
                                  help_text="Override the default link title for this program. Leave blank to use the module's default.")

    def docs(self):
        if hasattr(self, 'doc') and self.doc is not None and str(self.doc).strip() != '':
            return self.doc
        return self.module.link_title

    def __str__(self):
        return f'"{self.module.admin_title}" for "{self.program}"'

    def _get_views_by_call_tag(self, tags):
        """ We define decorators below (aux_call, main_call, etc.) which allow
            methods within the ProgramModuleObj subclass to be tagged with
            metadata.  At the moment, this metadata is a string stored in the
            'call_tag' attribute.  This function searches the methods of the
            current program module to find those that match the list supplied
            in the 'tags' argument. """
        result = []

        #   Filter out attributes that we don't want to look at: attributes of
        #   ProgramModuleObj, including Django stuff
        key_set = set(dir(self)) - set(dir(ProgramModuleObj)) - set(self.__class__._meta.get_fields())
        for key in key_set:
            #   Fetch the attribute, now that we're confident it's safe to look at.
            item = getattr(self, key)
            #   This is a hack to test whether the item is a bound method,
            #   maybe there is a better way.
            if isinstance(item, type(self._get_views_by_call_tag)) and hasattr(item, 'call_tag'):
                if item.call_tag in tags:
                    result.append(key)

        return result

    @property
    def main_view(self):
        """The name of the module's main view."""
        if not hasattr(self, '_main_view'):
            main_views = self._get_views_by_call_tag(['Main Call'])
            if len(main_views) > 1:
                raise ESPError("Module %s has multiple main calls." % self.module.handler)
            elif main_views:
                self._main_view = main_views[0]
            else:
                self._main_view = None
        return self._main_view

    def _main_view_deadlines(self):
        """The names of the deadlines that the module's main view checks (see meets_deadline)."""
        view = getattr(self, self.main_view) if self.main_view else None
        while view is not None and not hasattr(view, 'deadline_extensions'):
            view = getattr(view, 'method', None)
        if view is None:
            return []
        prefix = {'learn': 'Student', 'teach': 'Teacher', 'volunteer': 'Volunteer'}[self.module.module_type]
        return [prefix + extension for extension in view.deadline_extensions]

    def _own_deadlines(self):
        """The deadlines that its main view checks or, for modules without any (such as class registration, which is
        on the registration main page), the ones it is scheduled with."""
        return self._main_view_deadlines() or self.permission_types

    def next_deadline(self, user):
        """When the module's own deadlines open for the user, if they're closed now but one will."""
        return self._deadline_state(user, self._own_deadlines())[1]

    def still_to_open(self, user, onsite=False):
        """Whether the module hasn't opened for the user yet: its window is still to start, or its own deadlines are
        and none has been open for them before. Deadlines don't hold 'onsite' students."""
        if self.has_ended(user):
            return False
        if not self.is_valid():
            return True
        # Some modules' is_open() also depends on their deadlines (see StudentRegTwoPhase)
        if onsite or (self.is_open(user) and not self.next_deadline(user)):
            return False
        return not self._deadlines_opened_before(user)

    def _deadlines_opened_before(self, user):
        """Whether the module's own deadlines were open for the user at some point, but have closed since."""
        for name in self._own_deadlines():
            ends = Permission.q_permissions_on_program(
                Q(user=user) | Q(user=None), name, self.program, is_valid=False,
            ).filter(end_date__lt=datetime.now()).values_list('end_date', flat=True).distinct()
            if any(_deadline_open(user, name, self.program, when=end) for end in ends):
                return True
        return False

    def main_view_deadline_state(self, user):
        """Whether the deadlines that the module's main view checks (see meets_deadline) let the user open it:
        'open', 'upcoming' or 'closed', and when it opens if it's upcoming."""
        return self._deadline_state(user, self._main_view_deadlines())

    def _deadline_state(self, user, names):
        if not names or any(_deadline_open(user, name, self.program) for name in names):
            return 'open', None
        opens = []
        for name in names:
            starts = Permission.q_permissions_on_program(
                Q(user=user) | Q(user=None), name, self.program, is_valid=False,
            ).filter(start_date__gt=datetime.now())
            if self.end_date:
                #   The module will have closed by then
                starts = starts.filter(start_date__lt=self.end_date)
            starts = starts.order_by('start_date').values_list('start_date', flat=True).distinct()
            opens += [start for start in starts if _deadline_open(user, name, self.program, when=start)][:1]
        return ('upcoming', min(opens)) if opens else ('closed', None)

    def main_view_fn(self, request, tl, one, two, call_txt, extra, prog):
        return getattr(self, self.main_view)(request, tl, one, two, call_txt, extra, prog)

    @property
    def views(self):
        if not hasattr(self, '_views'):
            self._views = self._get_views_by_call_tag(['Main Call', 'Aux Call'])
        return self._views

    def get_msg_vars(self, user, key):
        return None

    def getCoreURL(self, tl):
        import esp.program.modules.models
        modules = self.program.getModules(get_current_request().user, tl)
        for module in modules:
            if isinstance(module, CoreModule):
                return module.get_full_path()

    def goToCore(self, tl):
        return HttpResponseRedirect(self.getCoreURL(tl) or '/')

    def redirect_to_main_view(self):
        """Send the user to this module's main page, e.g. when a later step of a
        multi-step form is opened directly instead of being submitted."""
        return HttpResponseRedirect(self.get_full_path())

    def require_auth(self):
        return True

    @cache_function
    def findModuleObject(tl, call_txt, prog):
        """ This function caches the customized (augmented) program module object
            matching a particular view function and area. """
        #   Check for a module that has a matching main_call
        main_call_map = prog.getModuleViews(main_only=True)
        if (tl, call_txt) in main_call_map:
            return main_call_map[(tl, call_txt)]

        #   Check for a module that has a matching aux_call
        all_call_map = prog.getModuleViews(main_only=False)
        if (tl, call_txt) in all_call_map:
            return all_call_map[(tl, call_txt)]

        #   If no module matched those criteria, we are looking for a page that does not exist.
        raise Http404

    #   Program.getModules cache takes care of our dependencies
    findModuleObject.depend_on_cache(Program.getModules_cached, lambda **kwargs: {})
    findModuleObject = staticmethod(findModuleObject)

    #   The list of modules in a particular category (student reg, teacher reg)
    #   is accessed frequently and should be cached.
    @cache_function
    def findRequiredModules(self):
        """Includes only required modules"""
        prog = self.program
        module_type = self.module.module_type
        moduleobjs = [mod for mod in prog.getModules() if mod.module.module_type == module_type and mod.isRequired() == True]
        moduleobjs.sort(key=lambda mod: mod.seq)
        return moduleobjs
    #   Program.getModules cache takes care of our dependencies
    findRequiredModules.depend_on_cache(Program.getModules_cached, lambda **kwargs: {})

    @staticmethod
    def findModule(request, tl, one, two, call_txt, extra, prog):
        from esp.program.modules.handlers.studentregprofilemodule import StudentRegProfileModule
        from esp.program.modules.handlers.teacherregprofilemodule import TeacherRegProfileModule
        moduleobj = ProgramModuleObj.findModuleObject(tl, call_txt, prog)

        #   If a "core" module has been found:
        #   Put the user through a sequence of all required modules in the same category.
        #   Only do so if we've not blocked this behavior, though
        if tl not in ["manage", "json", "volunteer"] and isinstance(moduleobj, CoreModule):
            scrmi = prog.studentclassregmoduleinfo
            if scrmi.force_show_required_modules:
                if not_logged_in(request):
                    return _login_redirect(request)
                for m in moduleobj.findRequiredModules():
                    # Only a student lottery ('completed' gate) still holds these views
                    if call_txt in moduleobj.views_before_required_modules and m.gate_lifts != 'completed':
                        continue
                    m.request = request
                    if request.user.updateOnsite(request) and not isinstance(m, (StudentRegProfileModule, TeacherRegProfileModule)):
                        continue
                    if not isinstance(m, CoreModule) and m.main_view and m.gate_status(request.user) != 'passed':
                        if not m.is_open(request.user) and not m.has_ended(request.user):
                            #   A lottery holding the user before it opens
                            return m.gate_not_open(request, tl, prog)
                        return m.main_view_fn(request, tl, one, two, call_txt, extra, prog)

        #   If the module isn't "core" or the user did all required steps,
        #   call on the originally requested view.
        moduleobj.request = request
        if hasattr(moduleobj, call_txt):
            return getattr(moduleobj, call_txt)(request, tl, one, two, call_txt, extra, prog)

        raise Http404

    @staticmethod
    def _initial_defaults(prog, mod, old_prog = None):
        """ Field values to use when creating a new ProgramModuleObj row."""
        defaults = {'seq': mod.seq, 'required': mod.required}

        # If an old program is specified, use the seq and required values from that program
        if old_prog is not None:
            old_pmo = list(ProgramModuleObj.objects.filter(program = old_prog, module = mod)[:2])
            if len(old_pmo) == 1:
                defaults = {'seq': old_pmo[0].seq,
                            'required': old_pmo[0].required,
                            'required_label': old_pmo[0].required_label}

        # Populate initial start_date and end_date from program permission records,
        # even when copying: the old program's dates may already have passed
        try:
            handler_cls = mod.getPythonClass()
            perm_types = getattr(handler_cls, 'permission_types', ())
            if not perm_types and hasattr(handler_cls, 'get_permission_types'):
                perm_types = handler_cls.get_permission_types(handler_cls)
            if perm_types:
                role_by_module_type = {'learn': 'Student', 'teach': 'Teacher', 'volunteer': 'Volunteer'}
                role_name = role_by_module_type.get(getattr(mod, 'module_type', ''))
                if role_name:
                    perm_types = [pt for pt in perm_types if pt.startswith(role_name)] or perm_types
                group = Group.objects.filter(name=role_name).first() if role_name else None
                perm_qs = Permission.objects.filter(
                    program=prog,
                    permission_type__in=perm_types,
                    user__isnull=True,
                    user_filter__isnull=True,
                )
                if group:
                    perm_qs = perm_qs.filter(role=group)
                perm = perm_qs.order_by('id').first()
                if perm:
                    defaults['start_date'] = perm.start_date
                    defaults['end_date'] = perm.end_date
        except Exception:
            pass

        return defaults

    @staticmethod
    def getFromProgModule(prog, mod, old_prog = None):
        import esp.program.modules.models
        """ Return an appropriate module object for a Module and a Program.
           Note that all the data is forcibly taken from the ProgramModuleObj table """

        BaseModule = ProgramModuleObj.objects.filter(program = prog, module = mod).select_related('module').first()
        if BaseModule is None:
            #   Use get_or_create() to prevent a race condition
            BaseModule, _ = ProgramModuleObj.objects.get_or_create(
                program = prog, module = mod,
                defaults = ProgramModuleObj._initial_defaults(prog, mod, old_prog))

        ModuleObj   = mod.getPythonClass()()
        ModuleObj.__dict__.update(BaseModule.__dict__)

        return ModuleObj

    def baseDir(self):
        return 'program/modules/'+self.__class__.__name__.lower()+'/'

    def deadline_met(self, extension=''):

        #   Short-circuit the request middleware during testing, when we call
        #   this function without an actual request.
        if hasattr(self, 'user'):
            user = self.user
        else:
            request = get_current_request()
            user = request.user

        if not user or not self.program:
            raise ESPError(False)("There is no user or program object!")

        if self.module.module_type != 'learn' and self.module.module_type != 'teach':
            return True

        canView = user.isOnsite(self.program) or user.isAdministrator(self.program)

        if not canView:
            deadline = {'learn':'Student', 'teach':'Teacher'}[self.module.module_type]+extension
            canView = Permission.user_has_perm(user, deadline, program=self.program)

        return canView

    # important functions for hooks...
    @cache_function
    def get_full_path(self):
        return f'/{self.module.module_type}/{self.program.url}/{self.main_view}'
    get_full_path.depend_on_row('modules.ProgramModuleObj', 'self')
    get_full_path.depend_on_model('program.Program')

    def get_link_title(self):
        return self.link_title or self.module.link_title

    def makeLink(self):
        title = self.get_link_title()
        if not self.module.module_type == 'manage':
            tooltip = title
        else:
            tooltip = self.docs()

        return format_html('<a href="{}" title="{}" class="vModuleLink" >{}</a>',
                           self.get_full_path(), tooltip, title)

    def makeSelfCheckinLink(self):
        return self.makeLink()

    def get_setup_title(self):
        if hasattr(self, 'setup_title') and self.setup_title is not None and str(self.setup_title).strip() != '':
            return self.setup_title
        return self.get_link_title()

    def get_setup_path(self):
        if hasattr(self, 'setup_path') and self.setup_path is not None and str(self.setup_path).strip() != '':
            path = self.setup_path
        else:
            path = self.main_view
        return '/manage/' + self.program.url + '/' + path

    def makeSetupLink(self):
        title = self.get_setup_title()
        link = self.get_setup_path()
        return format_html('<a href="{}" title="{}">{}</a>', link, title, title)

    def makeButtonLink(self):
        if not self.module.module_type == 'manage':
            return format_html("""<div class="module_button">\
                                <a href="{}" class="module_link_large">
                                    <div class="module_link_main">{}</div>
                                </a>
                            </div>""", self.get_full_path(), self.module.link_title)

        return format_html('<a href="{}" title="{}" class="vModuleLink" >{}</a>',
                           self.get_full_path(), self.docs(), self.module.link_title)

    def useTemplate(self):
        """ Use a template if the `mainView' function doesn't exist. """
        return (not self.main_view)

    def isAdminPortalFeatured(self):
        """Don't display in the long list of additional modules if it's already featured
        in the main portion of the admin portal"""
        return self.module.handler in ['AdminCore', 'AdminMaterials',
                                       'ListGenModule', 'ResourceModule', 'CommModule',
                                       'VolunteerManage', 'ClassFlagModule', 'ProgramPrintables',
                                       'AJAXSchedulingModule', 'NameTagModule', 'TeacherEventsManageModule',
                                       'SurveyManagement',
                                       'AdminTestingModule', 'BatchClassRegModule', 'BigBoardModule',
                                       'CheckAvailabilityModule', 'ClassSearchModule', 'DeactivationModule',
                                       'GroupTextModule', 'MapGenModule', 'SchedulingCheckModule',
                                       'TeacherBigBoardModule', 'UserGroupModule', 'UserRecordsModule',
                                       'AccountingModule', 'FinAidApproveModule', 'LineItemsModule',
                                       'CreditCardViewer']
    def isOnSiteFeatured(self):
        """Don't display in the long list of additional modules if it's already featured
        in the main portion of the admin portal"""
        return self.module.handler in ['OnSiteCheckinModule', 'TeacherCheckinModule', 'OnSiteCheckoutModule',
                                       'OnsiteClassSchedule', 'OnSiteClassList', 'OnSiteRegister',
                                       'OnSiteAttendance', 'OnsitePaidItemsModule']
    def _resolve_user(self, user):
        """Return the user to use for per-user module logic.

        Precedence: explicit argument > self.user (set by getModules) >
        get_current_request().user (fallback for template calls).
        """
        if user is not None:
            return user
        if hasattr(self, 'user'):
            return self.user
        return get_current_request().user

    def isCompleted(self, user=None):
        return False

    def isRequired(self):
        return self.required

    hideNotRequired = False

    def prepare(self, context):
        return context

    def getTemplate(self):
        if self.module.inline_template:
            return f'program/modules/{self.__class__.__name__.lower()}/{self.module.inline_template}'
        return None

    def teacherDesc(self):
        """
        A dict of string keys to descriptions (strings).

        Keys should be consistent with those of the teachers method.
        """
        return {}

    def teachers(self, QObject=False):
        """
        A dict of string keys to lists/QuerySets of teachers.

        String keys should be distinct across modules, unless the modules are
        mutually exclusive. Used for features like computing stats for the
        dashboard and selecting users for the comm panel.
        """
        return {}

    def studentDesc(self):
        """
        A dict of string keys to descriptions (strings).

        Keys should be consistent with those of the students method.
        """
        return {}

    def students(self, QObject=False):
        """
        A dict of string keys to lists/QuerySets of students.

        String keys should be distinct across modules, unless the modules are
        mutually exclusive. Used for features like computing stats for the
        dashboard and selecting users for the comm panel.
        """
        return {}

    def volunteerDesc(self):
        """
        A dict of string keys to descriptions (strings).

        Keys should be consistent with those of the volunteers method.
        """
        return {}

    def volunteers(self, QObject=False):
        """
        A dict of string keys to lists/QuerySets of volunteers.

        String keys should be distinct across modules, unless the modules are
        mutually exclusive. Used for features like computing stats for the
        dashboard and selecting users for the comm panel.
        """
        return {}

    def isStep(self):
        return True

    #   Gating modules (the lotteries) hold users on their page in the
    #   required-module flow until the gate lifts: 'closed' once the module's
    #   window ends, even for users who have completed it; 'completed' only
    #   once the user completes it, even after the module closes.
    gate_lifts = None
    #   How the checklist refers to a gating module, e.g. 'the class lottery'.
    gate_label = ''

    #   is_open(), has_ended() and opens_at() describe the module's window for
    #   a user (the module's schedule, unless a handler adds its own rules).
    def is_open(self, user=None):
        return self.is_valid()

    def has_ended(self, user=None):
        return self.end_date is not None and self.end_date < datetime.now()

    def opens_at(self, user=None):
        """When the module opens, if that is set."""
        return self.start_date

    def gate_status(self, user=None):
        """Where the user stands with this module in the required-module flow.

        'todo': the user has something to do here.  'waiting': the user has
        done their part, but the gate hasn't lifted yet.  'refused': the gate
        won't lift for this user.  'passed': findModule moves on.  Modules that
        aren't gates are passed once completed or while outside their window.
        """
        if self.gate_lifts == 'completed':
            return 'passed' if self.isCompleted(user) else self.gate_pending_status(user)
        if self.gate_lifts == 'closed':
            if self.has_ended(user):
                return 'passed'
            return 'waiting' if not self.is_open(user) or self.isCompleted(user) else 'todo'
        return 'passed' if not self.is_open(user) or self.isCompleted(user) else 'todo'

    def gate_pending_status(self, user=None):
        """gate_status for an incomplete 'completed' gate; see StudentRegPhaseZero."""
        return 'todo'

    def gate_not_open(self, request, tl, prog):
        """The page findModule shows while this gate holds the user before it opens."""
        request.tl = tl
        return render_to_response('program/modules/gate_not_open.html', request, {'program': prog, 'module': self})

    def student_lottery_ahead(self, user):
        """The student lottery (a 'completed' gate) listed before this module, or at the same seq, that hasn't
        selected the user, if registration holds students at it.

        Until the student lottery selects them, students (including those who didn't enter) can only open
        the student registration pages listed before it. findModule holds them at the lottery on the
        registration main page and the core module's other pages, but not on other modules' pages.
        """
        from esp.program.modules.checklist import forces_required_modules
        if (self.gate_lifts == 'completed' or isinstance(self, CoreModule) or self.module.module_type != 'learn'
                or not forces_required_modules(self.program)):
            return None
        for m in self.program.getModules(tl='learn'):
            # A tie in seq leaves the order undefined, so a lottery at the same seq counts as before this module
            if m.gate_lifts == 'completed' and m.isRequired() and m.seq <= self.seq and m.gate_status(user) != 'passed':
                return m
        return None

    def inModulesList(self):
        return self.isStep()

    @classmethod
    def get_admin_search_entry(cls, program, tl, view_name, pmo):
        """
        Optional: return an AdminSearchEntry for this module's view so it
        appears in the Admin Dashboard search. Return None to use the default
        (title from link_title, category "Other", keywords from title).
        Define this in each module with title, category, and keywords so
        new modules are discoverable and keywords stay next to the code.
        """
        return None

    @classmethod
    def module_properties(cls):
        """
        Specify the properties of the ProgramModule row corresponding
        to this table.
        This function should return a dictionary with keys matching
        the field names of the ProgramModule table, with at least
        "link_title" and "module_type".
        """
        return []

    @classmethod
    def module_properties_autopopulated(cls):
        """
        Return a dictionary of the ProgramModule properties of this class.
        The dictionary will return the same dictionary as
        self.module_properties(), with the following values added if their
        corresponding keys don't already exist:
        - "handler"
        - "admin_title" (as "%(link_title)s (%(handler)s)")
        - "seq" (as 200)
        - "choosable" (as 0, namely that it displays as an option for admins to choose upon creating a new program)
        """

        props = cls.module_properties()

        def update_props(props):
            if not "handler" in props:
                props["handler"] = cls.__name__
            if not "admin_title" in props:
                props["admin_title"] = "%(link_title)s (%(handler)s)" % props
            if not "seq" in props:
                props["seq"] = 200
            if not "choosable" in props:
                props["choosable"] = 0
                raise AttributeError(f"Module `{cls.__name__}` doesn't have choosable property.")

        if isinstance(props, dict):
            props = [ props ]

        for prop in props:
            update_props(prop)

        return props

    class Meta:
        app_label = 'modules'
        unique_together = ('program', 'module')


# will check and depending on the value of tl
# will use .isTeacher or .isStudent()
def not_logged_in(request):
    return (not request.user or not request.user.is_authenticated or not request.user.id)

def usercheck_usetl(method):
    """
    Check that the user has the correct role based on tl.
    Will error if used on json or volunteer modules.
    """
    def _checkUser(moduleObj, request, tl, *args, **kwargs):
        error_map = {'learn': 'notastudent.html',
                     'teach': 'notateacher.html',
                     'manage': 'notanadmin.html',
                     'onsite': 'notonsite.html'
                     }
        errorpage = 'errors/program/' + error_map[tl]

        if not_logged_in(request):
            return _login_redirect(request)

        if request.user.isAdmin(moduleObj.program) or \
           (tl == 'learn' and request.user.isStudent()) or \
           (tl == 'teach' and request.user.isTeacher()) or \
           (tl == 'onsite' and request.user.isOnsite()):
            return method(moduleObj, request, tl, *args, **kwargs)
        else:
            return render_to_response(errorpage, request, {})

    _checkUser.method = method
    _checkUser.has_auth_check = True
    return _checkUser

def no_auth(method):
    method.has_auth_check = True
    return method

def render_deadline_for_tl(tl, request, context):
    errorpage = 'errors/program/deadline-%s.html' % tl
    return render_to_response(errorpage, request, context)

def user_passes_test(test_func, error_message=None, error_template=None,
                     error_context_var='extension', extra_context_func=None,
                     require_login=True, call_tl=None):
    """A method decorator for ProgramModuleObj view methods.

    Requests pass through only if test_func(moduleObj, request) returns True.
    On failure, an error page is rendered.

    This is the primary building block for access-control decorators in this
    module. Simple decorators such as needs_teacher, needs_student, and
    meets_cap are implemented using this function.

    Parameters
    ----------
    test_func : callable(moduleObj, request) -> bool
        Determines whether the request should pass through.
    error_message : str, optional
        Value of the ``error_context_var`` template variable on failure.
        When using the default render_deadline_for_tl() fallback, format
        this similarly to the output of list_extensions().
    error_template : str, optional
        Path to a specific template to render on failure. If None, falls
        back to render_deadline_for_tl(), which renders the per-tl deadline
        error template (errors/program/deadline-<tl>.html).
    error_context_var : str
        Template variable name for error_message. Defaults to 'extension'.
    extra_context_func : callable(moduleObj, request) -> dict, optional
        Called on failure to supply additional variables to the error template.
    require_login : bool
        If True (default), redirect unauthenticated users to the login page.
        Set to False when a surrounding decorator already handles login.
    call_tl : str, optional
        If provided, the wrapper function will have this as its call_tl
        attribute (e.g., 'learn', 'teach', 'manage', 'onsite').
    """
    def decorator(view_method):
        @wraps(view_method)
        def _check(moduleObj, request, tl, *args, **kwargs):
            if require_login and not_logged_in(request):
                return _login_redirect(request)
            if test_func(moduleObj, request):
                return view_method(moduleObj, request, tl, *args, **kwargs)
            context = {'moduleObj': moduleObj}
            if error_message is not None:
                context[error_context_var] = error_message
            if extra_context_func is not None:
                context.update(extra_context_func(moduleObj, request))
            if error_template is not None:
                return render_to_response(error_template, request, context)
            return render_deadline_for_tl(tl, request, context)
        _check.has_auth_check = True
        _check.method = view_method
        if call_tl is not None:
            _check.call_tl = call_tl
        return _check
    return decorator


def _meets_grade_test(moduleObj, request):
    """Return True if the user meets the program's grade range requirement."""
    if Permission.user_has_perm(request.user, 'GradeOverride', moduleObj.program):
        return True
    cur_grade = request.user.getGrade(moduleObj.program)
    return not (cur_grade != 0 and (
        cur_grade < moduleObj.program.grade_min or
        cur_grade > moduleObj.program.grade_max
    ))


def _meets_grade_extra_context(moduleObj, request):
    """Extra template context for the wronggrade error page."""
    return {
        'program': moduleObj.program,
        'yog': request.user.getYOG(moduleObj.program),
    }


meets_grade = user_passes_test(
    _meets_grade_test,
    error_template='errors/program/wronggrade.html',
    extra_context_func=_meets_grade_extra_context,
    require_login=False,
)

needs_student = user_passes_test(
    lambda moduleObj, request: (
        request.user.isStudent() or request.user.isAdmin(moduleObj.program)
    ),
    error_template='errors/program/notastudent.html',
    call_tl='learn',
)

def _onsite_staff_for(program, user_id):
    """Whether the user with id user_id, the staff member behind an onsite morph, is onsite staff or an
    administrator for program."""
    staff = ESPUser.objects.filter(id=user_id).first()
    return bool(staff and (staff.isOnsite(program) or staff.isAdmin(program)))


def selected_in_student_lottery(method):
    """Send students whom the student lottery hasn't selected from the pages after it to the registration
    main page, which holds them at the lottery (see ProgramModuleObj.student_lottery_ahead). Onsite staff
    of this program registering a student (an onsite morph) pass."""
    from esp.program.modules.checklist import MAINPAGE_VIEWS

    @wraps(method)
    def _check(moduleObj, request, tl, *args, **kwargs):
        # The session flag ESPUser.updateOnsite() reads; calling that would mark the user as onsite staff.
        # It doesn't say which program's staff started the morph, so check that they're staff for this one.
        morph = request.session.get('user_morph') or {}
        onsite = morph.get('onsite') is True and _onsite_staff_for(moduleObj.program, morph.get('olduser_id'))
        if not onsite and moduleObj.student_lottery_ahead(request.user) is not None:
            return HttpResponseRedirect(f'/learn/{moduleObj.program.getUrlBase()}/{MAINPAGE_VIEWS["learn"]}')
        return method(moduleObj, request, tl, *args, **kwargs)
    return _check


def needs_student_in_grade(method):
    """Require that the user is a logged-in student within the program grade range, whom the program's
    student lottery has selected if registration comes after one.

    Combines needs_student (login + student/admin check) with meets_grade
    (grade range check) so that each failure renders the appropriate error
    page (notastudent.html or wronggrade.html respectively), then
    selected_in_student_lottery.
    """
    decorated = needs_student(meets_grade(selected_in_student_lottery(method)))
    # Override .method to point to the original unwrapped function.
    # Without this, .method would point to the meets_grade wrapper (which is
    # the "view_method" from needs_student's perspective).  Other code (e.g.
    # testViewsHaveAuths, findModule) expects .method to be the real view.
    decorated.method = method
    return decorated

needs_teacher = user_passes_test(
    lambda moduleObj, request: (
        request.user.isTeacher() or request.user.isAdmin(moduleObj.program)
    ),
    error_template='errors/program/notateacher.html',
    call_tl='teach',
)

def needs_admin(method):
    def _checkAdmin(moduleObj, request, *args, **kwargs):
        if 'user_morph' in request.session:
            morpheduser=ESPUser.objects.get(id=request.session['user_morph']['olduser_id'])
        else:
            morpheduser=None

        if not_logged_in(request):
            return _login_redirect(request)

        if not (request.user.isAdmin(moduleObj.program) or (morpheduser and morpheduser.isAdmin(moduleObj.program))):
            if not ( hasattr(request.user, 'other_user') and request.user.other_user and request.user.other_user.isAdmin(moduleObj.program) ):
                return render_to_response('errors/program/notanadmin.html', request, {})
        return method(moduleObj, request, *args, **kwargs)
    _checkAdmin.call_tl = 'manage'
    _checkAdmin.method = method
    _checkAdmin.has_auth_check = True
    return _checkAdmin

def morphed_from_onsite_or_admin(moduleObj, request):
    """True if the user has morphed from an onsite user or admin of the program."""
    user = request.user
    user.updateOnsite(request)
    ouser = user.get_old(request)
    return bool(user.other_user and (ouser.isOnsite(moduleObj.program) or ouser.isAdmin(moduleObj.program)))

def is_onsite_or_admin(moduleObj, request):
    """True if the user is an onsite user or admin of the program, either
    directly or as the original user behind a morph."""
    user = request.user
    return (user.isOnsite(moduleObj.program) or user.isAdmin(moduleObj.program)
            or morphed_from_onsite_or_admin(moduleObj, request))

def needs_onsite(method):
    def _checkAdmin(moduleObj, request, *args, **kwargs):
        if not_logged_in(request):
            return _login_redirect(request)

        if not request.user.isOnsite(moduleObj.program) and not request.user.isAdmin(moduleObj.program):
            if not morphed_from_onsite_or_admin(moduleObj, request):
                return render_to_response('errors/program/notonsite.html', request, {})
            request.user.switch_back(request)
        return method(moduleObj, request, *args, **kwargs)
    _checkAdmin.call_tl = 'onsite'
    _checkAdmin.method = method
    _checkAdmin.has_auth_check = True
    return _checkAdmin

def needs_onsite_no_switchback(method):
    def _checkAdmin(moduleObj, request, *args, **kwargs):
        if not_logged_in(request):
            return _login_redirect(request)

        if not is_onsite_or_admin(moduleObj, request):
            return render_to_response('errors/program/notonsite.html', request, {})
        return method(moduleObj, request, *args, **kwargs)
    _checkAdmin.call_tl = 'onsite'
    _checkAdmin.method = method
    _checkAdmin.has_auth_check = True
    return _checkAdmin

needs_account = user_passes_test(
    lambda moduleObj, request: True,
    require_login=True,
)

def _deadline_open(user, perm_name, program, when=None):
    """Whether the deadline perm_name is open for the user, now or at the time 'when'."""
    if Permission.user_has_perm(user, perm_name, program=program, when=when):
        return True
    #   For now, allow an exception if the user is of the wrong type
    #   This is because we are used to UserBits having a null user affecting everyone, regardless of user type.
    #   Only user-type roles count, so a deadline for another group (such as lottery winners) or a user filter stays theirs.
    return Permission.valid_objects(when).filter(
        Q(role__isnull=True) | Q(role__name__in=ESPUser.getTypes()),
        permission_type=perm_name, program=program, user__isnull=True,
        user_filter__isnull=True).exists()

def _checkDeadline_helper(method, extension, moduleObj, request, tl, *args, **kwargs):
    """
    Decide if a user can view a requested page; if not, offer a redirect.

    Given information about a request, return a pair of type (bool, None |
    response), which indicates whether the user can view the requested page,
    and an optional redirect if not.

    If the user is an administrator, annotate the request with information
    about what roles have permission to view the requested page.
    """
    if tl != 'learn' and tl != 'teach' and tl != 'volunteer':
        return (True, None)
    perm_name = {'learn':'Student','teach':'Teacher','volunteer':'Volunteer'}[tl]+extension
    if not_logged_in(request):
        if not moduleObj.require_auth() and Permission.null_user_has_perm(permission_type=perm_name, program=request.program):
            return (True, None)
        else:
            return (False, _login_redirect(request))
    else:
        user = request.user
        program = request.program
        canView = user.updateOnsite(request)
        request.mod_required = moduleObj.isRequired() and moduleObj.gate_status(user) == 'todo'
        request.tl = tl
        if not canView:
            canView = _deadline_open(user, perm_name, program)

            #   Give administrators additional information
            if user.isAdministrator(program=program):
                request.show_perm_info = True
                request.one = program.program_type
                request.two = program.program_instance
                if getattr(request, 'perm_names', None) is not None:
                    request.perm_names.append(perm_name)
                else:
                    request.perm_names = [perm_name]

                roles_with_perm = Permission.list_roles_with_perm(perm_name, program)
                if getattr(request, 'roles_with_perm', None) is not None:
                    request.roles_with_perm += roles_with_perm
                else:
                    request.roles_with_perm = roles_with_perm

        return (canView, None)

def list_extensions(tl, extensions, andor=''):
    nicetl={'teach':'Teacher','learn':'Student','volunteer':'Volunteer'}[tl]
    if len(extensions)==0:
        return 'no deadlines were'
    elif len(extensions)==1:
        return 'the deadline '+nicetl+extensions[0]+' was'
    elif len(extensions)==2:
        return 'the deadlines '+nicetl+extensions[0]+' '+andor+' '+nicetl+extensions[1]+' were'
    else:
        return 'the deadlines '+', '.join([nicetl+e for e in extensions[:-1]])+', '+andor+' '+nicetl+extensions[-1]+' were'

def meets_deadline(extension=''):
    """
    Decorate a function to check if a deadline is met.

    Return a decorator that returns a function calling the decorated function if
    the deadline is met, or a function that generates an error page if the
    deadline is not met.
    """
    return meets_any_deadline([extension])

def meets_any_deadline(extensions=None):
    """
    Decorate a function to check if at least one deadline is met.

    Return a decorator that returns a function calling the decorated function
    if at least one of the deadlines is met, or a function that generates an
    error page if none of the deadlines are met.
    """
    if extensions is None:
        extensions = []

    _tl_prefixes = ('Student', 'Teacher', 'Volunteer')
    valid_perms = Permission.deadline_types
    invalid_exts = []

    for ext in extensions:
        if not any((prefix + ext) in valid_perms for prefix in _tl_prefixes):
            invalid_exts.append(ext)

    if invalid_exts:
        raise ImproperlyConfigured(
            "@meets_deadline(...) / @meets_any_deadline(...) use an invalid permission extension. "
            "Invalid permission extensions: {invalid}. "
            "Valid deadline choices are: {valid}.".format(
                invalid=", ".join(invalid_exts),
                valid=", ".join(sorted(p for p in valid_perms
                                       if p.startswith(_tl_prefixes))),
            )
        )

    def meets_deadline(method):
        def _checkDeadline(moduleObj, request, tl, *args, **kwargs):
            for ext in extensions:
                (canView, response) = _checkDeadline_helper(method, ext, moduleObj, request, tl, *args, **kwargs)
                if canView:
                    return method(moduleObj, request, tl, *args, **kwargs)
            if response:
                return response
            else:
                return render_deadline_for_tl(tl, request,
                        {'extension': list_extensions(tl, extensions, 'and') , 'moduleObj': moduleObj})
        _checkDeadline.deadline_extensions = tuple(extensions)
        return _checkDeadline
    return meets_deadline

def _meets_cap_extra_context(moduleObj, request):
    """Extra template context for the program_full error page."""
    prog = moduleObj.program
    return {'on_waitlist': prog.program_allow_waitlist and Record.user_completed(request.user, 'waitlist', prog)}


meets_cap = user_passes_test(
    lambda moduleObj, request: moduleObj.program.user_can_join(request.user),
    error_template='errors/program/program_full.html',
    extra_context_func=_meets_cap_extra_context,
    require_login=False,
)


def main_call(func):
    """
    Tag decorator that flags 'func' as a 'Main Call' function for
    a ProgramModuleObj.
    Note that there must be no more than 1 Main Call per ProgramModuleObj.
    """
    func.call_tag = "Main Call"
    return func

def aux_call(func):
    """
    Tag decorator that flags 'func' as an 'Aux Call' function for
    a ProgramModuleObj.
    """
    func.call_tag = "Aux Call"
    return func
