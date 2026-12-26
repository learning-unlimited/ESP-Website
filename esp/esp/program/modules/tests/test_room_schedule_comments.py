from types import SimpleNamespace

from django.template.loader import render_to_string

from esp.program.tests import ProgramFrameworkTest
from esp.resources.models import Resource, ResourceAssignment, ResourceType


class RoomScheduleCommentsTest(ProgramFrameworkTest):
    def setUp(self):
        super().setUp(num_students=1, num_teachers=1, classes_per_teacher=1)
        self.student = self.students[0]
        self.teacher = self.teachers[0]
        self.section = self.teacher.getTaughtSectionsFromProgram(self.program).first()
        self.room_type = ResourceType.get_or_create('Classroom')

        self.ts1, self.ts2 = list(self.timeslots[:2])
        self.section.meeting_times.set([self.ts1, self.ts2])

    def _assign_room(self, name, timeslot, student_comments='', teacher_comments=''):
        room = Resource.objects.create(
            name=name,
            res_type=self.room_type,
            event=timeslot,
            num_students=25,
        )
        room.res_group.student_comments = student_comments
        room.res_group.teacher_comments = teacher_comments
        room.res_group.save()
        ResourceAssignment.objects.create(resource=room, target=self.section)
        return room

    def test_multi_hour_comments_deduplicated_in_order(self):
        self._assign_room(
            'Room 101', self.ts1,
            student_comments='Take the east elevator',
            teacher_comments='Keybox 1111',
        )
        self._assign_room(
            'Room 101', self.ts2,
            student_comments='Take the east elevator',
            teacher_comments='Keybox 1111',
        )
        self.assertEqual(self.section.student_room_comments(), ['Take the east elevator'])
        self.assertEqual(self.section.teacher_room_comments(), ['Keybox 1111'])

    def test_distinct_room_comments_preserve_chronological_order(self):
        self._assign_room(
            'Room 202', self.ts2,
            student_comments='Second room note',
            teacher_comments='Second teacher note',
        )
        self._assign_room(
            'Room 101', self.ts1,
            student_comments='First room note',
            teacher_comments='First teacher note',
        )
        self.assertEqual(
            self.section.student_room_comments(),
            ['First room note', 'Second room note'],
        )
        self.assertEqual(
            self.section.teacher_room_comments(),
            ['First teacher note', 'Second teacher note'],
        )

    def test_blank_and_null_res_group_comments_omitted(self):
        room = self._assign_room('Room Blank', self.ts1, student_comments='   \n', teacher_comments='')
        self.assertEqual(self.section.student_room_comments(), [])
        self.assertEqual(self.section.teacher_room_comments(), [])

        Resource.objects.filter(pk=room.pk).update(res_group=None)
        self.assertEqual(self.section.student_room_comments(), [])
        self.assertEqual(self.section.teacher_room_comments(), [])

    def test_printable_teacher_schedule_renders_and_escapes_teacher_comments(self):
        self._assign_room(
            'Room 101', self.ts1,
            student_comments='STUDENT_ONLY_DIR',
            teacher_comments='Code 9999 <b>bold</b>',
        )
        self._assign_room(
            'Room 101', self.ts2,
            student_comments='STUDENT_ONLY_DIR',
            teacher_comments='Code 9999 <b>bold</b>',
        )
        html = render_to_string(
            'program/modules/programprintables/teacherschedule.html',
            {
                'program': self.program,
                'teachers': True,
                'moderators': False,
                'settings': SimpleNamespace(ORGANIZATION_SHORT_NAME='ESP'),
                'scheditems': [{'name': self.teacher.name(), 'teacher': self.teacher, 'cls': self.section}],
            },
        )
        self.assertEqual(html.count('Code 9999'), 1)
        self.assertIn('&lt;b&gt;bold&lt;/b&gt;', html)
        self.assertNotIn('<b>bold</b>', html)
        self.assertNotIn('STUDENT_ONLY_DIR', html)

    def test_printable_teacher_schedule_omits_blank_comments(self):
        self._assign_room('Room 101', self.ts1, student_comments='', teacher_comments='')
        html = render_to_string(
            'program/modules/programprintables/teacherschedule.html',
            {
                'program': self.program,
                'teachers': True,
                'moderators': False,
                'settings': SimpleNamespace(ORGANIZATION_SHORT_NAME='ESP'),
                'scheditems': [{'name': self.teacher.name(), 'teacher': self.teacher, 'cls': self.section}],
            },
        )
        self.assertNotIn('<small>', html)

    def test_printable_student_schedules_never_leak_teacher_comments(self):
        self._assign_room(
            'Room 101', self.ts1,
            student_comments='Use <west> door',
            teacher_comments='SECRET_TEACHER_CODE_777',
        )
        self._assign_room(
            'Room 101', self.ts2,
            student_comments='Use <west> door',
            teacher_comments='SECRET_TEACHER_CODE_777',
        )
        self.student.classes = [self.section]
        student_html = render_to_string(
            'program/modules/programprintables/studentschedule.html',
            {'program': self.program, 'students': [self.student]},
        )
        self.assertEqual(student_html.count('Use &lt;west&gt; door'), 1)
        self.assertNotIn('Use <west> door', student_html)
        self.assertNotIn('SECRET_TEACHER_CODE_777', student_html)

        flat_html = render_to_string(
            'program/modules/programprintables/flatstudentschedule.html',
            {
                'program': self.program,
                'scheditems': [{'name': self.student.name(), 'cls': self.section}],
            },
        )
        self.assertEqual(flat_html.count('Use &lt;west&gt; door'), 1)
        self.assertNotIn('SECRET_TEACHER_CODE_777', flat_html)

    def test_online_student_schedules_respect_onsite_local_and_isolate_teacher_comments(self):
        self._assign_room(
            'Room 101', self.ts1,
            student_comments='Near main lobby',
            teacher_comments='SECRET_DOOR_PIN_888',
        )
        timeslot_entry = (
            self.ts1,
            [{'section': self.section, 'first_meeting_time': True, 'meeting_span': 1}],
            1,
            False,
        )
        module = SimpleNamespace(deadline_met=False, deadline_met_or_lottery_open=False)

        for template in ('users/student_schedule_inline.html', 'users/student_schedule.html'):
            with self.subTest(template=template):
                hidden_html = render_to_string(
                    template,
                    {
                        'program': self.program,
                        'prog': self.program,
                        'timeslots': [timeslot_entry],
                        'module': module,
                        'request': SimpleNamespace(user=SimpleNamespace(onsite_local=False)),
                    },
                )
                self.assertNotIn('Near main lobby', hidden_html)
                self.assertNotIn('SECRET_DOOR_PIN_888', hidden_html)

                visible_html = render_to_string(
                    template,
                    {
                        'program': self.program,
                        'prog': self.program,
                        'timeslots': [timeslot_entry],
                        'module': module,
                        'request': SimpleNamespace(user=SimpleNamespace(onsite_local=True)),
                    },
                )
                self.assertIn('Near main lobby', visible_html)
                self.assertNotIn('SECRET_DOOR_PIN_888', visible_html)

    def test_online_teacher_row_respects_can_view_schedule(self):
        self._assign_room(
            'Room 101', self.ts1,
            student_comments='STUDENT_NOTE_HIDDEN',
            teacher_comments='Alarm PIN 5555',
        )
        base_context = {
            'cls': self.section.parent_class,
            'program': self.program,
            'crmi': self.program.classregmoduleinfo,
            'can_req_cancel': False,
            'survey_results': False,
            'friendly_times_with_date': False,
            'email_host_sender': 'example.org',
            'user': self.teacher,
        }
        hidden_html = render_to_string(
            'inclusion/program/class_teacher_list_row.html',
            dict(base_context, can_view_schedule=False),
        )
        self.assertNotIn('Alarm PIN 5555', hidden_html)
        self.assertNotIn('STUDENT_NOTE_HIDDEN', hidden_html)

        visible_html = render_to_string(
            'inclusion/program/class_teacher_list_row.html',
            dict(base_context, can_view_schedule=True),
        )
        self.assertIn('Alarm PIN 5555', visible_html)
        self.assertNotIn('STUDENT_NOTE_HIDDEN', visible_html)
