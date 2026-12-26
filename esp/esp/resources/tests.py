from datetime import datetime, timedelta

from esp.cal.models import Event, EventType
from esp.program.models import Program
from esp.program.models.class_ import ClassSubject, ClassSection, ClassCategories
from esp.middleware.esperrormiddleware import ESPError_Log
from esp.resources.models import Resource, ResourceType, ResourceRequest, ResourceAssignment, ResourceGroup
from esp.tests.util import CacheFlushTestCase as TestCase

class ResourceTypeTest(TestCase):

    def setUp(self):
        super().setUp()
        now = datetime.now()
        self.event = Event.objects.create(
            name='event', start=now, end=now,
            short_description='', description='',
            event_type=EventType.objects.all()[0],
        )
        self.program = Program.objects.create(grade_min=7, grade_max=12)
        self.subject = ClassSubject.objects.create(
            category=ClassCategories.objects.all()[0],
            grade_min=7, grade_max=12,
            parent_program=self.program,
            class_size_max=30,
            class_info='class',
        )
        self.section = ClassSection.objects.create(parent_class=self.subject)

    def test_cascading_delete_deletes_related_resource_and_request(self):
        """Deleting a ResourceType CASCADEs to related Resource and ResourceRequest."""
        res_type = ResourceType.objects.create(name='res_type', description='')

        resource = Resource.objects.create(name='resource', res_type=res_type, event=self.event)
        resource_request = ResourceRequest.objects.create(
            desired_value='desired_value', res_type=res_type, target=self.section
        )
        resource_id = resource.id
        request_id = resource_request.id
        res_type_id = res_type.id

        res_type.delete()

        self.assertFalse(ResourceType.objects.filter(id=res_type_id).exists())
        self.assertFalse(Resource.objects.filter(id=resource_id).exists())
        self.assertFalse(ResourceRequest.objects.filter(id=request_id).exists())


