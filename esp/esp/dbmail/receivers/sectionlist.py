from __future__ import absolute_import
import logging
from six.moves import filter
logger = logging.getLogger(__name__)

from esp.users.models import ESPUser
from esp.dbmail.base import BaseHandler
from esp.program.models import ClassSubject
from esp.mailman import create_list, add_list_members, set_list_moderator_password, apply_list_settings
from django.core.mail import send_mail
from django.template.loader import render_to_string
from django.conf import settings
from django.contrib.sites.models import Site
DEBUG=True
DEBUG=False

class SectionList(BaseHandler):

    def process(self, user, class_id, section_num, user_type):
        if settings.USE_MAILMAN:
            self.process_mailman(user, class_id, section_num, user_type)
        else:
            self.process_nomailman(user, class_id, section_num, user_type)

    def process_nomailman(self, user, class_id, section_num, user_type):
        try:
            cls = ClassSubject.objects.get(id=int(class_id))
            section = [s for s in cls.sections.all() if s.index() == int(section_num)][0]
        except:
            return

        self.emailcode = section.emailcode()

        program = cls.parent_program
        self.recipients = [ESPUser.email_sendto_address(program.director_email, '%s Directors' % (program.niceName()))]

        user_type = user_type.strip().lower()

        if user_type in ('teachers', 'class'):
            self.recipients += [user.get_email_sendto_address()
                                for user in section.parent_class.get_teachers()     ]

        if user_type in ('students', 'class'):
            self.recipients += [user.get_email_sendto_address()
                                for user in section.students()     ]

        if len(self.recipients) > 0:
            self.send = True

    def process_mailman(self, user, class_id, section_num, user_type):
        if not (settings.USE_MAILMAN and 'mailman_moderator' in list(settings.DEFAULT_EMAIL_ADDRESSES.keys())):
            return
        try:
            cls = ClassSubject.objects.get(id=int(class_id))
            section = [s for s in cls.sections.all() if s.index() == int(section_num)][0]
        except:
            return

        # Create a section list in Mailman,
        # then bounce this email off to it

        list_name = "%s-%s" % (section.emailcode(), user_type)

        # Without the list, nothing below can work, and the email would go to
        # a list address that doesn't exist: let a failure stop here. The
        # mailgate logs it and bounces the email, and the next email to the
        # list tries the setup again.
        created = create_list(list_name, settings.DEFAULT_EMAIL_ADDRESSES['mailman_moderator'])
        # It can already exist when two first emails to it arrive at once, or
        # after an earlier setup failed partway (that failure was logged).
        # The setup below is then redone, except for a new moderator password
        # and its notice: the password in the first notice must keep working.

        if user_type != "teachers":
            apply_list_settings(list_name, listfile='lists/class_mailman.config', data={
                'moderator': [
                    settings.DEFAULT_EMAIL_ADDRESSES['mailman_moderator'],
                    '%s-teachers@%s' % (cls.emailcode(),
                                        Site.objects.get_current().domain),
                    # In theory this is redundant, but it's included just in
                    # case.
                    cls.parent_program.director_email,
                ],
                'owner': [
                    settings.DEFAULT_EMAIL_ADDRESSES['mailman_moderator'],
                    cls.parent_program.director_email,
                ],
                'subject_prefix': "[%s]" % (cls.parent_program.niceName(),),
            }, errors='log')
            logger.info("Settings applied...")
            if created:
                # Like the Mailman steps, a failure here is logged and the
                # setup goes on: raising would leave the list, which now
                # exists, without its members, and the setup is never retried.
                # The password stays out of this frame's local variables, and
                # the failure is logged without its traceback, whose frames
                # hold the message: Bugsink gets every frame's locals.
                try:
                    send_mail("[ESP] Activated class mailing list: %s@%s" % (list_name, Site.objects.get_current().domain),
                              render_to_string("mailman/new_list_intro_teachers.txt",
                                               { 'classname': str(cls),
                                                 'mod_password': set_list_moderator_password(list_name, errors='log') }),
                              settings.DEFAULT_EMAIL_ADDRESSES['default'], ["%s-teachers@%s" % (cls.emailcode(), Site.objects.get_current().domain), ])
                except Exception as e:
                    logger.error("Could not send the activation notice for %s, so the "
                                 "class's teachers don't have its new moderator password "
                                 "(reset it and send them one): %s: %s",
                                 list_name, type(e).__name__, e)
        else:
            # The list accepts non-member posts, but only from the end of the
            # setup (below): a post it accepts goes out at once to the
            # members it has then, so one arriving before the members are
            # added would go to nobody. Until then a new Mailman list holds
            # non-member posts, e.g. the activation notice and moderation
            # requests from the students list when someone emails both lists
            # at once, and they are released at the end.
            # default_member_moderation applies as members are added, so it
            # must be set before that.
            apply_list_settings(list_name, listfile='lists/class_mailman.config', data={
                'default_member_moderation': False,
                'acceptable_aliases': "%s.*-(students|class)-.*@%s" % (cls.emailcode(), Site.objects.get_current().domain),
                'subject_prefix': "[%s]" % (cls.parent_program.niceName(),),
            }, errors='log')

        logger.info("Settings applied still...")
        # All the members in one add_members run.
        members = [cls.parent_program.director_email] + list(cls.get_teachers())
        if 'archive' in settings.DEFAULT_EMAIL_ADDRESSES:
            members.append(settings.DEFAULT_EMAIL_ADDRESSES['archive'])
        if user_type != "teachers":
            members += list(section.students())
        add_list_members(list_name, members, errors='log')
        logger.info("Members added")

        if user_type == "teachers":
            # Now that every member is in: accept non-member posts, and
            # release those held only for being from a non-member, as if the
            # setting had been there all along. One config_list run, under
            # the list lock, so no post falls between the two.
            apply_list_settings(list_name, {'generic_nonmember_action': 0},
                                release_nonmember_holds=True, errors='log')

        self.recipients = ["%s@%s" % (list_name, Site.objects.get_current().domain)]
        self.send = True
