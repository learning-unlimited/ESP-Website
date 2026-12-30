__author__    = "Individual contributors (see AUTHORS file)"
__date__      = "$DATE$"
__rev__       = "$REV$"
__license__   = "AGPL v.3"
__copyright__ = """
This file is part of the ESP Web Site
Copyright (c) 2011 by the individual contributors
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

from datetime import timedelta
import json
import random

from django.contrib.auth.models import Group
from django.contrib.contenttypes.models import ContentType
from django.db import transaction

from unittest.mock import patch

from esp.cal.models import Event, EventType
from esp.program.tests import ProgramFrameworkTest
from esp.program.modules.base import ProgramModule, ProgramModuleObj
from esp.program.modules.handlers.teacherclassregmodule import TeacherClassRegModule
from esp.program.class_status import ClassStatus
from esp.program.models import ClassSubject, Program, RegistrationType, StudentRegistration
from esp.program.setup import prepare_program, commit_program
from esp.program.forms import ProgramCreationForm
from esp.qsdmedia.models import Media
from esp.resources.models import ResourceType, ResourceRequest
from esp.tagdict.models import Tag
from esp.users.models import ESPUser, Permission
from esp.middleware import ESPError, ESPError_NoLog
from esp.tests.factories import make_program, make_class, make_user

class TeacherClassRegTest(ProgramFrameworkTest):
    def setUp(self, *args, **kwargs):
        super().setUp(num_students=5, room_capacity=5, *args, **kwargs)

        # Select a primary teacher, two other teachers, and the class
        self.teacher = random.choice(self.teachers)
        self.cls = random.choice(self.teacher.getTaughtClasses())
        other_teachers = list(self.teachers)
        other_teachers.remove(self.teacher)
        self.other_teacher1 = random.choice(other_teachers)
        other_teachers.remove(self.other_teacher1)
        self.other_teacher2 = random.choice(other_teachers)

        self.free_teacher1, created = ESPUser.objects.get_or_create(
            username='freeteacher1',
            first_name='Free',
            last_name='Teacher1',
            email='freeteacher1@example.com')
        self.free_teacher1.set_password('password')
        self.free_teacher1.save()
        self.free_teacher2, created = ESPUser.objects.get_or_create(
            username='freeteacher2',
            first_name='Free',
            last_name='Teacher2',
            email='freeteacher2@example.com')
        self.free_teacher2.set_password('password')
        self.free_teacher2.save()

        # Make the teachers available all the time
        for ts in self.program.getTimeSlots():
            self.free_teacher1.addAvailableTime(self.program, ts)
            self.free_teacher2.addAvailableTime(self.program, ts)
        # Make the primary teacher an admin of the class

        # Get and remember the instance of TeacherClassRegModule
        pm = ProgramModule.objects.get(handler='TeacherClassRegModule')
        self.moduleobj = ProgramModuleObj.getFromProgModule(self.program, pm)
        self.moduleobj.user = self.teacher

    def test_grade_range_popup(self):
        # Login the teacher
        self.assertTrue(self.client.login(username=self.teacher.username, password='password'), "Couldn't log in as teacher %s" % self.teacher.username)

        # Try editing the class
        response = self.client.get('%smakeaclass' % self.program.get_teach_url())
        self.assertContains(response, "check_grade_range", status_code=200)

        # Add a tag that specifically removes this functionality
        Tag.setTag('grade_range_popup', self.program, 'False')

        # Try editing the class
        response = self.client.get('%smakeaclass' % self.program.get_teach_url())
        self.assertNotContains(response, "check_grade_range", status_code=200)

    def apply_coteacher_op(self, dict):
        return self.client.post('%scoteachers' % self.program.get_teach_url(), dict)

    def test_adding_coteachers(self):
        # Login the teacher
        self.assertTrue(self.client.login(username=self.teacher.username, password='password'), "Couldn't log in as teacher %s" % self.teacher.username)

        cur_coteachers = []

        # Error on adding self
        response = self.apply_coteacher_op({'op': 'add', 'clsid': self.cls.id, 'teacher_selected': self.teacher.id, 'coteachers': ",".join([str(coteacher.id) for coteacher in cur_coteachers])})
        self.assertContains(response, "Error", status_code=200)

        # Error on no teacher selected
        response = self.apply_coteacher_op({'op': 'add', 'clsid': self.cls.id, 'teacher_selected': '', 'coteachers': ",".join([str(coteacher) for coteacher in cur_coteachers])})
        self.assertContains(response, "Error", status_code=200)

        # Add free_teacher1
        response = self.apply_coteacher_op({'op': 'add', 'clsid': self.cls.id, 'teacher_selected': self.free_teacher1.id, 'coteachers': ",".join([str(coteacher) for coteacher in cur_coteachers])})
        self.assertContains(response, f"({self.free_teacher1.username})", status_code=200)
        cur_coteachers.append(self.free_teacher1.id)

        # Error on adding the same coteacher again
        response = self.apply_coteacher_op({'op': 'add', 'clsid': self.cls.id, 'teacher_selected': self.free_teacher1.id, 'coteachers': ",".join([str(coteacher) for coteacher in cur_coteachers])})
        self.assertContains(response, "Error", status_code=200)

        # Add free_teacher2
        response = self.apply_coteacher_op({'op': 'add', 'clsid': self.cls.id, 'teacher_selected': self.free_teacher2.id, 'coteachers': ",".join([str(coteacher) for coteacher in cur_coteachers])})
        self.assertContains(response, f"({self.free_teacher2.username})", status_code=200)
        cur_coteachers.append(self.free_teacher2.id)

        # Delete free_teacher 1
        response = self.apply_coteacher_op({'op': 'del', 'clsid': self.cls.id, 'delete_coteachers': self.free_teacher1.id, 'coteachers': ",".join([str(coteacher) for coteacher in cur_coteachers])})
        self.assertNotContains(response, f"({self.free_teacher1.username})", status_code=200)
        cur_coteachers.remove(self.free_teacher1.id)

        # Add free_teacher 1
        response = self.apply_coteacher_op({'op': 'add', 'clsid': self.cls.id, 'teacher_selected': self.free_teacher1.id, 'coteachers': ",".join([str(coteacher) for coteacher in cur_coteachers])})
        self.assertContains(response, f"({self.free_teacher1.username})", status_code=200)
        cur_coteachers.append(self.free_teacher1.id)

        # Delete both free_teacher1 and free_teacher2
        response = self.apply_coteacher_op({'op': 'del', 'clsid': self.cls.id, 'delete_coteachers': [self.free_teacher1.id, self.free_teacher2.id], 'coteachers': ",".join([str(coteacher) for coteacher in cur_coteachers])})
        self.assertNotContains(response, f"({self.free_teacher1.username})", status_code=200)
        self.assertNotContains(response, f"({self.free_teacher2.username})", status_code=200)
        cur_coteachers.remove(self.free_teacher1.id)
        cur_coteachers.remove(self.free_teacher2.id)

        # Add free_teacher 1
        response = self.apply_coteacher_op({'op': 'add', 'clsid': self.cls.id, 'teacher_selected': self.free_teacher1.id, 'coteachers': ",".join([str(coteacher) for coteacher in cur_coteachers])})
        self.assertContains(response, f"({self.free_teacher1.username})", status_code=200)
        cur_coteachers.append(self.free_teacher1.id)

        # Save the coteachers
        self.apply_coteacher_op({'op': 'save', 'clsid': self.cls.id, 'coteachers': ",".join([str(coteacher) for coteacher in cur_coteachers])})
        self.assertTrue(self.cls in self.teacher.getTaughtClasses())
        self.assertTrue(self.cls in self.free_teacher1.getTaughtClasses())
        self.assertTrue(not self.cls in self.free_teacher2.getTaughtClasses())

    def test_adding_coteacher_with_overlapping_walkin(self):
        self.assertTrue(self.client.login(username=self.teacher.username, password='password'), "Couldn't log in as teacher %s" % self.teacher.username)
        timeslots = list(self.program.getTimeSlots().order_by('start'))

        # free_teacher1 teaches another class in the second block
        other_cls = make_class(self.program, self.free_teacher1, duration=0.5, accept=True)
        other_cls.get_sections()[0].assign_meeting_times([timeslots[1]])

        def schedule_walkin(end):
            # Starts with the first block so it passes the availability check
            block = Event.objects.create(
                program=self.program, event_type=EventType.get_from_desc('Open Class Time Block'),
                start=timeslots[0].start, end=end, short_description='Walk-in block', description='Walk-in block')
            for sec in self.cls.get_sections():
                sec.duration = '0.5'
                sec.save()
                sec.clear_meeting_times()
                sec.assign_meeting_times([block])

        # Overlaps the second block
        schedule_walkin(timeslots[1].start + timedelta(minutes=30))
        response = self.apply_coteacher_op({'op': 'add', 'clsid': self.cls.id, 'teacher_selected': self.free_teacher1.id})
        self.assertContains(response, "does not have enough free blocks", status_code=200)
        self.assertFalse(self.cls in self.free_teacher1.getTaughtClasses())

        # Ends exactly when the second block starts
        schedule_walkin(timeslots[1].start)
        response = self.apply_coteacher_op({'op': 'add', 'clsid': self.cls.id, 'teacher_selected': self.free_teacher1.id})
        self.assertNotContains(response, "does not have enough free blocks", status_code=200)
        self.assertTrue(self.cls in self.free_teacher1.getTaughtClasses())

    def test_coteachers_post_data_is_not_trusted(self):
        # Login the teacher
        self.assertTrue(self.client.login(username=self.teacher.username, password='password'), "Couldn't log in as teacher %s" % self.teacher.username)

        # Forge POST data pretending this teacher is already in the coteacher list.
        # This should be ignored, and the add should still succeed.
        response = self.apply_coteacher_op({
            'op': 'add',
            'clsid': self.cls.id,
            'teacher_selected': self.free_teacher1.id,
            'coteachers': str(self.free_teacher1.id),
        })

        self.assertContains(response, "({})".format(self.free_teacher1.username), status_code=200)
        self.assertTrue(self.cls in self.free_teacher1.getTaughtClasses())

    def add_resource_request(self, sec, res_type, val):
        rr = ResourceRequest()
        rr.target = sec
        rr.res_type = res_type
        rr.desired_value = val
        rr.save()

    def delete_resource_request(self, sec, res_type):
        ResourceRequest.objects.filter(target = sec, res_type = res_type).delete()

    def has_resource_pair_with_teacher(self, res_type, val_index, teacher):
        label = f'teacher_res_{res_type.id}_{val_index}'
        label_list = [resource_pair[0] for resource_pair in self.moduleobj.get_resource_pairs()]
        if not label in label_list:
            return False
        i = label_list.index(label)
        teacher_list = ESPUser.objects.filter(self.moduleobj.get_resource_pairs()[i][2])
        return teacher in teacher_list

    @transaction.atomic
    def test_get_resource_pairs(self):
        prog = self.program
        new_res_type1 = ResourceType.get_or_create('NewResource1', program = self.program)
        new_res_type2 = ResourceType.get_or_create('NewResource2', program = self.program)
        sec = random.choice(self.cls.sections.all())

        self.add_resource_request(sec, new_res_type1, 'Yes')
        self.assertTrue(self.has_resource_pair_with_teacher(new_res_type1, 0, self.teacher))

        self.add_resource_request(sec, new_res_type2, 'ThisValueIsAwesome')
        self.assertTrue(self.has_resource_pair_with_teacher(new_res_type2, 0, self.teacher))

        self.delete_resource_request(sec, new_res_type1)
        self.assertTrue(not self.has_resource_pair_with_teacher(new_res_type1, 0, self.teacher))

    def check_all_teachers(self, all_teachers):
        teaching_teachers = [teacher for teacher in self.teachers
                                     if len(teacher.getTaughtClasses()) > 0]
        return set(teaching_teachers) == set(all_teachers)

    @transaction.atomic
    def test_teachers(self):
        # Get the instance of StudentClassRegModule
        pm = ProgramModule.objects.get(handler='StudentClassRegModule')
        ProgramModuleObj.getFromProgModule(self.program, pm)

        d = self.moduleobj.teachers()

        # Reject a class from self.teacher, approve a class from self.other_teacher1, make a class from self.other_teacher2 proposed
        cls1 = random.choice(self.teacher.getTaughtClasses())
        cls1.status = ClassStatus.REJECTED
        cls1.save()
        cls2 = random.choice(self.other_teacher1.getTaughtClasses())
        cls2.status = ClassStatus.ACCEPTED
        cls2.save()
        cls3 = random.choice(self.other_teacher2.getTaughtClasses())
        cls3.status = ClassStatus.UNREVIEWED
        cls3.save()
        # Check them
        d = self.moduleobj.teachers()
        self.assertTrue(self.teacher in d['class_rejected'])
        self.assertTrue(self.other_teacher1 in d['class_approved'])
        self.assertTrue(self.other_teacher2 in d['class_proposed'])
        # Undo the statuses
        cls1.status = ClassStatus.ACCEPTED
        cls1.save()
        cls2.status = ClassStatus.ACCEPTED
        cls2.save()
        cls3.status = ClassStatus.ACCEPTED
        cls3.save()

        # Schedule the classes randomly
        self.schedule_randomly()
        # Find an empty class
        cls = random.choice([cls for cls in self.program.classes() if not cls.isFull() and not cls.is_nearly_full(ClassSubject.get_capacity_factor())])
        teacher = cls.get_teachers()[0]
        classes = list(teacher.getTaughtClasses())
        classes.remove(cls)
        for c in classes:
            c.removeTeacher(teacher)
        d = self.moduleobj.teachers()
        # Check it
        self.assertTrue(teacher not in d['class_full'] and teacher not in d['class_nearly_full'])

        # Mostly fill it
        self.add_student_profiles()
        for i in range(0, 4):
            cur_student = self.students[i]
            cls.preregister_student(cur_student)
        # Check it
        d = self.moduleobj.teachers()
        self.assertTrue(teacher in d['class_nearly_full'])
        self.assertTrue(teacher not in d['class_full'])

        # Fill it
        cls.get_sections()[0].preregister_student(self.students[4])
        # Check it
        d = self.moduleobj.teachers()
        self.assertTrue(teacher in d['class_full'])
        self.assertTrue(teacher in d['class_nearly_full'])

        # Make a program
        self.create_past_program()

        # Create a class for the teacher
        new_class, created = ClassSubject.objects.get_or_create(category=self.categories[0], grade_min=7, grade_max=12, parent_program=self.new_prog, class_size_max=30, class_info='Previous class!')
        new_class.makeTeacher(self.teacher)
        new_class.add_section(duration=50.0/60.0)
        new_class.accept()
        # Check taught_before
        d = self.moduleobj.teachers()
        self.assertTrue(self.teacher in d['taught_before'])

    @transaction.atomic
    def test_deadline_met(self):

        self.assertTrue(self.moduleobj.deadline_met())
        self.moduleobj.user = self.teachers[0]
        self.assertTrue(self.moduleobj.deadline_met())

        Permission.objects.filter(permission_type__startswith='Teacher', program=self.moduleobj.program).delete()

        self.assertTrue(not self.moduleobj.deadline_met())
        self.moduleobj.user = self.teacher
        self.assertTrue(not self.moduleobj.deadline_met())

    # Regression: fix for GET/POST boolean guard in teacherlookup
    def test_teacherlookup_post_with_name_returns_json(self):
        """POST with 'name' absent from GET must return JSON, not redirect."""
        self.client.login(username=self.teacher.username, password='password')
        url = '%steacherlookup' % self.program.get_teach_url()
        response = self.client.post(url, {'name': 'teacher'})
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(json.loads(response.content), list)

    def test_teacherlookup_no_name_redirects(self):
        """Request without 'name' in GET or POST must redirect via goToCore."""
        self.client.login(username=self.teacher.username, password='password')
        url = '%steacherlookup' % self.program.get_teach_url()
        self.assertEqual(self.client.get(url).status_code, 302)

    def test_makeaclass_no_durations_shows_warning(self):
        """Assert that duration warning banner is shown when no timeslots/durations exist."""
        self.assertTrue(self.client.login(username=self.teacher.username, password='password'), "Failed to log in")
        # Delete class timeslots configured in setUp
        Event.objects.filter(program=self.program, event_type__description='Class Time Block').delete()
        self.assertEqual(len(self.program.countTimeSlots()), 0)
        url = '%smakeaclass' % self.program.get_teach_url()
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'no valid class meeting timeslots or durations are available')
    @transaction.atomic
    def test_ajaxstudentattendance_rejects_unrelated_teacher(self):
        """A teacher with no relationship to a section must not be able to
        mutate its attendance/enrollment via ajaxstudentattendance.

        Regression test for missing object-level authorization: the view is
        guarded by @needs_teacher (a global role check), but unlike its sibling
        views (section_attendance, section_students, class_students) it never
        verifies canEdit()/canMod() on the target section.
        """
        attacker = self.teacher
        victim_cls = random.choice(self.other_teacher1.getTaughtClasses())
        victim_section = victim_cls.get_sections()[0]
        student = self.students[0]

        # Precondition: attacker genuinely lacks rights to the section
        self.assertNotIn(attacker, victim_cls.get_teachers())
        self.assertFalse(attacker.canEdit(victim_section.parent_class),
                         "Test setup invalid: attacker can edit victim class")
        self.assertFalse(attacker.canMod(victim_section),
                         "Test setup invalid: attacker can moderate victim section")

        attended = RegistrationType.objects.get_or_create(
            name='Attended', category='student')[0]
        self.assertFalse(
            StudentRegistration.valid_objects().filter(
                user=student, section=victim_section, relationship=attended
            ).exists())

        # Exploit: POST as attacker against the victim's secid
        self.assertTrue(
            self.client.login(username=attacker.username, password='password'),
            "Couldn't log in as attacker %s" % attacker.username)

        url = '%sajaxstudentattendance' % self.program.get_teach_url()
        response = self.client.post(url, {
            'student': student.username,
            'secid': victim_section.id,
        })

        self.assertEqual(response.status_code, 200)
        payload = json.loads(response.content)

        # Desired (post-fix) behaviour: mutation refused, student NOT attended
        self.assertFalse(
            StudentRegistration.valid_objects().filter(
                user=student, section=victim_section, relationship=attended
            ).exists(),
            "SECURITY: unrelated teacher was able to mark a student as "
            "attending a section they do not teach (secid=%s). Response: %r"
            % (victim_section.id, payload))

    @transaction.atomic
    def test_section_students_rejects_unrelated_teacher(self):
        """Control: the sibling view section_students DOES enforce the check,
        confirming the expected authorization model for this module."""
        attacker = self.teacher
        victim_cls = random.choice(self.other_teacher1.getTaughtClasses())
        victim_section = victim_cls.get_sections()[0]

        self.assertFalse(attacker.canEdit(victim_section.parent_class))
        self.assertFalse(attacker.canMod(victim_section))

        self.assertTrue(
            self.client.login(username=attacker.username, password='password'))
        url = '%ssection_students' % self.program.get_teach_url()
        response = self.client.post(url, {'secid': victim_section.id})
        self.assertContains(response, 'do not have privileges to edit', status_code=200)

    @transaction.atomic
    def test_class_docs_delete_own_document_succeeds(self):
        """Teacher can delete a document belonging to their own class."""
        doc = Media.objects.create(friendly_name='My Class Doc', owner=self.cls)
        self.assertTrue(
            self.client.login(username=self.teacher.username, password='password'))
        url = '%sclass_docs/%d' % (self.program.get_teach_url(), self.cls.id)
        response = self.client.post(url, {'command': 'delete', 'docid': doc.id})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Media.objects.filter(id=doc.id).exists())

    @transaction.atomic
    def test_class_docs_delete_other_class_document_fails(self):
        """Teacher cannot delete a document belonging to a class they cannot edit."""
        attacker = self.teacher
        victim_cls = random.choice(self.other_teacher1.getTaughtClasses())
        self.assertFalse(attacker.canEdit(victim_cls))

        victim_doc = Media.objects.create(friendly_name='Victim Doc', owner=victim_cls)

        self.assertTrue(
            self.client.login(username=attacker.username, password='password'))
        url = '%sclass_docs/%d' % (self.program.get_teach_url(), self.cls.id)
        response = self.client.post(url, {'command': 'delete', 'docid': victim_doc.id})
        self.assertEqual(response.status_code, 200)

        # Victim document must not have been deleted
        self.assertTrue(Media.objects.filter(id=victim_doc.id).exists())

    @transaction.atomic
    def test_class_docs_rename_own_document_succeeds(self):
        """Teacher can rename a document belonging to their own class."""
        doc = Media.objects.create(friendly_name='Original Name', owner=self.cls)
        self.assertTrue(
            self.client.login(username=self.teacher.username, password='password'))
        url = '%sclass_docs/%d' % (self.program.get_teach_url(), self.cls.id)
        response = self.client.post(url, {
            'command': 'rename',
            'docid': doc.id,
            'title': 'New Name',
        })
        self.assertEqual(response.status_code, 200)
        doc.refresh_from_db()
        self.assertEqual(doc.friendly_name, 'New Name')

    @transaction.atomic
    def test_class_docs_rename_other_class_document_fails(self):
        """Teacher cannot rename a document belonging to a class they cannot edit."""
        attacker = self.teacher
        victim_cls = random.choice(self.other_teacher1.getTaughtClasses())
        self.assertFalse(attacker.canEdit(victim_cls))

        victim_doc = Media.objects.create(friendly_name='Original Name', owner=victim_cls)

        self.assertTrue(
            self.client.login(username=attacker.username, password='password'))
        url = '%sclass_docs/%d' % (self.program.get_teach_url(), self.cls.id)
        response = self.client.post(url, {
            'command': 'rename',
            'docid': victim_doc.id,
            'title': 'Hacked Name',
        })
        self.assertEqual(response.status_code, 200)

        # Victim document must remain untouched
        victim_doc.refresh_from_db()
        self.assertEqual(victim_doc.friendly_name, 'Original Name')

    @transaction.atomic
    def test_class_docs_copy_doc_rejects_non_class_owner(self):
        """Teacher cannot copy a document owned by a non-class object whose
        owner_id matches the id of a class they teach."""
        program_ct = ContentType.objects.get_for_model(Program)
        program_doc = Media.objects.create(
            friendly_name='Program Doc', owner_type=program_ct, owner_id=self.cls.id)

        self.assertTrue(
            self.client.login(username=self.teacher.username, password='password'))
        url = '%sclass_docs/%d' % (self.program.get_teach_url(), self.cls.id)
        response = self.client.post(url, {'command': 'copy_doc', 'docid': program_doc.id})
        self.assertContains(response, 'You do not have permission to copy this document.')
        self.assertFalse(Media.objects.filter(friendly_name='Program Doc')
                         .exclude(id=program_doc.id).exists())

    def test_copyaclass_authorized_teacher_can_copy(self):
        """Test A: An authorized teacher can copy a class they teach.
        The form is populated with the source class's fields."""
        self.assertTrue(
            self.client.login(username=self.teacher.username, password='password'))
        url = '%scopyaclass' % self.program.get_teach_url()
        response = self.client.get(url, {'cls': self.cls.id})
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'program/modules/teacherclassregmodule/classedit.html')
        self.assertContains(response, self.cls.title)
        self.assertIn('form', response.context)
        self.assertEqual(response.context['form'].initial['title'], self.cls.title)

    @patch.object(TeacherClassRegModule, 'makeaclass_logic')
    def test_copyaclass_unauthorized_teacher_cannot_copy(self, mock_makeaclass_logic):
        """Test B: An unauthorized teacher cannot copy another teacher's class.
        The request is denied, no protected data is exposed, and makeaclass_logic is not invoked."""
        attacker = self.teacher
        victim_cls = random.choice(self.other_teacher1.getTaughtClasses())
        self.assertNotIn(attacker, victim_cls.get_teachers())
        self.assertFalse(attacker.canEdit(victim_cls))

        self.assertTrue(
            self.client.login(username=attacker.username, password='password'))
        url = '%scopyaclass' % self.program.get_teach_url()
        response = self.client.get(url, {'cls': victim_cls.id})
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'program/modules/teacherclassregmodule/cannoteditclass.html')
        self.assertContains(response, 'do not have privileges to edit')
        self.assertNotContains(response, victim_cls.title)
        if victim_cls.class_info:
            self.assertNotContains(response, victim_cls.class_info)
        self.assertNotIn('form', response.context)
        mock_makeaclass_logic.assert_not_called()

    def test_copyaclass_cross_program_unauthorized_rejected(self):
        """Test C1: Cross-program access to an unauthorized class is rejected."""
        attacker = self.teacher
        other_prog = make_program(program_type='OtherProg', instance_name='2025_Fall')
        other_cls = make_class(other_prog, self.other_teacher1, title='Secret Cross Program Class')
        self.assertFalse(attacker.canEdit(other_cls))

        self.assertTrue(
            self.client.login(username=attacker.username, password='password'))
        url = '%scopyaclass' % self.program.get_teach_url()
        response = self.client.get(url, {'cls': other_cls.id})
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'program/modules/teacherclassregmodule/cannoteditclass.html')
        self.assertContains(response, 'do not have privileges to edit')
        self.assertNotContains(response, other_cls.title)

    def test_copyaclass_cross_program_authorized_allowed(self):
        """Test C2: Legitimate cross-program copying by the teacher who taught
        the class in another program is permitted."""
        other_prog = make_program(program_type='PastProg', instance_name='2024_Spring')
        past_cls = make_class(other_prog, self.teacher, title='My Past Program Class')
        self.assertTrue(self.teacher.canEdit(past_cls))

        self.assertTrue(
            self.client.login(username=self.teacher.username, password='password'))
        url = '%scopyaclass' % self.program.get_teach_url()
        response = self.client.get(url, {'cls': past_cls.id})
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'program/modules/teacherclassregmodule/classedit.html')
        self.assertContains(response, past_cls.title)
        self.assertEqual(response.context['form'].initial['title'], past_cls.title)

    def test_copyaclass_invalid_and_nonexistent_ids(self):
        """Test D: Missing, malformed, and nonexistent class IDs fail safely."""
        self.assertTrue(
            self.client.login(username=self.teacher.username, password='password'))
        url = '%scopyaclass' % self.program.get_teach_url()

        # Missing cls parameter
        response = self.client.get(url)
        self.assertEqual(response.status_code, 500)
        self.assertTemplateUsed(response, 'error.html')
        self.assertEqual(response.context['error_type'], 'ESPError_NoLog')
        self.assertIn("No class specified!", str(response.context['error']))

        # Empty cls parameter
        response = self.client.get(url, {'cls': ''})
        self.assertEqual(response.status_code, 500)
        self.assertTemplateUsed(response, 'error.html')
        self.assertEqual(response.context['error_type'], 'ESPError_NoLog')
        self.assertIn("No class specified!", str(response.context['error']))

        # Malformed non-numeric cls parameter (graceful ESPError, not unhandled ValueError)
        response = self.client.get(url, {'cls': 'invalid_id'})
        self.assertEqual(response.status_code, 500)
        self.assertTemplateUsed(response, 'error.html')
        self.assertEqual(response.context['error_type'], 'ESPError_NoLog')
        self.assertIn("Invalid integer for class ID!", str(response.context['error']))

        # Nonexistent class ID
        response = self.client.get(url, {'cls': '999999'})
        self.assertEqual(response.status_code, 500)
        self.assertTemplateUsed(response, 'error.html')
        self.assertEqual(response.context['error_type'], 'ESPError_NoLog')
        self.assertIn("No class found matching this ID!", str(response.context['error']))

    def test_copyaclass_administrator_behavior(self):
        """Test E: Administrator and privileged user privilege semantics.
        An admin of the program can copy any class in that program even if not teaching it.
        An admin of another program without access to this program is denied."""
        admin = self.admins[0]
        victim_cls = self.cls
        self.assertNotIn(admin, victim_cls.get_teachers())
        self.assertTrue(admin.canEdit(victim_cls))

        self.assertTrue(
            self.client.login(username=admin.username, password='password'))
        url = '%scopyaclass' % self.program.get_teach_url()
        response = self.client.get(url, {'cls': victim_cls.id})
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'program/modules/teacherclassregmodule/classedit.html')
        self.assertContains(response, victim_cls.title)
        self.assertIn('form', response.context)
        self.assertEqual(response.context['form'].initial['title'], victim_cls.title)

        # A user who is an admin only for another program cannot copy a class from this program
        other_prog = make_program(program_type='OtherProg', instance_name='2025_Fall')
        other_admin = make_user('Teacher', username='other_prog_admin')
        Permission.objects.create(user=other_admin, program=other_prog, permission_type='Administer')
        self.assertTrue(other_admin.isAdmin(other_prog))
        self.assertFalse(other_admin.isAdmin(self.program))
        self.assertFalse(other_admin.canEdit(self.cls))

        self.assertTrue(
            self.client.login(username=other_admin.username, password='password'))
        url = '%scopyaclass' % other_prog.get_teach_url()
        response = self.client.get(url, {'cls': self.cls.id})
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'program/modules/teacherclassregmodule/cannoteditclass.html')
        self.assertContains(response, 'do not have privileges to edit')
        self.assertNotContains(response, self.cls.title)

    @transaction.atomic
    def test_cancelrequest_own_class_succeeds(self):
        """A teacher can request cancellation for their own class in the program."""
        from django.core import mail

        mail.outbox.clear()
        self.assertTrue(self.client.login(username=self.teacher.username, password='password'))
        url = '%scancelrequest' % self.program.get_teach_url()
        response = self.client.post(url, {'cls': self.cls.id, 'reason': 'Schedule conflict'})
        self.assertEqual(response.status_code, 302)
        self.assertGreaterEqual(len(mail.outbox), 2)

    @transaction.atomic
    def test_cancelrequest_rejects_other_teacher_class(self):
        """An unrelated teacher cannot request cancellation for another teacher's class (#6364)."""
        from django.core import mail

        mail.outbox.clear()
        victim_cls = random.choice(self.other_teacher1.getTaughtClasses(self.program))
        self.assertFalse(self.teacher.canEdit(victim_cls))
        self.assertTrue(self.client.login(username=self.teacher.username, password='password'))

        url = '%scancelrequest' % self.program.get_teach_url()
        response = self.client.post(url, {'cls': victim_cls.id, 'reason': 'Unauthorized'})
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'program/modules/teacherclassregmodule/cannoteditclass.html')
        self.assertEqual(len(mail.outbox), 0)

    @transaction.atomic
    def test_cancelrequest_rejects_cross_program_class(self):
        """cancelrequest scopes the class lookup to the URL's program (#6364)."""
        from django.core import mail

        mail.outbox.clear()
        other_prog = make_program(program_type='OtherTeachProg', instance_name='2026_Fall')
        other_cls = make_class(other_prog, self.teacher)
        self.assertTrue(self.client.login(username=self.teacher.username, password='password'))

        url = '%scancelrequest' % self.program.get_teach_url()
        response = self.client.post(url, {'cls': other_cls.id, 'reason': 'Cross-program'})
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'program/modules/teacherclassregmodule/cannoteditclass.html')
        self.assertEqual(len(mail.outbox), 0)

    @transaction.atomic
    def test_cancelrequest_handles_missing_and_invalid_cls(self):
        """Missing, non-numeric, or nonexistent cls values render cannoteditclass without a 500 (#6364)."""
        from django.core import mail

        self.assertTrue(self.client.login(username=self.teacher.username, password='password'))
        url = '%scancelrequest' % self.program.get_teach_url()

        for payload in [{'reason': 'Missing'}, {'cls': 'abc', 'reason': 'Invalid'}, {'cls': '999999999', 'reason': 'Nonexistent'}]:
            mail.outbox.clear()
            response = self.client.post(url, payload)
            self.assertEqual(response.status_code, 200)
            self.assertTemplateUsed(response, 'program/modules/teacherclassregmodule/cannoteditclass.html')
            self.assertEqual(len(mail.outbox), 0)


