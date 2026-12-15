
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

from django import forms

from esp.program.modules.base import ProgramModuleObj, needs_admin, main_call
from esp.program.modules.admin_search import AdminSearchEntry, SEARCH_CATEGORY_FINANCIAL
from esp.utils.web import render_to_response
from esp.program.models import FinancialAidRequest
from esp.accounting.models import FinancialAidGrant


class FinAidApproveForm(forms.Form):
    """The grant terms applied to every selected request."""
    amount_max_dec = FinancialAidGrant._meta.get_field('amount_max_dec').formfield(label='Dollar amount', min_value=0)
    percent = FinancialAidGrant._meta.get_field('percent').formfield(label='Percent discount', max_value=100)

    def clean(self):
        cleaned_data = super().clean()
        # Mirrors the check in FinancialAidRequest.approve(), which raises an ESPError otherwise
        if not self.errors and not any([cleaned_data.get('amount_max_dec'), cleaned_data.get('percent')]):
            raise forms.ValidationError('Enter a nonzero dollar amount or percent discount.')
        return cleaned_data

    def error_message(self):
        messages = []
        for name, errors in self.errors.items():
            prefix = '%s: ' % self.fields[name].label if name in self.fields else ''
            messages.extend(prefix + error for error in errors)
        return 'No requests were approved. ' + ' '.join(messages)


class FinAidApproveModule(ProgramModuleObj):
    doc = """View and approve student financial aid applications."""

    @classmethod
    def module_properties(cls):
        return {
            "admin_title": "Easily Approve Financial Aid Requests",
            "link_title": "Approve Financial Aid Requests",
            "module_type": "manage",
            "seq": 26,
            "choosable": 0,
            }

    @classmethod
    def get_admin_search_entry(cls, program, tl, view_name, pmo):
        if view_name != "finaidapprove":
            return None
        base = program.getUrlBase()
        return AdminSearchEntry(
            id="manage_finaidapprove",
            url="/manage/%s/finaidapprove" % base,
            title="Financial Aid Requests",
            category=SEARCH_CATEGORY_FINANCIAL,
            keywords=["financial aid", "finaid", "requests", "approve", "scholarship"],
        )

    def isStep(self):
        return False

    class Meta:
        proxy = True
        app_label = 'modules'

    @main_call
    @needs_admin
    def finaidapprove(self, request, tl, one, two, module, extra, prog):
        context = {}
        users_approved = []
        users_error = []
        context['amount_max_dec_help_text'] = FinancialAidGrant._meta.get_field('amount_max_dec').help_text
        context['percent_help_text'] = FinancialAidGrant._meta.get_field('percent').help_text

        # The following code was copied and modified from finaid_approve.py in useful_scripts

        reqs = FinancialAidRequest.objects.filter(program=prog).order_by("-id")


        # computing len will use the same query we're probably going to use later and
        # populate the query set cache (whereas if we used .exists() or .count(), they
        # wouldn't, and the later iteration would hit the database again)
        if len(reqs) == 0:
            context["error"] = "No requests found."
            return render_to_response(self.baseDir()+'finaid.html', request, context)

        if request.method == 'POST':
            context['POST'] = True
            # Validate the grant terms once, before approving anything, since requests aren't atomic
            form = FinAidApproveForm(request.POST)
            if not form.is_valid():
                context["error"] = form.error_message()
            else:
                # ITERATE & APPROVE REQUESTS
                userchecklist = request.POST.getlist("user")
                approve_blanks = request.POST.get('approve_blanks', False)
                amount_max_dec = form.cleaned_data['amount_max_dec']
                percent = form.cleaned_data['percent']

                def is_blank(x):
                    return x is None or x == ""

                for req in reqs:
                    if str(req.user.id) not in userchecklist:
                        continue

                    if not approve_blanks:
                        if is_blank(req.household_income) or is_blank(req.extra_explaination):
                            continue

                    if req.approved:
                        continue

                    try:
                        req.approve(dollar_amount = amount_max_dec, discount_percent = percent)
                        users_approved.append(req.user.name())
                    except (ValueError, TypeError):
                        users_error.append(req.user.name())

        context["requests"] = reqs
        context["users_approved"] = users_approved
        context["users_error"] = users_error
        return render_to_response(self.baseDir()+'finaid.html', request, context)
