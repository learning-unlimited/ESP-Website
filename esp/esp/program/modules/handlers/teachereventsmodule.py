
__author__    = "Individual contributors (see AUTHORS file)"
__date__      = "$DATE$"
__rev__       = "$REV$"
__license__   = "AGPL v.3"
__copyright__ = """
This file is part of the ESP Web Site
Copyright (c) 2009 by the individual contributors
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
from esp.program.modules.base import ProgramModuleObj, needs_teacher, meets_deadline, main_call, aux_call, no_auth
from esp.program.modules.forms.teacherreg import TeacherEventSignupForm
from esp.utils.web import render_to_response
from django.db.models.query import Q
from esp.dbmail.models import send_mail
from esp.cal.models import Event, EventType
from esp.users.models import ESPUser, UserAvailability
from esp.middleware.threadlocalrequest import get_current_request
from django.contrib.auth.models import Group
from django.db import transaction
from django.conf import settings
from django.contrib import messages
from django.template.loader import render_to_string
from django.utils import timezone

def one_line(text):
    """ Join possibly multi-line text into one line, since an email subject can't contain line breaks. """
    return ' '.join(text.split())


class TeacherEventsModule(ProgramModuleObj):
    doc = """Allows teachers to sign up for one or more teacher events (e.g. interviews, training)."""
    permission_types = ('Teacher/Events',)

    # Initialization
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

    @aux_call
    @no_auth
    def calendar_data(self, request, tl, one, two, module, extra, prog):
        """ Provide AJAX-compatible JSON for the calendar view. """
        from django.http import JsonResponse

        user = request.user

        # Explicit auth check: return JSON errors instead of HTML redirects
        if not user.is_authenticated:
            return JsonResponse({'error': 'Authentication required'}, status=401)
        if not user.isTeacher() and not user.isAdmin(prog):
            return JsonResponse({'error': 'Teacher access required'}, status=403)

        data = []

        # Collect events of every teacher event type for this program (including past events)
        all_events = Event.objects.filter(
            program=prog,
            event_type__is_teacher_type=True,
        ).select_related('event_type').order_by('start')

        now = timezone.now()
        for event in all_events:
            entries = UserAvailability.entriesBySlot(event)
            is_mine = entries.filter(user=user).exists()

            if event.event_type.is_interview():
                category = 'interview'
                # Interview slots are single-occupancy
                other_entries = entries.exclude(user=user)
                is_full = other_entries.exists()
            else:
                category = 'training'
                # Training and other teacher event slots allow multiple signups
                is_full = False
            is_past = event.start < now

            if is_mine:
                status = 'mine'
                color = '#28a745'  # Green
            elif is_full:
                status = 'full'
                color = '#dc3545'  # Red
            elif is_past:
                status = 'past'
                color = '#6c757d'  # Gray
            else:
                status = 'available'
                color = '#3788d8'  # Blue

            detail = (event.description or event.name or '').strip()
            type_name = event.event_type.description
            title = ('%s: %s' % (type_name, detail)) if detail else type_name
            data.append({
                'id': event.id,
                'title': title,
                'start': event.start.isoformat(),
                'end': event.end.isoformat(),
                'color': color,
                'extendedProps': {
                    'category': category,
                    'status': status,
                    'description': event.description,
                    'event_type_id': event.event_type.id
                }
            })

        return JsonResponse(data, safe=False)

    def availability_role(self):
        return Group.objects.get(name='Teacher')

    # General Info functions
    @classmethod
    def module_properties(cls):
        return {
            "module_type": "teach",
            'required': False,
            'admin_title': 'Teacher Training and Interview Signups',
            'link_title': 'Sign up for Teacher Training and Interviews',
            'seq': 5,
            'choosable': 0,
        }

    def teachers(self, QObject = False):
        """ Returns lists of teachers who've signed up for interviews and for teacher training. """
        q_objs = {
            obj.description: Q(useravailability__event__event_type=obj,
                    useravailability__event__program=self.program)
            for obj in EventType.objects.filter(is_teacher_type=True)
        }
        if QObject:
            return q_objs
        else:
            return {
                name: ESPUser.objects.filter(q_obj).distinct()
                for name, q_obj in q_objs.items()
            }

    def teacherDesc(self):
        return {
            obj.description: "Teachers who have signed up for %s" % obj.description.lower()
            for obj in EventType.objects.filter(is_teacher_type=True)
        }

    # Helper functions
    def getTimes(self, event_type):
        """ Get events of the program's teacher interview/training slots. """
        return Event.objects.filter( program=self.program, event_type=event_type ).order_by('start')

    def entriesByTeacher(self, user):
        return {
            obj.description: UserAvailability.objects.filter(user=user, event__event_type=obj, event__program=self.program)
            for obj in EventType.objects.filter(is_teacher_type=True)
        }

    # Per-user info
    def isCompleted(self, user=None):
        """
        Return true if user has signed up for everything possible.
        If there are teacher training timeslots, requires signing up for them.
        If there are teacher interview timeslots, requires those too.
        """
        user = self._resolve_user(user)
        entries = self.entriesByTeacher(user)
        for obj in EventType.objects.filter(is_teacher_type=True):
            if self.getTimes(obj).exists() and not entries[obj.description].exists():
                return False
        return True

    # Views
    @main_call
    @needs_teacher
    @meets_deadline('/Events')
    def event_signup(self, request, tl, one, two, module, extra, prog):
        if request.method == 'POST':
            form = TeacherEventSignupForm(self, request.POST)
            if form.is_valid():
                data = form.cleaned_data
                event_types = EventType.objects.filter(is_teacher_type=True)
                chosen = {}
                for event_type in event_types:
                    event = data.get(f'event_type_{event_type.id}')
                    if event:
                        chosen[event.id] = (event, event_type)
                with transaction.atomic():
                    # Lock the teacher, then the chosen events and the teacher's current ones, so
                    # overlapping requests can't double-book a slot or duplicate a sign-up, and no
                    # event can be deleted or moved before its sign-up is saved or removed.
                    # Events are locked in one query in ID order, so overlapping saves can't deadlock.
                    ESPUser.objects.select_for_update().get(pk=request.user.pk)
                    existing = UserAvailability.objects.filter(
                        user=request.user,
                        event__event_type__in=event_types,
                        event__program=self.program,
                    )
                    existing_rows = dict(existing.values_list('pk', 'event_id'))
                    existing_ids = set(existing_rows.values())
                    locked = {e.id: e for e in Event.objects.select_for_update().filter(
                        pk__in=existing_ids | chosen.keys()).order_by('pk')}
                    # Check the events as they are now, in case one was edited, moved or deleted while waiting:
                    # map those still among this program's teacher events to their current type
                    current = dict(Event.objects.filter(
                        pk__in=locked.keys(), program=self.program,
                        event_type__is_teacher_type=True).values_list('pk', 'event_type_id'))
                    taken, gone = [], []
                    for event_id in sorted(chosen):
                        event_type = chosen[event_id][1]
                        if current.get(event_id) != event_type.id:
                            gone.append(event_type)
                            continue
                        event = locked[event_id]
                        # A started event was only offered as the teacher's own sign-up, which may since be cancelled
                        if event_id in form.started_ids and event_id not in existing_ids:
                            gone.append(event_type)
                            continue
                        chosen[event_id] = (event, event_type)
                        # Keeping an interview the teacher already holds doesn't claim a new slot
                        if event_type.is_interview() and event_id not in existing_ids and UserAvailability.entriesBySlot(event).exclude(user=request.user).exists():
                            taken.append(event_type)
                    # Read the clock after all the locks, so an event that started while waiting is kept
                    now = timezone.now()
                    if not taken and not gone:
                        # Replace upcoming sign-ups; sign-ups for events that have started are kept.
                        # Sign-ups are keyed by event ID, since events compare equal by start time alone.
                        previous = {event_id: locked[event_id] for event_id in existing_ids if event_id in current}
                        removed = {event_id: event for event_id, event in previous.items() if event.start >= now}
                        UserAvailability.objects.filter(
                            pk__in=[pk for pk, event_id in existing_rows.items() if event_id in removed]).delete()
                        for event, event_type in chosen.values():
                            UserAvailability.objects.get_or_create( user=request.user, event=event, role=self.availability_role())
                for event_type in taken:
                    form.add_error(f'event_type_{event_type.id}', 'That time is taken; please select a different one.')
                for event_type in gone:
                    form.add_error(f'event_type_{event_type.id}', 'That time is no longer offered; please select a different one.')
                if not taken and not gone:
                    for event_id in chosen.keys() - previous.keys():
                        event, event_type = chosen[event_id]
                        if event_type.is_interview():
                            self.notify_directors_of_interview(request.user, event)
                        self.email_teacher(request.user, event, signed_up=True)
                    for event_id in removed.keys() - chosen.keys():
                        self.email_teacher(request.user, removed[event_id], signed_up=False)
                    # Tell the teacher when a sign-up they left blank was kept because it had already started
                    chosen_types = {event_type.id for event, event_type in chosen.values()}
                    for event_id, event in previous.items():
                        if event_id not in removed and current[event_id] not in chosen_types:
                            messages.info(request, f'Your sign-up for {event.event_type.description}: {event.description} had already started, so it was kept.')
                    messages.success(request, 'Your teacher event sign-ups have been saved.')
                    return self.goToCore(tl)
        else:
            data = {}
            entries = self.entriesByTeacher(request.user)
            for event_type in EventType.objects.filter(is_teacher_type=True):
                desc = event_type.description
                if entries[desc].count() > 0:
                    # Prefer the latest sign-up, so an upcoming one shows over an attended one
                    data[f'event_type_{event_type.id}'] = entries[desc].order_by('-event__start')[0].event.id
            form = TeacherEventSignupForm(self, initial=data)
        return render_to_response( self.baseDir()+'event_signup.html', request, {'prog':prog, 'form': form} )

    def notify_directors_of_interview(self, user, event):
        """ Email the program directors about a new interview sign-up. """
        if not self.program.director_email:
            return
        event_name = event.description
        send_mail(one_line('['+self.program.niceName()+'] Teacher Interview for ' + user.first_name + ' ' + user.last_name + ': ' + event_name), \
              f"""Teacher Interview Registration Notification\n--------------------------------- \n\nTeacher: {user.first_name} {user.last_name}\n\nTime: {event_name}\n\n""", \
              f'{self.program.program_type} Registration System <server@{settings.EMAIL_HOST_SENDER}>', \
              [self.program.getDirectorCCEmail()], True, extra_headers = {'Reply-To': user.get_email_sendto_address()})

    def email_teacher(self, user, event, signed_up):
        """ Email the teacher a confirmation of a sign-up or cancellation. """
        type_name = event.event_type.description
        subject = one_line('[%s] %s %s: %s' % (self.program.niceName(), 'Signed up for' if signed_up else 'Cancelled', type_name, event.description))
        body = render_to_string(self.baseDir() + 'signup_email.txt', {
            'user': user, 'event': event, 'signed_up': signed_up,
            'program': self.program, 'DEFAULT_HOST': settings.DEFAULT_HOST,
        })
        extra_headers = {'Reply-To': self.program.director_email} if self.program.director_email else {}
        send_mail(subject, body, f'{self.program.program_type} Registration System <server@{settings.EMAIL_HOST_SENDER}>',
                  [user.get_email_sendto_address()], True, extra_headers=extra_headers)

    @aux_call
    @needs_teacher
    @meets_deadline('/Events')
    def event_action(self, request, tl, one, two, module, extra, prog):
        """ Sign the teacher up for, or cancel their sign-up for, one event (POST: event_id, action). """
        from django.http import JsonResponse

        def reply(message, status=200):
            return JsonResponse({'ok': status == 200, 'message': message}, status=status)

        if request.method != 'POST':
            return reply('Please use the sign-up calendar.', 405)
        try:
            event = Event.objects.select_related('event_type').get(
                id=int(request.POST.get('event_id', '')), program=prog, event_type__is_teacher_type=True)
        except (ValueError, Event.DoesNotExist):
            return reply('That event could not be found.', 404)

        user = request.user
        now = timezone.now()
        type_name = event.event_type.description.lower()
        if event.start < now:
            return reply('That %s has already started, so your sign-up can no longer be changed.' % type_name, 400)

        action = request.POST.get('action')
        if action not in ('signup', 'cancel'):
            return reply('Unknown action.', 400)

        signed_up, cancelled = [], []
        with transaction.atomic():
            # Lock the teacher, then the event (and, when signing up, the events of the teacher's other
            # sign-ups in this program, any of which it may replace once its type is checked under the lock)
            # in ID order, so overlapping requests (a double click, or two teachers taking one interview slot)
            # are handled one at a time and can't deadlock
            ESPUser.objects.select_for_update().get(pk=user.pk)
            others = set()
            if action == 'signup':
                others = set(UserAvailability.objects.filter(
                    user=user, event__program=prog,
                ).exclude(event=event).values_list('event_id', flat=True))
            locked = {e.id: e for e in Event.objects.select_for_update(of=('self',)).select_related('event_type').filter(
                pk__in=others | {event.pk}).order_by('pk')}
            # Use the locked row, in case the event was edited (or has started) while waiting,
            # and check again that it's one of this program's teacher events
            locked_event = locked.get(event.pk)
            if locked_event is None or locked_event.program_id != prog.id or not locked_event.event_type.is_teacher_type:
                return reply('That event could not be found.', 404)
            if locked_event.event_type_id != event.event_type_id:
                return reply('That event was just changed; please reload the page and try again.', 409)
            event = locked_event
            # Check again after waiting for the locks, in case the event has started meanwhile
            now = timezone.now()
            if event.start < now:
                return reply('That %s has already started, so your sign-up can no longer be changed.' % type_name, 400)
            mine = UserAvailability.objects.filter(user=user, event=event)
            if action == 'cancel':
                if not mine.exists():
                    return reply("You weren't signed up for that %s." % type_name, 400)
                mine.delete()
                cancelled.append(event)
            else:
                if mine.exists():
                    return reply('You are already signed up for %s.' % event.description)
                if event.event_type.is_interview() and UserAvailability.entriesBySlot(event).exclude(user=user).exists():
                    return reply('That %s time was just taken; please pick another.' % type_name, 409)
                # One upcoming sign-up per event type: this replaces any other upcoming one of the same type,
                # chosen from the locked events so the deletion and the cancellation emails agree
                replaced = [e for e_id, e in locked.items() if e_id in others and e.program_id == prog.id
                            and e.event_type_id == event.event_type_id and e.start >= now]
                UserAvailability.objects.filter(user=user, event__in=[e.id for e in replaced]).delete()
                cancelled.extend(replaced)
                UserAvailability.objects.create(user=user, event=event, role=self.availability_role())
                signed_up.append(event)

        if signed_up and event.event_type.is_interview():
            self.notify_directors_of_interview(user, event)
        for signed_up_event in signed_up:
            self.email_teacher(user, signed_up_event, signed_up=True)
        for cancelled_event in cancelled:
            self.email_teacher(user, cancelled_event, signed_up=False)
        if action == 'cancel':
            return reply('You are no longer signed up for %s. We have emailed you a confirmation.' % event.description)
        return reply('You are signed up for %s. We have emailed you a confirmation.' % event.description)

    def isStep(self):
        return Event.objects.filter(program=self.program, event_type__is_teacher_type=True).exists()

    class Meta:
        proxy = True
        app_label = 'modules'
