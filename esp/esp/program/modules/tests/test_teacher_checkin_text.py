"""Tests for the teacher check-in "text teacher" reminder (ajaxteachertext)."""
from unittest.mock import patch

from esp.program.models import ClassSection, ClassSubject, Program
from esp.program.modules.handlers.grouptextmodule import GroupTextModule
from esp.program.tests import ProgramFrameworkTest


@patch.object(GroupTextModule, 'is_configured', return_value=True)
@patch.object(GroupTextModule, 'sendMessages', return_value=['Sending message to 1 users'])
class TeacherCheckinTextTest(ProgramFrameworkTest):
    def setUp(self):
        super().setUp()
        self.section = ClassSection.objects.filter(parent_class__parent_program=self.program).first()
        self.teacher = self.section.parent_class.get_teachers()[0]
        self.url = '%sajaxteachertext' % self.program.get_onsite_url()
        self.assertTrue(self.client.login(username=self.admins[0].username, password='password'))

    def text(self, section):
        response = self.client.post(self.url, {'username': self.teacher.username, 'section': section})
        self.assertEqual(response.status_code, 200)
        return response.json()['message']

    def test_texts_the_teacher_for_a_section_of_this_program(self, send_messages, is_configured):
        self.assertEqual(self.text(self.section.id), 'Texted teacher')
        send_messages.assert_called_once()

    def test_bad_section_id_is_a_json_error(self, send_messages, is_configured):
        """A non-numeric or unknown section ID gets a JSON error, not a 500 (#6427)."""
        for section in ('abc', '', '999999'):
            with self.subTest(section=section):
                self.assertEqual(self.text(section), 'Section not found')
        send_messages.assert_not_called()

    def test_other_program_section_is_not_found(self, send_messages, is_configured):
        other_program = Program.objects.create(
            url='Other/2099_Spring', name='Other Program', grade_min=7, grade_max=12,
        )
        other_cls = ClassSubject.objects.create(
            title='Other Program Class', category=self.program.class_categories.first(),
            grade_min=7, grade_max=12, parent_program=other_program, class_size_max=30,
        )
        other_section = other_cls.add_section(duration=50 / 60.0)

        self.assertEqual(self.text(other_section.id), 'Section not found')
        send_messages.assert_not_called()