class FloatingResourceAvailabilityTest(TestCase):

    def setUp(self):
        super(FloatingResourceAvailabilityTest, self).setUp()
        now = datetime.now().replace(minute=0, second=0, microsecond=0)
        event_type = EventType.objects.all()[0]
        self.program = Program.objects.create(grade_min=7, grade_max=12)

        # Create two consecutive timeslots
        self.timeslot1 = Event.objects.create(
            name='Slot 1', start=now, end=now + timedelta(hours=1),
            short_description='', description='',
            event_type=event_type, program=self.program,
        )
        self.timeslot2 = Event.objects.create(
            name='Slot 2', start=now + timedelta(hours=1), end=now + timedelta(hours=2),
            short_description='', description='',
            event_type=event_type, program=self.program,
        )

        self.res_type = ResourceType.objects.create(name='Projector', description='')
        self.subject = ClassSubject.objects.create(
            category=ClassCategories.objects.all()[0],
            grade_min=7, grade_max=12,
            parent_program=self.program,
            class_size_max=30,
            class_info='class',
        )
        self.section = ClassSection.objects.create(parent_class=self.subject)

        # Create floating resource copies for each timeslot
        self.res_ts1 = Resource.objects.create(
            name='Projector #1', res_type=self.res_type, event=self.timeslot1,
        )
        self.res_ts2 = Resource.objects.create(
            name='Projector #1', res_type=self.res_type, event=self.timeslot2,
        )

    def test_available_when_no_prior_assignment(self):
        """Resource is available when it has no assignment in any timeslot."""
        available = self.program.getAvailableResources(self.timeslot2)
        available_names = [r.name for r in available]
        self.assertIn('Projector #1', available_names)

    def test_available_when_prior_assignment_returned(self):
        """Resource is available when prior assignment is marked returned."""
        ResourceAssignment.objects.create(
            resource=self.res_ts1, target=self.section, returned=True,
        )
        available = self.program.getAvailableResources(self.timeslot2)
        available_names = [r.name for r in available]
        self.assertIn('Projector #1', available_names)

    def test_unavailable_when_prior_assignment_not_returned(self):
        """Resource is NOT available when prior assignment is not returned."""
        ResourceAssignment.objects.create(
            resource=self.res_ts1, target=self.section, returned=False,
        )
        available = self.program.getAvailableResources(self.timeslot2)
        available_names = [r.name for r in available]
        self.assertNotIn('Projector #1', available_names)

    def test_current_timeslot_taken_still_unavailable(self):
        """Resource with assignment in current timeslot is unavailable."""
        ResourceAssignment.objects.create(
            resource=self.res_ts2, target=self.section,
        )
        available = self.program.getAvailableResources(self.timeslot2)
        available_names = [r.name for r in available]
        self.assertNotIn('Projector #1', available_names)

    def test_has_unreturned_prior_assignment(self):
        """Test the per-resource helper method."""
        ra = ResourceAssignment.objects.create(
            resource=self.res_ts1, target=self.section, returned=False,
        )
        self.assertTrue(self.res_ts2.has_unreturned_prior_assignment(self.timeslot2))
        ra.returned = True
        ra.save()
        self.assertFalse(self.res_ts2.has_unreturned_prior_assignment(self.timeslot2))

    def test_assign_to_section_blocks_unreturned_floating(self):
        """assign_to_section raises when floating resource has unreturned prior
        assignment belonging to a different section."""
        other_subject = ClassSubject.objects.create(
            category=ClassCategories.objects.all()[0],
            grade_min=7, grade_max=12,
            parent_program=self.program,
            class_size_max=30,
            class_info='other class',
        )
        other_section = ClassSection.objects.create(parent_class=other_subject)
        ResourceAssignment.objects.create(
            resource=self.res_ts1, target=self.section, returned=False,
        )
        with self.assertRaises(ESPError_Log):
            self.res_ts2.assign_to_section(other_section)

    def test_assign_to_section_allows_classroom(self):
        """assign_to_section does NOT block classrooms even with returned=False."""
        classroom_type = ResourceType.get_or_create('Classroom')
        room_ts1 = Resource.objects.create(
            name='Room 101', res_type=classroom_type, event=self.timeslot1,
            is_unique=True, num_students=30,
        )
        room_ts2 = Resource.objects.create(
            name='Room 101', res_type=classroom_type, event=self.timeslot2,
            is_unique=True, num_students=30,
        )
        ResourceAssignment.objects.create(
            resource=room_ts1, target=self.section, returned=False,
        )
        # Should NOT raise — classrooms are excluded from the guard
        ra = room_ts2.assign_to_section(self.section)
        self.assertIsNotNone(ra)

    def test_assign_to_section_skips_guard_when_check_constraint_false(self):
        """assign_to_section skips unreturned check when check_constraint=False."""
        ResourceAssignment.objects.create(
            resource=self.res_ts1, target=self.section, returned=False,
        )
        # Should NOT raise — check_constraint=False bypasses the guard
        ra = self.res_ts2.assign_to_section(self.section, check_constraint=False)
        self.assertIsNotNone(ra)

    def test_multi_timeslot_assign_does_not_self_block(self):
        """Assigning a resource to the same section across consecutive timeslots
        should not self-block (the prior unreturned assignment belongs to the
        same section being assigned)."""
        # Assign resource to section in timeslot1 — creates returned=False
        ra1 = self.res_ts1.assign_to_section(self.section)
        self.assertIsNotNone(ra1)
        self.assertFalse(ra1.returned)
        # Assign same resource to same section in timeslot2 — should NOT raise
        ra2 = self.res_ts2.assign_to_section(self.section)
        self.assertIsNotNone(ra2)

    def test_multi_timeslot_still_blocks_different_section(self):
        """A resource assigned to section A in timeslot1 (unreturned) should
        still block assignment to a DIFFERENT section B in timeslot2."""
        other_subject = ClassSubject.objects.create(
            category=ClassCategories.objects.all()[0],
            grade_min=7, grade_max=12,
            parent_program=self.program,
            class_size_max=30,
            class_info='other class',
        )
        other_section = ClassSection.objects.create(parent_class=other_subject)
        # Assign to section in timeslot1
        self.res_ts1.assign_to_section(self.section)
        # Assign to different section in timeslot2 — should raise
        with self.assertRaises(ESPError_Log):
            self.res_ts2.assign_to_section(other_section)

    def test_is_unique_survives_resave(self):
        """is_unique must not be flipped by an unrelated later save (issue #5976)."""
        rt = ResourceType.get_or_create('Projector')
        r = Resource.objects.create(
            name='proj-resave', res_type=rt, event=self.timeslot1)
        # Standalone resource: gets its own group and is marked unique.
        self.assertTrue(r.is_unique)
        group_id = r.res_group_id

        # An unrelated edit must not change is_unique or the group.
        r.name = 'proj-resave-renamed'
        r.save()
        self.assertTrue(r.is_unique,
                        "is_unique was cleared by an unrelated re-save")
        self.assertEqual(r.res_group_id, group_id)

        # Confirm it persisted, not just the in-memory object.
        self.assertTrue(Resource.objects.get(pk=r.pk).is_unique)

    def test_is_unique_false_for_resource_in_existing_group(self):
        """A resource attached to an existing group stays non-unique across saves."""
        classroom_type = ResourceType.get_or_create('Classroom')
        room = Resource.objects.create(
            name='Room Z', res_type=classroom_type, event=self.timeslot1)
        self.assertTrue(room.is_unique)

        furn_type = ResourceType.get_or_create('Whiteboard')
        furn = Resource(name='wb-z', res_type=furn_type, event=self.timeslot1)
        furn.res_group = room.res_group
        furn.save()
        self.assertFalse(furn.is_unique)

        # A later save must not spuriously flip it.
        furn.name = 'wb-z-renamed'
        furn.save()
        self.assertFalse(furn.is_unique)


class ResourceGroupCommentsTest(TestCase):

    def test_defaults_and_persistence(self):
        group = ResourceGroup.objects.create()
        self.assertEqual(group.student_comments, '')
        self.assertEqual(group.teacher_comments, '')

        group.student_comments = 'Use the side entrance.'
        group.teacher_comments = 'Keybox code: 1234'
        group.save()

        reloaded = ResourceGroup.objects.get(pk=group.pk)
        self.assertEqual(reloaded.student_comments, 'Use the side entrance.')
        self.assertEqual(reloaded.teacher_comments, 'Keybox code: 1234')
