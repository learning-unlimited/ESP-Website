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

from django.db import models

from esp.db.fields import AjaxForeignKey
from esp.middleware.threadlocalrequest import get_current_request
from argcache import cache_function

from esp.users.models import ESPUser
class ClassFlagType(models.Model):
    name = models.CharField(max_length=255, unique=True, help_text='The name of the flag type')
    show_in_scheduler = models.BooleanField(default=False, help_text='Should this flag type be shown in the scheduler?')
    show_in_dashboard = models.BooleanField(default=False, help_text='Should this flag type be shown in the dashboard?')
    show_to_teacher = models.BooleanField(default=False, help_text='Should this flag type be visible to teachers of the flagged class?')
    notify_teacher_by_email = models.BooleanField(default=False, help_text='Should teachers be emailed when a flag of this type is added to their class?')
    allow_comments = models.BooleanField(default=True, help_text='Should comments be allowed on flags of this type?')
    seq = models.SmallIntegerField(default=0, help_text='Flag types will be ordered by this.  Smaller is earlier; the default is 0.')
    color = models.CharField(blank=True, max_length=20, help_text='A color for displaying this flag type.  Should be a valid CSS color, for example "red", "#ff0000", or "rgb(255, 0, 0)".  If blank, an arbitrary one will be chosen.')

    class Meta:
        app_label='program'
        ordering=['seq']

    def __str__(self):
        return self.name

    def getColor(self):
        '''Get the display color for the flag type.'''
        if self.color:
            return self.color
        else:
            h = hash(self.name)
            r = 128 + h % 128
            g = 128 + (h // 128) % 16384
            b = 128 + (h // 16384) % 2097152
            # Choose a random one from the hash.
            return "#"+hex(r)[-2:]+hex(g)[-2:]+hex(b)[-2:]

    @cache_function
    def get_flag_types(cls, program=None, scheduler=False, dashboard=False, teacher=False):
        '''Gets all flag types associated with a given program, in a cached fashion.  If program is None, gets all flag types.  scheduler=True, dashboard=True, and teacher=True return only flag types that should be shown in those interfaces.'''
        if program is None:
            base = cls.objects.all()
        else:
            base = program.flag_types.all()
        if scheduler:
            base = base.filter(show_in_scheduler=True)
        if dashboard:
            base = base.filter(show_in_dashboard=True)
        if teacher:
            base = base.filter(show_to_teacher=True)
        return base
    get_flag_types.get_or_create_token(('program',))
    get_flag_types.depend_on_model('program.ClassFlagType')
    get_flag_types.depend_on_m2m('program.Program', 'flag_types', lambda prog, flag_type: {'program': prog})
    get_flag_types = classmethod(get_flag_types)

    def used_by_flags(self):
        return ClassFlag.objects.filter(flag_type=self).exists()

class ClassFlag(models.Model):
    subject = AjaxForeignKey('ClassSubject', related_name='flags', on_delete=models.CASCADE)
    flag_type = models.ForeignKey(ClassFlagType, on_delete=models.CASCADE)
    comment = models.TextField(blank=True)

    resolved = models.BooleanField(default=False)
    resolved_by = AjaxForeignKey(ESPUser, blank=True, null=True,
        related_name='classflags_resolved', on_delete=models.SET_NULL)
    resolved_time = models.DateTimeField(blank=True, null=True)

    #The following will normally be set automagically, but if you create a Flag via the shell or a script, you will need to set them manually.
    modified_by = AjaxForeignKey(ESPUser, blank=True, null=True,
        related_name='classflags_modified', on_delete=models.SET_NULL)
    modified_time = models.DateTimeField(auto_now=True)
    created_by = AjaxForeignKey(ESPUser, blank=True, null=True,
        related_name='classflags_created', on_delete=models.SET_NULL)
    created_time = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label='program'
        ordering=['flag_type']


    def __str__(self):
        return f"{self.flag_type} flag on {self.subject.emailcode()}: {self.subject.title}"

    def save(self, *args, **kwargs):
        # Overridden to populate created_by and modified_by.  I'm not crazy about this method as it mixes models and requests, but I think it's worth it to save having to pass it around manually everywhere the thing gets touched.  Note that the creation and modification times already get autocreated by django.  If you're saving ClassFlags outside of a request somehow, make sure you manually populate this stuff.
        request = get_current_request()
        if request is not None:
            self.modified_by = request.user
            if self.id is None:
                #We are creating, rather than modifying, so we don't yet have an id.
                self.created_by = request.user
        # Ensure audit fields are always persisted when update_fields is used
        if 'update_fields' in kwargs and kwargs['update_fields'] is not None:
            kwargs['update_fields'] = list(
                set(kwargs['update_fields']) | {'modified_by', 'modified_time'})
        super().save(*args, **kwargs)

    def send_teacher_notification(self):
        """Email all teachers of the flagged class about this flag."""
        import logging
        from esp.dbmail.models import send_mail
        from django.template.loader import render_to_string
        from django.conf import settings

        logger = logging.getLogger(__name__)
        cls = self.subject
        program = cls.parent_program
        teachers = cls.get_teachers()

        from_email = ESPUser.email_sendto_address(
            program.director_email,
            '%s at %s' % (program.program_type, settings.INSTITUTION_NAME)
        )
        failures = []
        for teacher in teachers:
            try:
                context = {
                    'flag': self,
                    'cls': cls,
                    'program': program,
                    'teacher': teacher,
                }
                email_content = render_to_string('email/class_flag_teacher.txt', context)
                to_email = [teacher.get_email_sendto_address()]
                send_mail(
                    'Class Flag Added - %s: %s' % (cls.emailcode(), cls.title),
                    email_content, from_email, to_email
                )
            except Exception:
                logger.error("Failed to email teacher %s for flag %s on class %s",
                             teacher.username, self.id, cls.id, exc_info=True)
                failures.append(teacher.username)
        if failures:
            raise RuntimeError("Failed to email %d teacher(s): %s" % (len(failures), ', '.join(failures)))

    @classmethod
    def flag_class(cls, subject, flag_type, comment='', user=None, notification_failures=None):
        """Add a flag of type ``flag_type`` to ``subject``, if not already flagged.

        If ``user`` is None, falls back to the current request user (via
        ClassFlag.save), or the first superuser/staff for background tasks.
        Emails the teachers if the flag type says to; if that fails and
        ``notification_failures`` is a list, ``subject`` is appended to it.
        Returns a
        (flag, created) tuple, where flag is an existing flag of this type if
        there is one, or None if no user could be determined.
        """
        import logging
        logger = logging.getLogger(__name__)

        if not flag_type.allow_comments:
            comment = ''

        defaults = {
            "comment": comment,
        }

        if user is not None:
            defaults["created_by"] = user
            defaults["modified_by"] = user
        else:
            # Fallback for background tasks where there is no request user
            request = get_current_request()
            if request is None:
                system_user = (
                    ESPUser.objects.filter(is_superuser=True).first()
                    or ESPUser.objects.filter(is_staff=True).first()
                )
                if system_user:
                    defaults["created_by"] = system_user
                    defaults["modified_by"] = system_user
                else:
                    logger.warning(
                        "ClassFlag: Could not find a system user to "
                        "attribute flag creation for class %s", subject.id
                    )
                    return None

        # Not get_or_create: a class can already have several flags of a type.
        flag = cls.objects.filter(subject=subject, flag_type=flag_type).first()
        created = flag is None
        if created:
            flag = cls.objects.create(subject=subject, flag_type=flag_type, **defaults)

        if created and flag_type.notify_teacher_by_email:
            try:
                flag.send_teacher_notification()
            except Exception as e:
                logger.error(
                    "ClassFlag: Failed to send teacher notification "
                    "for flag %s on class %s: %s",
                    flag.id, subject.id, e
                )
                if notification_failures is not None:
                    notification_failures.append(subject)

        return flag, created

    @classmethod
    def flag_classes(cls, subjects, flag_type, comment='', user=None, notification_failures=None):
        """Call ``flag_class`` for each class in ``subjects``.

        Returns the number of newly created flags.
        """
        created_count = 0
        for subject in subjects:
            result = cls.flag_class(subject, flag_type, comment=comment, user=user,
                                    notification_failures=notification_failures)
            if result is not None:
                _, created = result
                if created:
                    created_count += 1
        return created_count


class AutoClassFlagRule(models.Model):
    program = models.ForeignKey('Program', on_delete=models.CASCADE, related_name='autoflag_rules')
    flag_type = models.ForeignKey(ClassFlagType, on_delete=models.CASCADE)
    rule_data = models.TextField(help_text='JSON representation of the QueryBuilder rule')
    comment = models.TextField(blank=True, help_text='Annotation/comment to add to the flag')

    class Meta:
        app_label = 'program'

    def __str__(self):
        return "Auto-flag rule for %s in %s" % (self.flag_type, self.program)

    def get_comment(self):
        """The comment to put on flags added by this rule."""
        if not self.flag_type.allow_comments:
            return ''
        return self.comment or "Automatically added by rule."

    def apply_to_class(self, cls, user=None):
        """Apply this auto-flag rule to a single class, if not already flagged.

        See ClassFlag.flag_class for details.
        """
        return ClassFlag.flag_class(cls, self.flag_type,
                                    comment=self.get_comment(), user=user)

    def apply_to_queryset(self, queryset, user=None, notification_failures=None):
        """Apply this auto-flag rule to all classes in ``queryset``.

        See ClassFlag.flag_classes for details.
        """
        return ClassFlag.flag_classes(queryset, self.flag_type,
                                      comment=self.get_comment(), user=user,
                                      notification_failures=notification_failures)