class TeacherScheduleDeadlineTest(ProgramFrameworkTest):
    """Tests for the Teacher/Classes/Schedule deadline."""

    #   Permissions that grant Teacher/Classes/Schedule, directly or by
    #   implication.  Deleting exactly these closes the schedule deadline while
    #   leaving the rest of teacher reg reachable.
    SCHEDULE_PERMS = ['Teacher/All', 'Teacher/Classes/All',
                      'Teacher/Classes/Schedule']

    def setUp(self, *args, **kwargs):
        super().setUp(*args, **kwargs)

        self.add_user_profiles()

        scrmi = self.program.studentclassregmoduleinfo
        scrmi.force_show_required_modules = False
        scrmi.save()

        self.teacher = self.teachers[0]
        pm = ProgramModule.objects.get(handler='TeacherClassRegModule')
        self.moduleobj = ProgramModuleObj.getFromProgModule(self.program, pm)
        self.moduleobj.user = self.teacher

        #   Give the sections real room/time assignments, so the templates have
        #   something to hide.
        self.schedule_randomly()

    def close_schedule_deadline(self):
        """Remove every permission that would grant Teacher/Classes/Schedule."""
        Permission.objects.filter(
            permission_type__in=self.SCHEDULE_PERMS,
            program=self.program,
        ).delete()

    @transaction.atomic
    def test_schedule_permission_seeded_for_new_program(self):
        """New programs get the deadline default-open, so it is discoverable."""
        perm = Permission.objects.filter(
            permission_type='Teacher/Classes/Schedule',
            program=self.program,
            role__name='Teacher',
        ).first()
        self.assertIsNotNone(
            perm, "prepare_program() should seed Teacher/Classes/Schedule")
        self.assertIsNone(perm.end_date,
                          "The seeded schedule deadline should not expire")

    @transaction.atomic
    def test_can_view_schedule_by_implication(self):
        """Teacher/All implies Teacher/Classes/Schedule."""
        Permission.objects.filter(
            permission_type='Teacher/Classes/Schedule',
            program=self.program,
        ).delete()
        self.assertTrue(self.moduleobj.prepare({})['can_view_schedule'])

    @transaction.atomic
    def test_can_view_schedule_with_specific_permission(self):
        """Teacher/Classes/Schedule on its own is enough."""
        self.close_schedule_deadline()
        Permission.objects.create(
            permission_type='Teacher/Classes/Schedule',
            program=self.program,
            role=Group.objects.get(name='Teacher'),
        )
        self.assertTrue(self.moduleobj.prepare({})['can_view_schedule'])

    @transaction.atomic
    def test_cannot_view_schedule_when_deadline_closed(self):
        self.close_schedule_deadline()
        self.assertFalse(self.moduleobj.prepare({})['can_view_schedule'])

    @transaction.atomic
    def test_admin_always_sees_schedule(self):
        """Admins bypass the deadline check."""
        self.close_schedule_deadline()
        self.moduleobj.user = self.admins[0]
        self.assertTrue(self.moduleobj.prepare({})['can_view_schedule'])

    @transaction.atomic
    def test_teacherreg_shows_schedule_when_open(self):
        self.assertTrue(self.client.login(username=self.teacher.username,
                                          password='password'))
        response = self.client.get('%steacherreg' % self.program.get_teach_url())
        self.assertContains(response, 'Room:', status_code=200)
        self.assertNotContains(response, 'Schedule not yet available.')

    @transaction.atomic
    def test_teacherreg_hides_schedule_when_closed(self):
        self.close_schedule_deadline()
        self.assertTrue(self.client.login(username=self.teacher.username,
                                          password='password'))
        response = self.client.get('%steacherreg' % self.program.get_teach_url())
        self.assertContains(response, 'Schedule not yet available.', status_code=200)
        self.assertNotContains(response, 'Room:')

    @transaction.atomic
    def test_class_status_hides_time_blocks_when_closed(self):
        cls = self.teacher.getTaughtClasses(self.program)[0]
        self.assertTrue(self.client.login(username=self.teacher.username,
                                          password='password'))
        url = '%sclass_status/%d' % (self.program.get_teach_url(), cls.id)

        self.assertContains(self.client.get(url), 'Time Blocks', status_code=200)

        self.close_schedule_deadline()
        self.assertNotContains(self.client.get(url), 'Time Blocks', status_code=200)

    @transaction.atomic
    def test_prepare_default_context_independent_across_calls(self):
        """Separate calls to prepare() without context must receive independent dictionaries."""
        res1 = self.moduleobj.prepare()
        res2 = self.moduleobj.prepare()
        self.assertIsNot(res1, res2)
        res1['injected_leak'] = 'leaked_data'
        res3 = self.moduleobj.prepare()
        self.assertNotIn('injected_leak', res3)
        self.assertEqual(res3['crmi'], self.moduleobj.crmi)

    @transaction.atomic
    def test_prepare_explicit_context_preserved(self):
        """Explicit context dictionary must be preserved and mutated."""
        explicit_ctx = {'initial_key': 'initial_val'}
        res = self.moduleobj.prepare(explicit_ctx)
        self.assertIs(res, explicit_ctx)
        self.assertEqual(res['initial_key'], 'initial_val')
        self.assertEqual(res['crmi'], self.moduleobj.crmi)

    @transaction.atomic
    def test_prepare_explicit_empty_dict_preserved(self):
        """An explicit empty dictionary {} must not be replaced by a new dictionary."""
        empty_ctx = {}
        res = self.moduleobj.prepare(empty_ctx)
        self.assertIs(res, empty_ctx)
        self.assertEqual(res['crmi'], self.moduleobj.crmi)
