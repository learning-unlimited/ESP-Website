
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
from esp.users.models import ESPUser, Permission
from esp.accounting.controllers import ProgramAccountingController
from esp.middleware import ESPError
from django.contrib.auth.models import Group

# The stages of student registration when there are lotteries: the deadline and
# the names of the new program form's fields for when it opens and closes
LOTTERY_STAGES = (
    ('Student/PhaseZero', 'student_lottery_start', 'student_lottery_end'),
    ('Student/Classes/Lottery', 'class_lottery_start', 'class_lottery_end'),
    ('Student/Classes', 'class_reg_start', 'student_reg_end'),
)

# The other student deadlines to open for all of registration when there are lotteries.
# Not Student/Catalog (which would close the catalog afterwards), or Student/Removal
# and Student/Webapp (which are for after registration and during the program).
UNSTAGED_STUDENT_PERMS = (
    'Student/MainPage', 'Student/Acknowledgement', 'Student/FormstackMedliab', 'Student/Applications',
    'Student/Classes/Lunch', 'Student/Confirm', 'Student/Cancel', 'Student/Finaid', 'Student/ExtraCosts',
    'Student/Payment',
)

#   Changed this function to accept a dictionary so that it can be called directly
#   from code in addition to being used in the program creation form.  -Michael P 8/18/2009
def prepare_program(program, data):
    """ This function adds custom stuff to save_instance to facilitate making programs happen.
    """

    #   Permissions format:
    perms = []
    modules = []

    if data.get('class_reg_start'):
        # Student/All would open every stage of registration at once (it is recursive), so with
        # lottery dates each stage gets its own dates and each other step gets the whole period
        perms += [(perm_type, None, data.get(start), data.get(end)) for perm_type, start, end in LOTTERY_STAGES if data.get(start)]
        perms += [(perm_type, None, data.get('student_reg_start'), data.get('student_reg_end')) for perm_type in UNSTAGED_STUDENT_PERMS]
    else:
        perms += [('Student/All', None, data.get('student_reg_start'), data.get('student_reg_end'))] #it is recursive
        # Keeps the main page open if Student/All is closed early
        perms += [('Student/MainPage', None, data.get('student_reg_start'), data.get('student_reg_end'))]
    perms += [('Student/Profile', None, data.get('student_reg_start'), None)]
    perms += [('Teacher/All', None, data.get('teacher_reg_start'), data.get('teacher_reg_end'))]
    perms += [('Teacher/Classes/View', None, data.get('teacher_reg_start'), None)]
    perms += [('Teacher/Classes/Schedule', None, data.get('teacher_reg_start'), None)]
    perms += [('Teacher/MainPage', None, data.get('teacher_reg_start'), None)]
    perms += [('Teacher/Profile', None, data.get('teacher_reg_start'), None)]

    existing_perm_types = {p[0] for p in perms}

    for pm in data.get('program_modules', []):
        try:
            handler_cls = pm.getPythonClass()
        except Exception:
            handler_cls = None

        if handler_cls:
            perm_types = ()
            if hasattr(handler_cls, 'get_permission_types'):
                try:
                    perm_types = handler_cls.get_permission_types(handler_cls)
                except Exception:
                    perm_types = getattr(handler_cls, 'permission_types', ())
            else:
                perm_types = getattr(handler_cls, 'permission_types', ())

            for perm_type in perm_types:
                if perm_type in existing_perm_types:
                    continue

                if perm_type.startswith('Student') or getattr(pm, 'module_type', '') == 'learn':
                    start_date = data.get('student_reg_start')
                    end_date = data.get('student_reg_end')
                elif perm_type.startswith('Teacher') or getattr(pm, 'module_type', '') == 'teach':
                    start_date = data.get('teacher_reg_start')
                    end_date = data.get('teacher_reg_end')
                elif perm_type.startswith('Volunteer') or getattr(pm, 'module_type', '') == 'volunteer':
                    start_date = data.get('teacher_reg_start') or data.get('student_reg_start')
                    end_date = data.get('teacher_reg_end') or data.get('student_reg_end')
                else:
                    start_date = data.get('student_reg_start')
                    end_date = data.get('student_reg_end')

                perms.append((perm_type, None, start_date, end_date))
                existing_perm_types.add(perm_type)

    modules += [(i.admin_title, i.id) for i in data.get('program_modules', [])]

    return perms, modules

def create_deadlines(prog, perms):
    """Save the (type, user, start, end) permissions that prepare_program returns."""

    def gen_perm(tup):
        new_perm=Permission(permission_type=tup[0], program=prog)

        if tup[2]:
            new_perm.start_date = tup[2]
        if tup[3]:
            new_perm.end_date = tup[3]

        if tup[1] is not None:
            new_perm.user=tup[1]
        elif tup[1] is None and tup[0].startswith("Student"):
            new_perm.role=Group.objects.get(name="Student")
        elif tup[1] is None and tup[0].startswith("Teacher"):
            new_perm.role=Group.objects.get(name="Teacher")
        elif tup[1] is None and tup[0].startswith("Volunteer"):
            group, _ = Group.objects.get_or_create(name="Volunteer")
            new_perm.role = group
        else:
            raise ESPError('Invalid permission/deadline: `{}`'.format(tup[1]))
        new_perm.save()
        return

    for perm_tup in perms:
        gen_perm(perm_tup)

def commit_program(prog, perms, cost=0, sibling_discount=None):
    #   This function implements the changes suggested by prepare_program.

    create_deadlines(prog, perms)

    # Grant onsite permission (for all times) if an onsite user is available
    if ESPUser.onsite_user():
        Permission(permission_type='Onsite', user=ESPUser.onsite_user(), start_date=None, end_date=None, program=prog).save()

    pac = ProgramAccountingController(prog)
    pac.setup_accounts()
    pac.setup_lineitemtypes(cost)
    prog.sibling_discount = sibling_discount # property saves Tag and LineItemType, no explicit save needed

    return prog
