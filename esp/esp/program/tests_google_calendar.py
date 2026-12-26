import datetime
import urllib.parse

from django.template import Context, Template
from django.template.loader import render_to_string
from django.test import override_settings

from esp.cal.models import Event, EventType
from esp.program.class_status import ClassStatus
from esp.program.models import ClassSection
from esp.program.templatetags.class_render_row import render_class_teacher_list_row
from esp.program.tests import ProgramFrameworkTest
from esp.resources.models import Resource


class GoogleCalendarUrlTest(ProgramFrameworkTest):
    def setUp(self, *args, **kwargs):
        kwargs.update({
            'num_timeslots': 3,
            'num_rooms': 1,
            'num_teachers': 1,
            'classes_per_teacher': 1,
            'sections_per_class': 1,
        })
        super().setUp(*args, **kwargs)
        self.section = ClassSection.objects.filter(
            parent_class__parent_program=self.program
        ).first()
        self.subject = self.section.parent_class
        self.section.clearRooms()
        self.section.clear_meeting_times()
        self.event_type = EventType.objects.get_or_create(description='Class')[0]

    def _make_event(self, start, end):
        return Event.objects.create(
            start=start,
            end=end,
            description='Test slot',
            event_type=self.event_type,
            program=self.program,
        )

    def _parse_url(self, url):
        parsed = urllib.parse.urlparse(url)
        self.assertEqual(parsed.scheme, 'https')
        self.assertEqual(parsed.netloc, 'www.google.com')
        self.assertEqual(parsed.path, '/calendar/event')
        return urllib.parse.parse_qs(parsed.query)

    def _render_row(self, can_view_schedule=True):
        return render_to_string(
            'inclusion/program/class_teacher_list_row.html',
            {
                'cls': self.subject,
                'program': self.program,
                'crmi': self.program.classregmoduleinfo,
                'can_req_cancel': False,
                'survey_results': False,
                'can_view_schedule': can_view_schedule,
                'friendly_times_with_date': True,
                'email_host_sender': 'example.org',
                'user': self.teachers[0],
            },
        )

    @override_settings(TIME_ZONE='America/New_York')
    def test_naive_est_and_edt_converted_to_utc(self):
        # Winter (EST, UTC-5): 10:00-11:30 local -> 15:00-16:30 UTC
        winter_event = self._make_event(
            datetime.datetime(2026, 1, 15, 10, 0),
            datetime.datetime(2026, 1, 15, 11, 30),
        )
        self.section.assign_meeting_times([winter_event])
        [(_, winter_url)] = self.section.google_calendar_urls()
        self.assertEqual(self._parse_url(winter_url)['dates'], ['20260115T150000Z/20260115T163000Z'])
        self.assertIn('dates=20260115T150000Z%2F20260115T163000Z', winter_url)

        # Summer (EDT, UTC-4): 10:00-11:30 local -> 14:00-15:30 UTC
        summer_event = self._make_event(
            datetime.datetime(2026, 7, 15, 10, 0),
            datetime.datetime(2026, 7, 15, 11, 30),
        )
        self.section.clear_meeting_times()
        self.section.assign_meeting_times([summer_event])
        [(_, summer_url)] = self.section.google_calendar_urls()
        self.assertEqual(self._parse_url(summer_url)['dates'], ['20260715T140000Z/20260715T153000Z'])

    @override_settings(TIME_ZONE='America/New_York')
    def test_encodes_unicode_and_special_chars_and_omits_empty_fields(self):
        event = self._make_event(
            datetime.datetime(2026, 7, 15, 10, 0),
            datetime.datetime(2026, 7, 15, 11, 0),
        )
        self.subject.title = 'Café & Quantum: A+B?'
        self.subject.class_info = '   '
        self.subject.save()
        self.section.assign_meeting_times([event])

        [(_, url)] = self.section.google_calendar_urls()
        params = self._parse_url(url)
        self.assertEqual(params['action'], ['TEMPLATE'])
        self.assertEqual(params['text'], [f'{self.program.niceName()}: Café & Quantum: A+B?'])
        self.assertNotIn('location', params)
        self.assertNotIn('details', params)

        self.subject.class_info = 'Bring snacks & café notes (100% fun!)'
        self.subject.save()
        room = Resource.objects.create(
            name='Room 10-250 (Building A & B)',
            event=event,
            res_type=Resource.objects.filter(event=self.timeslots[0]).first().res_type,
        )
        self.section.assign_room(room)

        [(_, url_with_details)] = self.section.google_calendar_urls()
        params = self._parse_url(url_with_details)
        self.assertEqual(params['location'], ['Room 10-250 (Building A & B)'])
        self.assertEqual(params['details'], ['Bring snacks & café notes (100% fun!)'])

    @override_settings(TIME_ZONE='America/New_York')
    def test_long_details_truncated(self):
        event = self._make_event(
            datetime.datetime(2026, 7, 15, 10, 0),
            datetime.datetime(2026, 7, 15, 11, 0),
        )
        self.subject.class_info = 'x' * 1500
        self.subject.save()
        self.section.assign_meeting_times([event])

        [(_, url)] = self.section.google_calendar_urls()
        details = self._parse_url(url)['details'][0]
        self.assertEqual(len(details), 1000)
        self.assertTrue(details.endswith('...'))

    def test_unscheduled_section_returns_empty_and_renders_no_link(self):
        self.assertEqual(self.section.google_calendar_urls(), [])
        html = self._render_row(can_view_schedule=True)
        self.assertNotIn('Add to Google Calendar', html)
        self.assertNotIn('href=""', html)

    @override_settings(TIME_ZONE='America/New_York')
    def test_contiguous_and_separate_blocks(self):
        # Two contiguous slots collapse into one calendar event
        slot1 = self._make_event(
            datetime.datetime(2026, 7, 11, 10, 0),
            datetime.datetime(2026, 7, 11, 11, 0),
        )
        slot2 = self._make_event(
            datetime.datetime(2026, 7, 11, 11, 0),
            datetime.datetime(2026, 7, 11, 12, 0),
        )
        # Separate week (e.g., HSSP) becomes a second distinct event
        next_week = self._make_event(
            datetime.datetime(2026, 7, 18, 10, 0),
            datetime.datetime(2026, 7, 18, 12, 0),
        )
        self.section.assign_meeting_times([slot1, slot2, next_week])

        results = self.section.google_calendar_urls()
        self.assertEqual(len(results), 2)
        self.assertEqual(
            self._parse_url(results[0][1])['dates'],
            ['20260711T140000Z/20260711T160000Z'],
        )
        self.assertEqual(
            self._parse_url(results[1][1])['dates'],
            ['20260718T140000Z/20260718T160000Z'],
        )

        html = self._render_row(can_view_schedule=True)
        self.assertEqual(html.count('Add to Google Calendar ('), 2)
        self.assertIn('target="_blank" rel="noopener noreferrer"', html)

    @override_settings(TIME_ZONE='America/New_York')
    def test_template_respects_can_view_schedule(self):
        event = self._make_event(
            datetime.datetime(2026, 7, 11, 10, 0),
            datetime.datetime(2026, 7, 11, 11, 0),
        )
        self.section.assign_meeting_times([event])

        visible_html = self._render_row(can_view_schedule=True)
        self.assertIn('Add to Google Calendar</a>', visible_html)
        self.assertIn('https://www.google.com/calendar/event?', visible_html)
        self.assertIn('target="_blank" rel="noopener noreferrer"', visible_html)

        hidden_html = self._render_row(can_view_schedule=False)
        self.assertNotIn('Add to Google Calendar', hidden_html)
        self.assertNotIn('www.google.com/calendar/event', hidden_html)

    @override_settings(TIME_ZONE='America/New_York')
    def test_nested_overlapping_intervals_preserve_max_end(self):
        outer = self._make_event(
            datetime.datetime(2026, 7, 11, 10, 0),
            datetime.datetime(2026, 7, 11, 12, 0),
        )
        inner = self._make_event(
            datetime.datetime(2026, 7, 11, 11, 0),
            datetime.datetime(2026, 7, 11, 11, 30),
        )
        self.section.assign_meeting_times([outer, inner])

        results = self.section.google_calendar_urls()
        self.assertEqual(len(results), 1)
        self.assertEqual(
            self._parse_url(results[0][1])['dates'],
            ['20260711T140000Z/20260711T160000Z'],
        )

    @override_settings(TIME_ZONE='America/New_York')
    def test_per_block_classrooms_and_deduplication(self):
        classroom_type = Resource.objects.filter(event=self.timeslots[0]).first().res_type
        week1_a = self._make_event(
            datetime.datetime(2026, 7, 11, 10, 0),
            datetime.datetime(2026, 7, 11, 11, 0),
        )
        week1_b = self._make_event(
            datetime.datetime(2026, 7, 11, 11, 0),
            datetime.datetime(2026, 7, 11, 12, 0),
        )
        week2 = self._make_event(
            datetime.datetime(2026, 7, 18, 10, 0),
            datetime.datetime(2026, 7, 18, 12, 0),
        )
        week3 = self._make_event(
            datetime.datetime(2026, 7, 25, 10, 0),
            datetime.datetime(2026, 7, 25, 12, 0),
        )
        self.section.assign_meeting_times([week1_a, week1_b, week2, week3])

        self.assertTrue(self.section.assignClassRoom(
            Resource.objects.create(name='Room 10-250', event=week1_a, res_type=classroom_type)
        ))
        self.assertTrue(self.section.assignClassRoom(
            Resource.objects.create(name='Room 10-250', event=week1_b, res_type=classroom_type)
        ))
        self.assertTrue(self.section.assignClassRoom(
            Resource.objects.create(name='Room 32-123', event=week2, res_type=classroom_type)
        ))

        results = self.section.google_calendar_urls()
        self.assertEqual(len(results), 3)
        self.assertEqual(self._parse_url(results[0][1])['location'], ['Room 10-250'])
        self.assertEqual(self._parse_url(results[1][1])['location'], ['Room 32-123'])
        self.assertNotIn('location', self._parse_url(results[2][1]))

    @override_settings(TIME_ZONE='America/New_York')
    def test_cancelled_section_hides_google_calendar_link(self):
        event = self._make_event(
            datetime.datetime(2026, 7, 11, 10, 0),
            datetime.datetime(2026, 7, 11, 11, 0),
        )
        self.section.assign_meeting_times([event])
        self.section.status = ClassStatus.CANCELLED
        self.section.save()
        # Keep parent class accepted so the dropdown menu itself is still rendered.
        self.subject.status = ClassStatus.ACCEPTED
        self.subject.save()

        html = self._render_row(can_view_schedule=True)
        self.assertIn(f'Section {self.section.index()} Attendance', html)
        self.assertNotIn('Add to Google Calendar', html)
        self.assertNotIn('www.google.com/calendar/event', html)

    @override_settings(TIME_ZONE='America/New_York')
    def test_render_class_teacher_list_row_invalidates_on_meeting_times_m2m(self):
        cf = render_class_teacher_list_row.cached_function
        kwargs = {
            'cls': self.subject,
            'can_req_cancel': False,
            'survey_results': False,
            'user': self.teachers[0],
            'can_view_schedule': True,
        }
        tpl = Template(
            '{% load class_render_row %}'
            '{% render_class_teacher_list_row cls False False user True %}'
        )
        ctx = Context({'cls': self.subject, 'user': self.teachers[0]})

        initial_html = tpl.render(ctx)
        self.assertNotIn('Add to Google Calendar', initial_html)
        self.assertIsNotNone(cf(**kwargs, cache_only=True))

        event1 = self._make_event(
            datetime.datetime(2026, 7, 11, 10, 0),
            datetime.datetime(2026, 7, 11, 11, 0),
        )
        self.section.meeting_times.add(event1)
        self.assertIsNone(cf(**kwargs, cache_only=True))
        html1 = tpl.render(ctx)
        self.assertIn('dates=20260711T140000Z%2F20260711T150000Z', html1)

        event2 = self._make_event(
            datetime.datetime(2026, 7, 18, 13, 0),
            datetime.datetime(2026, 7, 18, 14, 30),
        )
        self.section.meeting_times.clear()
        self.section.meeting_times.add(event2)
        self.assertIsNone(cf(**kwargs, cache_only=True))
        html2 = tpl.render(ctx)
        self.assertIn('dates=20260718T170000Z%2F20260718T183000Z', html2)
        self.assertNotIn('dates=20260711T140000Z%2F20260711T150000Z', html2)
