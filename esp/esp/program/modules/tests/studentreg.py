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

from esp.program.models import (
    ClassCategories,
    ClassSubject,
    FinancialAidRequest,
    ProgramModule,
    RegistrationType,
    SplashInfo,
    StudentRegistration,
)
from esp.accounting.models import FinancialAidGrant, LineItemType, LineItemOptions, Transfer
from esp.users.models import Permission

from esp.program.modules.base import ProgramModuleObj
from esp.program.tests import ProgramFrameworkTest
from esp.accounting.controllers import ProgramAccountingController, IndividualAccountingController
from esp.tagdict.models import Tag
from esp.program.controllers.studentclassregmodule import RegistrationTypeController
from esp.users.models import ESPUser, GradeChangeRequest

from decimal import Decimal
from html.parser import HTMLParser
import json
import random
import re


class _CatalogDivParser(HTMLParser):
    """Tracks <div> nesting in a catalog HTML fragment or full document."""

    def __init__(self):
        super().__init__()
        self.depth = 0
        self.min_depth = 0
        self.stack = []
        self.total_cat_wrappers = 0
        self.closed_cat_wrappers = 0
        self.nested_cat_wrappers = 0
        self.cat_wrappers_in_catalog = 0
        self.catalog_found = False
        self.catalog_closed = False
        self.catalog_depth = 0
        self.in_catalog = False

    def handle_starttag(self, tag, attrs):
        if tag != 'div':
            return
        attrs_dict = dict(attrs)
        classes = attrs_dict.get('class', '').split()
        self.depth += 1

        if attrs_dict.get('id') == 'catalog':
            self.catalog_found = True
            self.in_catalog = True
            self.catalog_depth = 1
        elif self.in_catalog:
            self.catalog_depth += 1

        if 'cat_wrapper' in classes:
            if any('cat_wrapper' in item.get('class', '').split() for item in self.stack):
                self.nested_cat_wrappers += 1
            self.total_cat_wrappers += 1
            if self.in_catalog:
                self.cat_wrappers_in_catalog += 1

        self.stack.append(attrs_dict)

    def handle_endtag(self, tag):
        if tag != 'div':
            return
        self.depth -= 1
        if self.depth < self.min_depth:
            self.min_depth = self.depth
        popped = self.stack.pop() if self.stack else None
        if popped and 'cat_wrapper' in popped.get('class', '').split():
            self.closed_cat_wrappers += 1

        if self.in_catalog:
            self.catalog_depth -= 1
            if self.catalog_depth == 0:
                self.in_catalog = False
                self.catalog_closed = True

class StudentRegTest(ProgramFrameworkTest):
    def setUp(self, *args, **kwargs):
        from esp.program.modules.base import ProgramModule

        # Set up the program -- we want to be sure of these parameters
        kwargs.update( {
            'num_timeslots': 3, 'timeslot_length': 50, 'timeslot_gap': 10,
            'num_teachers': 6, 'classes_per_teacher': 1, 'sections_per_class': 2,
            'num_rooms': 6, 'sibling_discount': 20,
            } )
        super().setUp(*args, **kwargs)

        self.add_student_profiles()
        self.schedule_randomly()

        #   Make all modules non-required for now, so we don't have to be shown required pages
        for pmo in self.program.getModules():
            pmo.__class__ = ProgramModuleObj
            pmo.required = False
            pmo.save()

        # Get and remember the instance of StudentClassRegModule
        pm = ProgramModule.objects.get(handler='StudentClassRegModule')
        self.moduleobj = ProgramModuleObj.getFromProgModule(self.program, pm)
        self.moduleobj.user = self.students[0]

    def get_template_names(self, response):
        return [x.name for x in response.templates]

    def expect_template(self, response, template):
        self.assertTrue(template in self.get_template_names(response), f'Wrong template for profile: got {self.get_template_names(response)}, expected {template}')

    def test_confirm(self):
        program = self.program

        #   Pick a student and log in
        student = random.choice(self.students)
        self.assertTrue( self.client.login( username=student.username, password='password' ), "Couldn't log in as student %s" % student.username )

        #   Sign up for a class directly
        sec = random.choice(program.sections())
        sec.preregister_student(student)

        #   Get the receipt and check that the class appears on it with title and time
        response = self.client.get('/learn/%s/confirmreg' % self.program.getUrlBase())
        self.assertContains(response, sec.title(), status_code=200)
        for ts in sec.meeting_times.all():
            self.assertContains(response, ts.short_description, status_code=200)

    def test_cancelreg_dereg_scoped_to_program(self):
        """Cancelling with cancel_button_dereg=True only drops sections in that program (#6328)."""
        from esp.program.models import Program, ClassSubject, ClassSection
        from esp.program.modules.program_settings import StudentClassRegModuleInfo

        student = self.students[0]
        self.assertTrue(self.client.login(username=student.username, password='password'))

        sec_a = self.program.sections()[0]
        sec_a.preregister_student(student)

        other_program = Program.objects.create(
            url='OtherProg/2026',
            name='Other Prog',
            grade_min=self.program.grade_min,
            grade_max=self.program.grade_max,
        )
        StudentClassRegModuleInfo.objects.create(program=other_program)
        other_subj = ClassSubject.objects.create(
            parent_program=other_program,
            title='Other Program Class',
            category=self.program.classes()[0].category,
            class_info='Class in another program',
            grade_min=other_program.grade_min,
            grade_max=other_program.grade_max,
            class_size_max=20,
            status=10,
        )
        other_sec = ClassSection.objects.create(
            parent_class=other_subj,
            status=10,
            max_class_capacity=20,
        )
        other_sec.preregister_student(student, overridefull=True)
        self.assertEqual(list(student.getSections(program=other_program)), [other_sec])

        scrmi = self.program.studentclassregmoduleinfo
        scrmi.cancel_button_dereg = True
        scrmi.save()

        response = self.client.get('/learn/%s/cancelreg' % self.program.getUrlBase())
        self.assertIn(response.status_code, (200, 302))

        self.assertFalse(student.getSections(program=self.program).exists())
        self.assertEqual(list(student.getSections(program=other_program)), [other_sec])

    def test_mainpage_no_raw_template_comments(self):
        """Template comments must not leak into the rendered main page (#6067)."""
        student = random.choice(self.students)
        self.assertTrue( self.client.login( username=student.username, password='password' ), "Couldn't log in as student %s" % student.username )

        response = self.client.get('/learn/%s/studentreg' % self.program.getUrlBase())
        self.assertContains(response, 'id="paper-schedule-optout"', status_code=200)
        self.assertNotContains(response, '{#')

    def test_catalog(self):

        def verify_catalog_correctness():
            response = self.client.get('/learn/%s/catalog' % program.getUrlBase())
            for cls in self.program.classes():
                #   Find the portion of the catalog corresponding to this class
                pattern = r"""<div id="class_%d" class=".*?show_class" data-difficulty=".*" data-duration=".+" data-is-closed=".+">.*?</div>\s*?</div>\s*?</div>""" % cls.id
                cls_fragment = re.search(pattern, response.content.decode('UTF-8'), re.DOTALL).group(0)

                pat2 = r"""<div.*?class="class_title">(?P<title>.*?)</div>.*?<div class="class_content">(?P<description>.*?)</div>.*?<strong>Enrollment</strong>(?P<enrollment>.*?)</div>"""
                cls_info = re.search(pat2, cls_fragment, re.DOTALL).groupdict(0)

                #   Check title
                title = cls_info['title'].strip()
                expected_title = f'{cls.emailcode()}: {cls.title}'
                self.assertTrue(title == expected_title, f'Incorrect class title in catalog: got "{title}", expected "{expected_title}"')

                #   Check description
                description = cls_info['description'].replace('<br />', '').strip()
                self.assertTrue(description == cls.class_info.strip(), f'Incorrect class description in catalog: got "{description}", expected "{cls.class_info.strip()}"')

                #   Check enrollments
                enrollments = [x.replace('<br />', '').strip() for x in cls_info['enrollment'].split('Section')[1:]]
                class_sections = cls.sections.order_by('id')
                self.assertTrue(len(enrollments) == len(list(class_sections)),
                                f'Recovered {len(enrollments)} enrollments from catalog but expecting {len(list(class_sections))}. Listed below\n\tRecovered: {enrollments}\n\tExpecting: {list(class_sections)}')
                for sec in class_sections:
                    i = sec.index() - 1
                    expected_str = f'{sec.index()}: {sec.num_students()} (max {sec.capacity})'
                    self.assertTrue(enrollments[i] == expected_str, f'Incorrect enrollment for {sec.emailcode()} in catalog: got "{enrollments[i]}", expected "{expected_str}"')

        program = self.program

        #   Get the catalog and check that everything is OK
        verify_catalog_correctness()

        #   Change a class title and check
        cls = random.choice(program.classes())
        cls.title = 'New %s' % cls.title
        cls.save()
        verify_catalog_correctness()

        #   Change a class description and check
        cls2 = random.choice(program.classes())
        cls2.class_info = 'New %s' % cls2.class_info
        cls2.save()
        verify_catalog_correctness()

        #   Register a student for a class and check
        sec = random.choice(program.sections())
        student = random.choice(self.students)
        sec.preregister_student(student)
        verify_catalog_correctness()

    def test_separate_catalog(self):
        from esp.tagdict.models import Tag
        from esp.program.models import ClassSubject

        # Enable separate catalog pages
        Tag.setTag('separate_catalog_pages', target=self.program, value='True')

        # Get a category ID from existing classes
        classes = ClassSubject.objects.catalog(self.program)
        self.assertTrue(len(classes) > 0, "No classes found to test catalog")
        cat = classes[0].category
        cat_id = cat.id
        cat_name = cat.category

        # Test main catalog page (should only show categories, no classes)
        response = self.client.get('/learn/%s/catalog' % self.program.getUrlBase())
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Jump to Categories')
        self.assertContains(response, '/learn/%s/catalog/%s' % (self.program.getUrlBase(), cat_id))

        # Test specific category page
        response = self.client.get('/learn/%s/catalog/%s' % (self.program.getUrlBase(), cat_id))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Back to Category List')
        self.assertContains(response, cat_name)

        # Disable the tag and ensure original behavior
        Tag.setTag('separate_catalog_pages', target=self.program, value='False')
        response = self.client.get('/learn/%s/catalog' % self.program.getUrlBase())
        self.assertContains(response, 'Jump to Categories')
        # Anchor links instead of URL links
        self.assertContains(response, '#cat%s' % cat_id)

    def test_separate_catalog_main_page_no_class_content(self):
        """When separate_catalog_pages is enabled, the main catalog page should
        not render individual class descriptions — only category links."""
        from esp.tagdict.models import Tag
        from esp.program.models import ClassSubject

        Tag.setTag('separate_catalog_pages', target=self.program, value='True')

        classes = ClassSubject.objects.catalog(self.program)
        self.assertTrue(len(classes) > 0)

        response = self.client.get('/learn/%s/catalog' % self.program.getUrlBase())
        self.assertEqual(response.status_code, 200)

        content = response.content.decode('UTF-8')
        # Individual class divs should NOT appear on the main page
        for cls in classes:
            self.assertNotIn('class_%d' % cls.id, content,
                "Class %s should not appear on the main catalog page when separate_catalog_pages is enabled" % cls.emailcode())

    def test_separate_catalog_category_shows_only_matching_classes(self):
        """A category page should only show classes belonging to that category."""
        from esp.tagdict.models import Tag
        from esp.program.models import ClassSubject

        Tag.setTag('separate_catalog_pages', target=self.program, value='True')

        classes = ClassSubject.objects.catalog(self.program)
        self.assertTrue(len(classes) > 0)

        # Build a mapping of category_id -> class ids
        cat_classes = {}
        for cls in classes:
            cat_classes.setdefault(cls.category_id, []).append(cls.id)

        # Only test if we have at least one category with classes
        for cat_id, class_ids in cat_classes.items():
            response = self.client.get('/learn/%s/catalog/%s' % (self.program.getUrlBase(), cat_id))
            self.assertEqual(response.status_code, 200)
            content = response.content.decode('UTF-8')

            # Classes in this category should be present
            for cid in class_ids:
                self.assertIn('class_%d' % cid, content,
                    "Class id=%d should appear on category %d page" % (cid, cat_id))

            # Classes from OTHER categories should NOT be present
            for other_cat_id, other_ids in cat_classes.items():
                if other_cat_id == cat_id:
                    continue
                for cid in other_ids:
                    self.assertNotIn('class_%d' % cid, content,
                        "Class id=%d (category %d) should not appear on category %d page" % (cid, other_cat_id, cat_id))

    def test_separate_catalog_invalid_category_id(self):
        """A non-numeric extra parameter should yield an empty class list (no crash)."""
        from esp.tagdict.models import Tag

        Tag.setTag('separate_catalog_pages', target=self.program, value='True')

        response = self.client.get('/learn/%s/catalog/not-a-number' % self.program.getUrlBase())
        self.assertEqual(response.status_code, 200)
        # Should still render the page without error
        content = response.content.decode('UTF-8')
        #   class_<id> marks a listed class; class_search in the admin toolbar doesn't count
        self.assertNotRegex(content, r'class_\d+',
            "No classes should appear for an invalid category id")

    def test_separate_catalog_nonexistent_category_id(self):
        """A numeric category id that doesn't match any category should show no classes."""
        from esp.tagdict.models import Tag

        Tag.setTag('separate_catalog_pages', target=self.program, value='True')

        response = self.client.get('/learn/%s/catalog/999999' % self.program.getUrlBase())
        self.assertEqual(response.status_code, 200)
        content = response.content.decode('UTF-8')
        #   class_<id> marks a listed class; class_search in the admin toolbar doesn't count
        self.assertNotRegex(content, r'class_\d+',
            "No classes should appear for a non-existent category id")

    def test_separate_catalog_back_link(self):
        """The category page should contain a link back to the main catalog."""
        from esp.tagdict.models import Tag
        from esp.program.models import ClassSubject

        Tag.setTag('separate_catalog_pages', target=self.program, value='True')

        classes = ClassSubject.objects.catalog(self.program)
        self.assertTrue(len(classes) > 0)
        cat_id = classes[0].category_id

        response = self.client.get('/learn/%s/catalog/%s' % (self.program.getUrlBase(), cat_id))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '/learn/%s/catalog' % self.program.getUrlBase(),
            msg_prefix="Category page should contain a back-link to the main catalog")
        self.assertContains(response, 'Back to Category List')

    def test_separate_catalog_disabled_shows_all_classes(self):
        """When the tag is disabled (or absent), the catalog should render all classes
        with anchor-based category navigation."""
        from esp.tagdict.models import Tag
        from esp.program.models import ClassSubject

        # Ensure the tag is explicitly disabled
        Tag.setTag('separate_catalog_pages', target=self.program, value='False')

        classes = ClassSubject.objects.catalog(self.program)
        self.assertTrue(len(classes) > 0)

        response = self.client.get('/learn/%s/catalog' % self.program.getUrlBase())
        self.assertEqual(response.status_code, 200)
        content = response.content.decode('UTF-8')

        # All classes should appear on the single catalog page
        for cls in classes:
            self.assertIn('class_%d' % cls.id, content,
                "Class %s should appear on the catalog when separate_catalog_pages is disabled" % cls.emailcode())

        # Category links should be anchors, not separate-page URLs
        seen_categories = set()
        for cls in classes:
            if cls.category_id not in seen_categories:
                seen_categories.add(cls.category_id)
                self.assertContains(response, '#cat%s' % cls.category_id)
                self.assertNotContains(response, '/learn/%s/catalog/%s' % (self.program.getUrlBase(), cls.category_id))

    def test_separate_catalog_context_variables(self):
        """Verify that the template context contains the expected variables
        for separate catalog mode."""
        from esp.tagdict.models import Tag
        from esp.program.models import ClassSubject

        Tag.setTag('separate_catalog_pages', target=self.program, value='True')

        classes = ClassSubject.objects.catalog(self.program)
        self.assertTrue(len(classes) > 0)
        cat_id = classes[0].category_id

        # Main catalog page: separate_catalog=True, selected_category=None
        response = self.client.get('/learn/%s/catalog' % self.program.getUrlBase())
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['separate_catalog'],
            "Context should have separate_catalog=True")
        self.assertIsNone(response.context['selected_category'],
            "Context should have selected_category=None on main page")
        self.assertIn('categories', response.context)
        self.assertTrue(len(response.context['categories']) > 0,
            "Context should contain at least one category")

        # Category-specific page: separate_catalog=True, selected_category set
        response = self.client.get('/learn/%s/catalog/%s' % (self.program.getUrlBase(), cat_id))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['separate_catalog'])
        self.assertIsNotNone(response.context['selected_category'],
            "Context should have selected_category set on a category page")
        self.assertEqual(response.context['selected_category']['id'], cat_id)

    def _assert_catalog_divs_balanced(self, response, expected_wrappers):
        class_descs = response.context['class_descs']
        self.assertFalse(
            class_descs.lstrip().startswith('</div>'),
            "class_descs must not begin with a stray </div>",
        )

        frag_parser = _CatalogDivParser()
        frag_parser.feed(class_descs)
        frag_parser.close()
        self.assertEqual(frag_parser.min_depth, 0, "class_descs <div> depth went negative")
        self.assertEqual(frag_parser.depth, 0, "class_descs has unclosed <div> tags")
        self.assertEqual(frag_parser.total_cat_wrappers, expected_wrappers)
        self.assertEqual(frag_parser.closed_cat_wrappers, expected_wrappers)
        self.assertEqual(frag_parser.nested_cat_wrappers, 0)

        doc_parser = _CatalogDivParser()
        doc_parser.feed(response.content.decode('utf-8'))
        doc_parser.close()
        self.assertTrue(doc_parser.catalog_found, "Full catalog HTML missing #catalog")
        self.assertTrue(doc_parser.catalog_closed, "#catalog was not properly closed")
        self.assertFalse(doc_parser.in_catalog, "#catalog remained open at EOF")
        self.assertEqual(doc_parser.total_cat_wrappers, expected_wrappers)
        self.assertEqual(doc_parser.cat_wrappers_in_catalog, expected_wrappers)
        self.assertEqual(doc_parser.closed_cat_wrappers, expected_wrappers)
        self.assertEqual(doc_parser.nested_cat_wrappers, 0)

    def test_catalog_cat_wrapper_multiple_categories(self):
        """Catalog with multiple categories emits balanced .cat_wrapper divs inside #catalog."""
        extra_cat, _ = ClassCategories.objects.get_or_create(
            category='Category Extra', symbol='Z',
        )
        self.program.class_categories.add(extra_cat)
        extra_cls = ClassSubject.objects.create(
            title='Extra Category Class',
            category=extra_cat,
            parent_program=self.program,
            grade_min=7,
            grade_max=12,
            class_size_max=20,
            class_info='Extra class description',
        )
        extra_cls.makeTeacher(self.teachers[0])
        sec = extra_cls.add_section(duration=1.0)
        sec.meeting_times.add(self.timeslots[0])
        extra_cls.accept()

        classes = ClassSubject.objects.catalog(self.program)
        expected_categories = len({cls.category_id for cls in classes})
        self.assertGreaterEqual(expected_categories, 3)

        response = self.client.get('/learn/%s/catalog' % self.program.getUrlBase())
        self.assertEqual(response.status_code, 200)
        self._assert_catalog_divs_balanced(response, expected_categories)

    def test_catalog_cat_wrapper_single_category(self):
        """Catalog with a single category opens and closes one .cat_wrapper."""
        only_cat = self.categories[0]
        ClassSubject.objects.filter(parent_program=self.program).exclude(category=only_cat).delete()

        classes = ClassSubject.objects.catalog(self.program)
        self.assertGreater(len(classes), 0)
        self.assertEqual({cls.category_id for cls in classes}, {only_cat.id})

        response = self.client.get('/learn/%s/catalog' % self.program.getUrlBase())
        self.assertEqual(response.status_code, 200)
        self._assert_catalog_divs_balanced(response, 1)

    def test_catalog_cat_wrapper_empty_catalog(self):
        """Empty catalog emits empty class_descs and no .cat_wrapper or stray </div>."""
        ClassSubject.objects.filter(parent_program=self.program).delete()

        response = self.client.get('/learn/%s/catalog' % self.program.getUrlBase())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['class_descs'], '')
        self._assert_catalog_divs_balanced(response, 0)

    def test_catalog_cat_wrapper_non_category_sort(self):
        """Non-category catalog sorting emits classes without .cat_wrapper or stray </div>."""
        Tag.setTag('catalog_sort_fields', target=self.program, value='title')

        classes = ClassSubject.objects.catalog(self.program)
        self.assertGreater(len(classes), 0)

        response = self.client.get('/learn/%s/catalog' % self.program.getUrlBase())
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.context['categories'])
        self._assert_catalog_divs_balanced(response, 0)
        for cls in classes:
            self.assertIn('class_%d' % cls.id, response.context['class_descs'])

    def test_separate_catalog_balanced_divs(self):
        """Separate catalog mode produces balanced <div> tags on index and category pages."""
        Tag.setTag('separate_catalog_pages', target=self.program, value='True')
        classes = ClassSubject.objects.catalog(self.program)
        self.assertGreater(len(classes), 0)
        cat_id = classes[0].category_id

        index_resp = self.client.get('/learn/%s/catalog' % self.program.getUrlBase())
        self.assertEqual(index_resp.status_code, 200)
        self.assertEqual(index_resp.context['class_descs'], '')
        self._assert_catalog_divs_balanced(index_resp, 0)

        cat_resp = self.client.get('/learn/%s/catalog/%s' % (self.program.getUrlBase(), cat_id))
        self.assertEqual(cat_resp.status_code, 200)
        self._assert_catalog_divs_balanced(cat_resp, 1)

    def test_profile(self):

        #   Login as a student and ensure we can submit the profile
        student = random.choice(self.students)
        self.assertTrue( self.client.login( username=student.username, password='password' ), "Couldn't log in as student %s" % student.username )
        response = self.client.get('/learn/%s/profile' % self.program.getUrlBase())
        self.expect_template(response, 'users/profile.html')

        #   Login as a teacher and ensure we get the right message
        teacher = random.choice(self.teachers)
        self.assertTrue( self.client.login( username=teacher.username, password='password' ), "Couldn't log in as student %s" % teacher.username )
        response = self.client.get('/learn/%s/profile' % self.program.getUrlBase())
        self.expect_template(response, 'errors/program/notastudent.html')

        #   Login as an admin and ensure we get the right message
        admin = random.choice(self.admins)
        self.assertTrue( self.client.login( username=admin.username, password='password' ), "Couldn't log in as student %s" % admin.username )
        response = self.client.get('/learn/%s/profile' % self.program.getUrlBase())
        self.expect_template(response, 'users/profile.html')

    def test_finaid(self):
        """ Verify that financial aid behaves as specified. """

        program_cost = 25.0

        #   Set the cost of the program
        pac = ProgramAccountingController(self.program)
        pac.clear_all_data()
        pac.setup_accounts()
        pac.setup_lineitemtypes(program_cost)

        #   Choose a random student and sign up for a class
        student = random.choice(self.students)
        iac = IndividualAccountingController(self.program, student)
        sec = random.choice(self.program.sections())
        sec.preregister_student(student)

        #   Check that the student owes the cost of the program
        self.assertEqual(iac.amount_due(), program_cost)

        #   Apply for financial aid
        self.assertTrue( self.client.login( username=student.username, password='password' ), "Couldn't log in as student %s" % student.username )
        response = self.client.get(
                    '/learn/%s/finaid' % self.program.url,
                    **{'wsgi.url_scheme': 'https'})
        self.assertEqual(response.status_code, 200)

        form_settings = {
            'reduced_lunch': '',
            'household_income': '12345',
            'extra_explaination': 'No',
            'student_prepare': '',
        }
        response = self.client.post('/learn/%s/finaid' % self.program.getUrlBase(), form_settings)
        self.assertEqual(response.status_code, 302)
        self.assertIn('/learn/%s/studentreg' % self.program.url, response['Location'])

        #   Check that the student still owes the cost of the program
        self.assertEqual(iac.amount_due(), program_cost)

        #   Have an admin approve the financial aid app and check a few different cases:
        request = FinancialAidRequest.objects.get(user=student, program=self.program)

        #   - 100 percent
        (fg, created) = FinancialAidGrant.objects.get_or_create(request=request, percent=100)
        self.assertEqual(iac.amount_due(), 0.0)

        #   - absolute discount amount
        fg.percent = None
        fg.amount_max_dec = Decimal('15.0')
        fg.save()
        self.assertEqual(iac.amount_due(), program_cost - 15.0)

        #   - discount percentage
        fg.amount_max_dec = None
        fg.percent = 50
        fg.save()
        self.assertEqual(iac.amount_due(), program_cost / 2)

        #   Check that deleting the financial aid grant restores original program cost
        fg.delete()
        self.assertEqual(iac.amount_due(), program_cost)

        #   Check that the 'free/reduced lunch' option on the finaid results in zero amount due
        form_settings = {
            'reduced_lunch': 'checked',
            'household_income': '12345',
            'extra_explaination': 'No',
            'student_prepare': '',
        }
        response = self.client.post('/learn/%s/finaid' % self.program.getUrlBase(), form_settings)
        self.assertEqual(response.status_code, 302)
        self.assertIn('/learn/%s/studentreg' % self.program.url, response['Location'])
        self.assertEqual(iac.amount_due(), 0)

    def test_extracosts(self):
        """ Verify that the "Student Extra Costs" module behaves as specified. """

        program_cost = 25.0

        #   Set up some extra costs options: Item1 (max-qty 1) for $10, Item2 (max-qty 10) for $5, and selectable food
        pac = ProgramAccountingController(self.program)
        pac.clear_all_data()
        pac.setup_accounts()
        pac.setup_lineitemtypes(program_cost, [('Item1', 10, 1), ('Item2', 5, 10)], [('Food', [('Small', 3), ('Large', 7)])])
        LineItemType.objects.filter(text='Food', program=self.program).update(for_finaid=True) # Food should be covered by financial aid
        sd_lit = pac.default_siblingdiscount_lineitemtype() # Get the sibling discount line item type

        #   Choose a random student and check that the extracosts page loads
        student = random.choice(self.students)
        iac = IndividualAccountingController(self.program, student)
        self.assertTrue( self.client.login( username=student.username, password='password' ), "Couldn't log in as student %s" % student.username )
        response = self.client.get('/learn/%s/extracosts' % self.program.url)
        self.assertEqual(response.status_code, 200)

        #   Check that they are being charged the program admission fee
        self.assertEqual(iac.amount_due(), program_cost)

        #   Check that selecting one of the "buy-one" extra items works
        lit1 = LineItemType.objects.get(program=self.program, text='Item1')
        lit2 = LineItemType.objects.get(program=self.program, text='Item2')
        response = self.client.post('/learn/%s/extracosts' % self.program.getUrlBase(), {'%d-cost' % lit1.id: 'checked', '%d-count' % lit2.id: '0', '%d-siblingdiscount' % sd_lit.id: 'False'})
        self.assertEqual(response.status_code, 302)
        self.assertIn('/learn/%s/studentreg' % self.program.url, response['Location'])
        self.assertEqual(iac.amount_due(), program_cost + 10)

        #   Check that selecting one or more than one of the "buy many" extra items works
        response = self.client.post('/learn/%s/extracosts' % self.program.getUrlBase(), {'%d-count' % lit2.id: '1', '%d-siblingdiscount' % sd_lit.id: 'False'})
        self.assertEqual(response.status_code, 302)
        self.assertIn('/learn/%s/studentreg' % self.program.url, response['Location'])
        self.assertEqual(iac.amount_due(), program_cost + 5)

        response = self.client.post('/learn/%s/extracosts' % self.program.getUrlBase(), {'%d-count' % lit2.id: '3', '%d-siblingdiscount' % sd_lit.id: 'False'})
        self.assertEqual(response.status_code, 302)
        self.assertIn('/learn/%s/studentreg' % self.program.url, response['Location'])
        self.assertEqual(iac.amount_due(), program_cost + 15)

        #   Check that selecting an option for a "multiple choice" extra item works
        lit3 = LineItemType.objects.get(program=self.program, text='Food')
        lio = [x for x in lit3.options if x[2] == 'Large'][0]
        response = self.client.post('/learn/%s/extracosts' % self.program.getUrlBase(), {'%d-count' % lit2.id: '0', 'multi%d-option' % lit3.id: str(lio[0]), '%d-siblingdiscount' % sd_lit.id: 'False'})
        self.assertEqual(response.status_code, 302)
        self.assertIn('/learn/%s/studentreg' % self.program.url, response['Location'])
        self.assertEqual(iac.amount_due(), program_cost + 7)

        #   Check that selecting multiple options for a multi-select extra item works (including custom amount)
        lit4 = LineItemType.objects.create(
            program=self.program,
            text='Workshops',
            required=False,
            max_quantity=1,
            amount_dec=Decimal('0.00'),
            selection_type='multiple',
            for_finaid=True,
        )
        opt_a = LineItemOptions.objects.create(lineitem_type=lit4, description='AI', amount_dec=Decimal('12.00'), is_custom=False)
        opt_b = LineItemOptions.objects.create(lineitem_type=lit4, description='Robotics', amount_dec=Decimal('8.00'), is_custom=False)
        opt_c = LineItemOptions.objects.create(lineitem_type=lit4, description='Other', amount_dec=None, is_custom=True)

        post_data = {
            '%d-count' % lit2.id: '0',
            'multi%d-option' % lit3.id: str(lio[0]),
            'multi%s-options' % lit4.id: [str(opt_a.id), str(opt_c.id)],
            'multi%s-custom_amount_%s' % (lit4.id, opt_c.id): '5.50',
            '%d-siblingdiscount' % sd_lit.id: 'False',
        }
        response = self.client.post('/learn/%s/extracosts' % self.program.getUrlBase(), post_data)
        self.assertEqual(response.status_code, 302)
        self.assertIn('/learn/%s/studentreg' % self.program.url, response['Location'])
        self.assertEqual(iac.amount_due(), program_cost + 7 + 12 + 5.5)

        #   Ensure that two Transfers exist for the multi-select item (one per selected option)
        workshop_transfers = Transfer.objects.filter(user=student, line_item=lit4).order_by('id')
        self.assertEqual(workshop_transfers.count(), 2)
        self.assertEqual(set(workshop_transfers.values_list('option_id', flat=True)), {opt_a.id, opt_c.id})

        #   Check that the saved selections are restored when the form is reloaded,
        #   including the amount that was entered for the custom option
        response = self.client.get('/learn/%s/extracosts' % self.program.url)
        self.assertEqual(response.status_code, 200)
        forms_by_lineitem = {f['LineItem'].id: f['form'] for f in response.context['forms']}
        workshops_form = forms_by_lineitem[lit4.id]
        self.assertEqual(set(workshops_form.initial['options']), {opt_a.id, opt_c.id})
        self.assertEqual(workshops_form.initial['custom_amount_%d' % opt_c.id], Decimal('5.50'))

        #   Every checkbox needs the data- attributes that extracosts.js reads to keep
        #   the displayed total in sync, and only custom options get an amount input
        option_rows = {str(checkbox.data['value']): (checkbox, amount_field)
                       for checkbox, amount_field in workshops_form.option_rows()}
        self.assertEqual(set(option_rows), {str(opt_a.id), str(opt_b.id), str(opt_c.id)})
        self.assertIsNone(option_rows[str(opt_a.id)][1])
        self.assertIsNotNone(option_rows[str(opt_c.id)][1])
        self.assertIn('data-cost="12.00"', str(option_rows[str(opt_a.id)][0]))
        self.assertIn('data-for_finaid="true"', str(option_rows[str(opt_b.id)][0]))
        self.assertIn('data-is_custom="true"', str(option_rows[str(opt_c.id)][0]))

        #   The same data- attributes are needed by the single-select radio buttons
        self.assertIn('data-cost="7.00"', str(forms_by_lineitem[lit3.id]['option']))

        #   Check that selecting a custom option without entering an amount is an
        #   error, and does not discard the options that were already saved
        post_data = {
            '%d-count' % lit2.id: '0',
            'multi%d-option' % lit3.id: str(lio[0]),
            'multi%d-options' % lit4.id: [str(opt_b.id), str(opt_c.id)],
            'multi%d-custom_amount_%d' % (lit4.id, opt_c.id): '',
            '%d-siblingdiscount' % sd_lit.id: 'False',
        }
        response = self.client.post('/learn/%s/extracosts' % self.program.getUrlBase(), post_data)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['error_custom'])
        self.assertEqual(set(Transfer.objects.filter(user=student, line_item=lit4).values_list('option_id', flat=True)),
                         {opt_a.id, opt_c.id})
        self.assertEqual(iac.amount_due(), program_cost + 7 + 12 + 5.5)

        #   Check that changing the selection replaces the previous options
        post_data['multi%d-options' % lit4.id] = [str(opt_b.id)]
        del post_data['multi%d-custom_amount_%d' % (lit4.id, opt_c.id)]
        response = self.client.post('/learn/%s/extracosts' % self.program.getUrlBase(), post_data)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(list(Transfer.objects.filter(user=student, line_item=lit4).values_list('option_id', flat=True)),
                         [opt_b.id])
        self.assertEqual(iac.amount_due(), program_cost + 7 + 8)

        #   Check that clearing the selection removes all of the options
        del post_data['multi%d-options' % lit4.id]
        response = self.client.post('/learn/%s/extracosts' % self.program.getUrlBase(), post_data)
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Transfer.objects.filter(user=student, line_item=lit4).exists())
        self.assertEqual(iac.amount_due(), program_cost + 7)

        #   Restore the multi-select options for the financial aid checks below
        post_data['multi%d-options' % lit4.id] = [str(opt_a.id), str(opt_c.id)]
        post_data['multi%d-custom_amount_%d' % (lit4.id, opt_c.id)] = '5.50'
        response = self.client.post('/learn/%s/extracosts' % self.program.getUrlBase(), post_data)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(iac.amount_due(), program_cost + 7 + 12 + 5.5)

        #   Check that financial aid applies to the "full" cost including the extra items
        #   (e.g. we are not forcing financial aid students to pay for food)
        request = FinancialAidRequest.objects.create(user=student, program=self.program)
        (fg, created) = FinancialAidGrant.objects.get_or_create(request=request, percent=100)
        self.assertEqual(iac.amount_due(), 0)

        #   Check that financial aid only covers items marked as "for_finaid"
        LineItemType.objects.filter(text='Food', program=self.program).update(for_finaid=False)
        self.assertEqual(iac.amount_due(), 7)

        fg.delete()

        #   Check that removing items on the form removes their cost for the student
        response = self.client.post('/learn/%s/extracosts' % self.program.getUrlBase(), {'%d-count' % lit2.id: '0', '%d-siblingdiscount' % sd_lit.id: 'False'})
        self.assertEqual(response.status_code, 302)
        self.assertIn('/learn/%s/studentreg' % self.program.url, response['Location'])
        self.assertEqual(iac.amount_due(), program_cost)

        #   Check that the sibling discount works
        response = self.client.post('/learn/%s/extracosts' % self.program.getUrlBase(), {'%d-siblingdiscount' % sd_lit.id: 'True', '%d-siblingname' % sd_lit.id: 'Test Name'})
        self.assertEqual(response.status_code, 302)
        self.assertIn('/learn/%s/studentreg' % self.program.url, response['Location'])
        self.assertEqual(iac.amount_due(), program_cost - 20)
        spi = SplashInfo.getForUser(student, self.program)
        self.assertEqual(spi.siblingname, 'Test Name')

    def test_catalog_deadline(self):
        """Test that catalog respects Student/Catalog deadline."""
        from datetime import timedelta
        from django.utils import timezone

        program = self.program
        Permission.objects.filter(permission_type='Student/Catalog', program=program).delete()

        # No deadline configured - catalog should work
        response = self.client.get('/learn/%s/catalog' % program.getUrlBase())
        self.assertEqual(response.status_code, 200)

        # Active deadline - catalog should work
        perm = Permission.objects.create(
            permission_type='Student/Catalog', program=program, user=None,
            start_date=timezone.now() - timedelta(days=1),
            end_date=timezone.now() + timedelta(days=1)
        )
        response = self.client.get('/learn/%s/catalog' % program.getUrlBase())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Cache-Control'], 'public, max-age=120')

        # Expired deadline - should show error
        perm.end_date = timezone.now() - timedelta(hours=1)
        perm.save()
        response = self.client.get('/learn/%s/catalog' % program.getUrlBase())
        self.assertIn('deadline', response.content.decode('utf-8').lower())
        self.assertEqual(response['Cache-Control'], 'no-store')

        # Future deadline (configured but not yet started) - should also be closed
        perm.start_date = timezone.now() + timedelta(hours=1)
        perm.end_date = timezone.now() + timedelta(days=1)
        perm.save()
        response = self.client.get('/learn/%s/catalog' % program.getUrlBase())
        self.assertIn('deadline', response.content.decode('utf-8').lower())
        self.assertEqual(response['Cache-Control'], 'no-store')

    def test_catalog_deadline_admin_bypass(self):
        """Admins can see the catalog while it is closed; students cannot."""
        from datetime import timedelta
        from django.utils import timezone

        program = self.program
        Permission.objects.filter(permission_type='Student/Catalog', program=program).delete()
        Permission.objects.create(
            permission_type='Student/Catalog', program=program, user=None,
            start_date=timezone.now() - timedelta(days=2),
            end_date=timezone.now() - timedelta(hours=1),
        )

        # A student still gets the deadline page
        student = random.choice(self.students)
        self.assertTrue(self.client.login(username=student.username, password='password'))
        response = self.client.get('/learn/%s/catalog' % program.getUrlBase())
        self.assertIn('deadline', response.content.decode('utf-8').lower())
        self.assertEqual(response['Cache-Control'], 'no-store')

        # An admin gets the real catalog, marked no-store so that a shared cache
        # cannot keep it and hand it to students afterwards
        admin = random.choice(self.admins)
        self.assertTrue(self.client.login(username=admin.username, password='password'))
        response = self.client.get('/learn/%s/catalog' % program.getUrlBase())
        self.assertEqual(response.status_code, 200)
        self.expect_template(response, 'program/modules/studentclassregmodule/catalog.html')
        self.assertEqual(response['Cache-Control'], 'no-store')

        response = self.client.get('/learn/%s/catalog_json' % program.getUrlBase())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Cache-Control'], 'no-store')
        self.assertIsInstance(json.loads(response.content), list)

    def test_catalog_difficulty_choices(self):
        """The catalog gets its difficulty filter choices from the tag."""
        Tag.setTag('teacherreg_difficulty_choices', value='[[1, "Easy"], [2, "Hard"]]')
        self.addCleanup(Tag.unSetTag, 'teacherreg_difficulty_choices')
        student = random.choice(self.students)
        self.assertTrue(self.client.login(username=student.username, password='password'))
        response = self.client.get('/learn/%s/catalog' % self.program.getUrlBase())
        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            '<script id="difficulty_choices" type="application/json">'
            '[["1", "Easy"], ["2", "Hard"]]</script>',
            html=False)

    def test_catalog_deadline_is_configurable(self):
        """Admins must be able to create the Student/Catalog deadline."""
        from esp.program.modules.handlers.admincore import NewDeadlineForm

        self.assertIn('Student/Catalog', Permission.PERMISSION_CHOICES_FLAT)
        self.assertIn('Student/Catalog', Permission.deadline_types)

        form = NewDeadlineForm({'deadline_type': 'Student/Catalog', 'role': 'Student'})
        self.assertTrue(form.is_valid(), form.errors)

        Permission(permission_type='Student/Catalog', program=self.program,
                   user=None).full_clean()

    def test_catalog_json_open(self):
        """catalog_json returns 200 with JSON when catalog is open."""
        import json
        from datetime import timedelta
        from django.utils import timezone

        program = self.program
        Permission.objects.filter(permission_type='Student/Catalog', program=program).delete()

        # No deadline at all — should be open
        response = self.client.get('/learn/%s/catalog_json' % program.getUrlBase())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/json')
        self.assertEqual(response['Cache-Control'], 'public, max-age=120')
        data = json.loads(response.content)
        self.assertIsInstance(data, list)

        # Active deadline — should still be open
        Permission.objects.create(
            permission_type='Student/Catalog', program=program, user=None,
            start_date=timezone.now() - timedelta(days=1),
            end_date=timezone.now() + timedelta(days=1),
        )
        response = self.client.get('/learn/%s/catalog_json' % program.getUrlBase())
        self.assertEqual(response.status_code, 200)
        data = json.loads(response.content)
        self.assertIsInstance(data, list)

    def test_catalog_json_closed(self):
        """catalog_json returns 403 with no-store cache header when catalog is closed."""
        from datetime import timedelta
        from django.utils import timezone

        program = self.program
        Permission.objects.filter(permission_type='Student/Catalog', program=program).delete()

        # Expired deadline — catalog should be closed
        Permission.objects.create(
            permission_type='Student/Catalog', program=program, user=None,
            start_date=timezone.now() - timedelta(days=2),
            end_date=timezone.now() - timedelta(hours=1),
        )
        response = self.client.get('/learn/%s/catalog_json' % program.getUrlBase())
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response['Cache-Control'], 'no-store')

    def test_catalog_pdf_closed(self):
        """catalog_pdf returns deadline page with no-store cache header when catalog is closed."""
        from datetime import timedelta
        from django.utils import timezone

        program = self.program
        Permission.objects.filter(permission_type='Student/Catalog', program=program).delete()

        Permission.objects.create(
            permission_type='Student/Catalog', program=program, user=None,
            start_date=timezone.now() - timedelta(days=2),
            end_date=timezone.now() - timedelta(hours=1),
        )
        response = self.client.get('/learn/%s/catalog_pdf' % program.getUrlBase())
        self.assertIn('deadline', response.content.decode('utf-8').lower())
        self.assertEqual(response['Cache-Control'], 'no-store')

    def test_catalog_pdf_open_for_non_admins(self):
        """catalog_pdf serves the PDF to logged-out users and students, ignoring the admin catalog's options."""
        from unittest.mock import patch
        from django.http import HttpResponse

        from esp.program.class_status import ClassStatus

        program = self.program
        Permission.objects.filter(permission_type='Student/Catalog', program=program).delete()
        url = '/learn/%s/catalog_pdf' % program.getUrlBase()
        scheduled = [cls for cls in program.classes() if cls.sections.filter(meeting_times__isnull=False).exists()]
        hidden = scheduled[0]
        hidden.status = ClassStatus.HIDDEN
        hidden.save()
        with patch('esp.program.modules.handlers.programprintables.render_to_latex',
                   return_value=HttpResponse(b'%PDF-1.5', content_type='application/pdf')) as render:
            for username in (None, self.students[0].username):
                with self.subTest(username=username):
                    self.client.logout()
                    if username:
                        self.client.login(username=username, password='password')
                    response = self.client.get(url, {'sort_name_list': 'no_such_field', 'clsids': '0'})
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response['Content-Type'], 'application/pdf')
                    self.assertEqual(response['Cache-Control'], 'public, max-age=120')
                    template, context, file_type = render.call_args.args
                    self.assertEqual(file_type, 'pdf')
                    # Query-string options are for the admin coursecatalog view only
                    self.assertTrue(context['classes'])
                    # Like the web catalog, the public PDF leaves out hidden classes
                    self.assertNotIn(hidden, context['classes'])
                    self.assertTrue(all(cls.status == ClassStatus.ACCEPTED for cls in context['classes']))

    def test_catalog_pdf_handles_catalog_sort_fields_tag(self):
        """catalog_pdf works for every documented catalog_sort_fields value, including ones only the web catalog sorts by."""
        from unittest.mock import patch
        from django.http import HttpResponse
        from esp.tagdict.models import Tag

        program = self.program
        Permission.objects.filter(permission_type='Student/Catalog', program=program).delete()
        url = '/learn/%s/catalog_pdf' % program.getUrlBase()
        expected_template = {'earliest_start': 'catalog_timeblock.tex', '-earliest_start': 'catalog_category.tex',
                             '_num_students': 'catalog_category.tex', 'category__symbol, id': 'catalog_category.tex',
                             'sections__meeting_times__start, id': 'catalog_timeblock.tex',
                             'timeblock': 'catalog_timeblock.tex', 'no_such_field': 'catalog_category.tex',
                             'category__no_such_field': 'catalog_category.tex'}
        with patch('esp.program.modules.handlers.programprintables.render_to_latex',
                   return_value=HttpResponse(b'%PDF-1.5', content_type='application/pdf')) as render:
            for value, template in expected_template.items():
                with self.subTest(catalog_sort_fields=value):
                    render.reset_mock()
                    Tag.setTag('catalog_sort_fields', program, value)
                    response = self.client.get(url)
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(render.call_count, 1)
                    self.assertTrue(render.call_args.args[0].endswith(template))

    def test_catalog_sort_fields(self):
        from esp.program.modules.handlers.programprintables import ProgramPrintables
        self.assertEqual(ProgramPrintables.catalog_sort_fields(['earliest_start', ' id']), ['earliest_start', 'id'])
        self.assertEqual(ProgramPrintables.catalog_sort_fields(['-sections__meeting_times__start']), ['-earliest_start'])
        self.assertEqual(ProgramPrintables.catalog_sort_fields(['timeblock', '-_num_students']), ['earliest_start'])
        self.assertEqual(ProgramPrintables.catalog_sort_fields(['_num_students', 'media_count', '']), ['category'])

    def test_catalog_pdf_sorts_by_earliest_start(self):
        """A later earliest_start field orders the PDF catalog's classes by their sections' start times."""
        from unittest.mock import patch
        from django.http import HttpResponse
        from esp.tagdict.models import Tag

        program = self.program
        Permission.objects.filter(permission_type='Student/Catalog', program=program).delete()
        # Random scheduling can give every class the same earliest start
        timeslots = list(program.getTimeSlots())
        for i, cls in enumerate(program.classes()):
            for sec, ts in zip(cls.get_sections(), timeslots[i % 2:]):
                sec.meeting_times.set([ts])
        Tag.setTag('catalog_sort_fields', program, 'parent_program, -earliest_start')
        with patch('esp.program.modules.handlers.programprintables.render_to_latex',
                   return_value=HttpResponse(b'%PDF-1.5', content_type='application/pdf')) as render:
            response = self.client.get('/learn/%s/catalog_pdf' % program.getUrlBase())
        self.assertEqual(response.status_code, 200)
        template, context, file_type = render.call_args.args
        self.assertTrue(template.endswith('catalog_category.tex'))
        starts = [min(sec.start_time().start for sec in cls.get_sections() if sec.start_time())
                  for cls in context['classes']]
        self.assertGreater(len(set(starts)), 1)
        self.assertEqual(starts, sorted(starts, reverse=True))

    def test_admin_course_catalog_includes_hidden_classes(self):
        """The admin coursecatalog printable still includes hidden classes."""
        from unittest.mock import patch
        from django.http import HttpResponse
        from esp.program.class_status import ClassStatus

        scheduled = [cls for cls in self.program.classes() if cls.sections.filter(meeting_times__isnull=False).exists()]
        hidden = scheduled[0]
        hidden.status = ClassStatus.HIDDEN
        hidden.save()
        self.client.login(username=self.admins[0].username, password='password')
        with patch('esp.program.modules.handlers.programprintables.render_to_latex',
                   return_value=HttpResponse(b'%PDF-1.5', content_type='application/pdf')) as render:
            response = self.client.get('/manage/%s/coursecatalog' % self.program.getUrlBase())
        self.assertEqual(response.status_code, 200)
        self.assertIn(hidden, render.call_args.args[1]['classes'])

    def test_admin_course_catalog_open_classes_only(self):
        """The admin coursecatalog printable's 'open' option leaves out full classes."""
        from unittest.mock import patch
        from django.http import HttpResponse
        from esp.program.models import ClassSubject

        self.client.login(username=self.admins[0].username, password='password')
        with patch('esp.program.modules.handlers.programprintables.render_to_latex',
                   return_value=HttpResponse(b'%PDF-1.5', content_type='application/pdf')) as render, \
             patch.object(ClassSubject, 'isFull', lambda cls: cls.id % 2 == 0):
            response = self.client.get('/manage/%s/coursecatalog' % self.program.getUrlBase(), {'open': ''})
        self.assertEqual(response.status_code, 200)
        classes = render.call_args.args[1]['classes']
        self.assertTrue(classes)
        self.assertTrue(all(cls.id % 2 for cls in classes))

class RegistrationTypeVisibilityTest(ProgramFrameworkTest):
    """
    Tests for Issue #227: registration type visibility filtering on the student
    registration page, introduced in PR #207 to resolve Issue #35.

    The 'display_registration_names' Tag controls which RegistrationTypes are
    shown on the student main registration page.  These tests exercise
    RegistrationTypeController.getVisibleRegistrationTypeNames() directly and
    through the live HTTP response to /learn/<prog>/studentreg.
    """

    def setUp(self):
        modules = [
            ProgramModule.objects.get(handler='TeacherClassRegModule'),
            ProgramModule.objects.get(handler='StudentClassRegModule'),
            ProgramModule.objects.get(handler='StudentRegCore'),
        ]
        super().setUp(modules=modules)
        self.schedule_randomly()
        self.add_student_profiles()

        # Disable the required-modules gate so the studentreg page renders directly
        scrmi = self.program.studentclassregmoduleinfo
        scrmi.force_show_required_modules = False
        scrmi.save()

        # Ensure the registration types we test with exist
        RegistrationType.objects.get_or_create(name='Enrolled')
        self.rt_waitlisted, _ = RegistrationType.objects.get_or_create(name='Waitlisted')
        self.rt_priority, _   = RegistrationType.objects.get_or_create(name='Priority')

        # Pick the first student and give them registrations under all three types
        self.student = self.students[0]
        self.student.set_password('password')
        self.student.save()

        section = self.teachers[0].getTaughtSectionsFromProgram(self.program)[0]
        for rt_name in ('Enrolled', 'Waitlisted', 'Priority'):
            rt = RegistrationType.objects.get(name=rt_name)
            StudentRegistration.objects.get_or_create(
                user=self.student, section=section, relationship=rt
            )

        # Start each test with a clean slate — no display_registration_names tag
        Tag.objects.filter(key='display_registration_names').delete()

    # ------------------------------------------------------------------
    # Helper
    # ------------------------------------------------------------------

    def _set_tag(self, names):
        """Create/update a program-scoped display_registration_names tag."""
        Tag.setTag(
            key='display_registration_names',
            target=self.program,
            value=json.dumps(names),
        )

    def _student_login(self):
        self.assertTrue(
            self.client.login(username=self.student.username, password='password'),
            'Could not log in as test student',
        )

    def _get_studentreg(self):
        return self.client.get('/learn/' + self.program.url + '/studentreg')

    # ------------------------------------------------------------------
    # Test A: Default behaviour — no tag set
    # ------------------------------------------------------------------

    def test_default_no_tag(self):
        """
        When no display_registration_names tag exists the controller returns
        only the default ['Enrolled'] list, and the student reg page does not
        surface any non-default registration type names.
        """
        # Controller returns the hardcoded default
        visible = RegistrationTypeController.getVisibleRegistrationTypeNames(self.program)
        self.assertIn('Enrolled', visible)
        self.assertNotIn('Waitlisted', visible)
        self.assertNotIn('Priority', visible)

        # HTTP response agrees
        self._student_login()
        response = self._get_studentreg()
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'Waitlisted')
        self.assertNotContains(response, 'Priority')

    # ------------------------------------------------------------------
    # Test B: Tag restricts which types are visible
    # ------------------------------------------------------------------

    def test_tag_restricts_visible_types(self):
        """
        When the tag lists only 'Waitlisted', the controller returns
        ['Waitlisted', 'Enrolled'] (tag value merged with the mandatory
        default).  The student reg page shows 'Waitlisted' but not 'Priority'.
        """
        self._set_tag(['Waitlisted'])

        visible = RegistrationTypeController.getVisibleRegistrationTypeNames(self.program)
        self.assertIn('Enrolled', visible,
                      'Enrolled must always be present regardless of tag')
        self.assertIn('Waitlisted', visible)
        self.assertNotIn('Priority', visible)

        self._student_login()
        response = self._get_studentreg()
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Waitlisted')
        self.assertNotContains(response, 'Priority')

    # ------------------------------------------------------------------
    # Test C: Changing the tag dynamically updates what the page shows
    # ------------------------------------------------------------------

    def test_tag_change_reflects_on_page(self):
        """
        Updating the tag value is immediately reflected on the next GET of
        the student reg page without any restart or cache invalidation step.
        """
        self._student_login()

        # First configuration: only Waitlisted (+ Enrolled)
        self._set_tag(['Waitlisted'])
        response = self._get_studentreg()
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Waitlisted')
        self.assertNotContains(response, 'Priority')

        # Second configuration: only Priority (+ Enrolled)
        Tag.objects.filter(key='display_registration_names').delete()
        self._set_tag(['Priority'])
        response = self._get_studentreg()
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Priority')
        self.assertNotContains(response, 'Waitlisted')

    # ------------------------------------------------------------------
    # Test D: 'All' sentinel returns every RegistrationType
    # ------------------------------------------------------------------

    def test_all_sentinel_shows_every_type(self):
        """
        When the tag contains the special value 'All', every RegistrationType
        name in the database is returned.  Passing for_VRT_form=True additionally
        appends the literal string 'All' to the result (used by the admin form).
        """
        self._set_tag(['All'])

        # Normal (student-facing) call: every RT name, but NOT the literal 'All'
        visible = RegistrationTypeController.getVisibleRegistrationTypeNames(self.program)
        all_names = list(
            RegistrationType.objects.values_list('name', flat=True)
                                    .distinct().order_by('name')
        )
        for name in all_names:
            self.assertIn(name, visible,
                         'Expected %r in visible types when tag is "All"' % name)
        self.assertNotIn('All', visible,
                         'Literal "All" must not appear in the student-facing list')

        # Admin VRT form call: 'All' appended so the form can re-select it
        visible_vrt = RegistrationTypeController.getVisibleRegistrationTypeNames(
            self.program, for_VRT_form=True
        )
        self.assertIn('All', visible_vrt)

    # ------------------------------------------------------------------
    # Test E: Empty or invalid tag falls back safely
    # ------------------------------------------------------------------

    def test_empty_tag_falls_back_to_default(self):
        """
        A tag that exists but carries an empty string value is treated as
        absent: the controller returns the default ['Enrolled'] list and
        the student reg page renders without error.
        """
        # Manually insert a tag with an empty value (bypasses Tag.setTag validation)
        Tag.objects.get_or_create(key='display_registration_names', value='')

        visible = RegistrationTypeController.getVisibleRegistrationTypeNames(self.program)
        # Empty string is falsy -> falls back to default_names
        self.assertEqual(list(visible), RegistrationTypeController.default_names)

        self._student_login()
        response = self._get_studentreg()
        self.assertEqual(response.status_code, 200)

    def test_malformed_tag_falls_back_to_default(self):
        """
        A malformed JSON tag value should be ignored safely: the controller
        falls back to default_names and the student reg page still renders.
        """
        Tag.objects.get_or_create(key='display_registration_names', value='not_valid_json')

        visible = RegistrationTypeController.getVisibleRegistrationTypeNames(self.program)
        self.assertEqual(set(visible), set(RegistrationTypeController.default_names))

        self._student_login()
        response = self._get_studentreg()
        self.assertEqual(response.status_code, 200)

    def test_none_program_returns_default(self):
        """
        Passing prog=None (or any non-Program value) to the controller is
        safe: it returns the default set without touching the database.
        """
        visible = RegistrationTypeController.getVisibleRegistrationTypeNames(None)
        self.assertEqual(set(visible), set(RegistrationTypeController.default_names))

    def test_invalid_program_id_returns_default(self):
        """
        Passing a numeric program id that does not exist in the database
        returns the default set without raising an exception.
        """
        visible = RegistrationTypeController.getVisibleRegistrationTypeNames(999999999)
        self.assertEqual(set(visible), set(RegistrationTypeController.default_names))

class UserviewGradeUpdateTest(ProgramFrameworkTest):
    """
    Tests for the grade-update functionality.  The feature allows an admin to visit
    /manage/userview and have the student's graduation year updated
    immediately. Grade changes must be submitted via POST.
    """

    def setUp(self, *args, **kwargs):
        # Minimal program scaffold; we only need students, teachers, and admins.
        kwargs.update({
            'num_timeslots': 1, 'timeslot_length': 50, 'timeslot_gap': 10,
            'num_teachers': 1, 'classes_per_teacher': 1, 'sections_per_class': 1,
            'num_rooms': 1,
        })
        super().setUp(*args, **kwargs)

        # Build StudentInfo / RegistrationProfile rows for every student.
        self.add_student_profiles()

        self.student = self.students[0]
        self.admin   = self.admins[0]

        # Record the initial graduation year so each test can assert "unchanged".
        self.initial_grad_year = (
            self.student.getLastProfile().student_info.graduation_year
        )

        # A graduation year different from the initial one, chosen from a valid
        # ChoiceField value (grade 11 in the current school year).
        new_grade = 11
        new_yog = ESPUser.YOGFromGrade(new_grade)
        # Make sure we actually pick a *different* value
        if new_yog == self.initial_grad_year:
            new_grade = 10
            new_yog = ESPUser.YOGFromGrade(new_grade)
        self.new_grad_year = new_yog

        self.userview_base = '/manage/userview'

    # ------------------------------------------------------------------
    # Test 1: Admin can update a student's grade
    # ------------------------------------------------------------------

    def test_admin_can_update_grade(self):
        """A logged-in admin should be able to change a student's graduation
        year via the graduation_year POST parameter."""
        self.client.login(username=self.admin.username, password='password')
        response = self.client.post(self.userview_base, data={
            'username': self.student.username,
            'graduation_year': self.new_grad_year,
        }, follow=True)
        self.assertEqual(response.status_code, 200)

        # Re-fetch from DB to confirm persistence.
        updated_info = self.student.getLastProfile().student_info
        self.assertEqual(
            updated_info.graduation_year, self.new_grad_year,
            "Admin update failed: expected grad year %s, got %s"
            % (self.new_grad_year, updated_info.graduation_year),
        )

    # ------------------------------------------------------------------
    # Test 2: A student cannot update their own grade
    # ------------------------------------------------------------------

    def test_student_cannot_update_own_grade(self):
        """A student is not an administrator, so the view should return 403
        and leave the graduation year unchanged."""
        self.client.login(username=self.student.username, password='password')
        response = self.client.post(self.userview_base, data={
            'username': self.student.username,
            'graduation_year': self.new_grad_year,
        })
        self.assertEqual(
            response.status_code, 403,
            "Expected 403 for non-admin access, got %s" % response.status_code,
        )

        # Grade must not have changed.
        info = self.student.getLastProfile().student_info
        self.assertEqual(
            info.graduation_year, self.initial_grad_year,
            "Graduation year was incorrectly modified by the student themselves.",
        )

    # ------------------------------------------------------------------
    # Test 3: An unrelated non-admin user cannot update the grade
    # ------------------------------------------------------------------

    def test_non_admin_cannot_update_grade(self):
        """A teacher (non-admin) should receive 403 and leave the grade
        unchanged."""
        teacher = self.teachers[0]
        self.client.login(username=teacher.username, password='password')
        response = self.client.post(self.userview_base, data={
            'username': self.student.username,
            'graduation_year': self.new_grad_year,
        })
        self.assertEqual(
            response.status_code, 403,
            "Expected 403 for teacher access, got %s" % response.status_code,
        )

        info = self.student.getLastProfile().student_info
        self.assertEqual(
            info.graduation_year, self.initial_grad_year,
            "Graduation year was incorrectly modified by a non-admin teacher.",
        )

    # ------------------------------------------------------------------
    # Test 4: Unauthenticated user is redirected and grade is unchanged
    # ------------------------------------------------------------------

    def test_unauthenticated_cannot_update_grade(self):
        """An unauthenticated visitor should be redirected to login (302) and
        the graduation year must remain untouched."""
        # Ensure no session cookie is active.
        self.client.logout()
        response = self.client.post(self.userview_base, data={
            'username': self.student.username,
            'graduation_year': self.new_grad_year,
        })
        self.assertEqual(
            response.status_code, 302,
            "Expected 302 redirect for unauthenticated access, got %s"
            % response.status_code,
        )

        info = self.student.getLastProfile().student_info
        self.assertEqual(
            info.graduation_year, self.initial_grad_year,
            "Graduation year was incorrectly modified by an unauthenticated user.",
        )

    # ------------------------------------------------------------------
    # Test 5: Invalid (non-numeric) graduation_year does not crash silently
    # and leaves the grade unchanged
    # ------------------------------------------------------------------

    def test_invalid_graduation_year_does_not_change_grade(self):
        """Passing a non-integer graduation_year should be silently ignored:
        the view returns 200 without crashing, and the graduation year in the
        DB remains unchanged."""
        self.client.login(username=self.admin.username, password='password')
        response = self.client.post(self.userview_base, data={
            'username': self.student.username,
            'graduation_year': 'not_a_number',
        }, follow=True)
        self.assertEqual(
            response.status_code, 200,
            "Expected 200 for invalid graduation_year input, got %s"
            % response.status_code,
        )

        info = self.student.getLastProfile().student_info
        self.assertEqual(
            info.graduation_year, self.initial_grad_year,
            "Graduation year was incorrectly modified on invalid input.",
        )

    # ------------------------------------------------------------------
    # Test 6: StudentInfo is recreated only for valid grade updates
    # ------------------------------------------------------------------

    def test_creates_student_info_when_missing(self):
        """If a student's most recent profile has no StudentInfo row, an admin
        grade update should recreate it and persist the new graduation year."""
        profile = self.student.getLastProfile()
        profile.student_info = None
        profile.save()

        self.client.login(username=self.admin.username, password='password')
        response = self.client.post(self.userview_base, data={
            'username': self.student.username,
            'graduation_year': self.new_grad_year,
        }, follow=True)
        self.assertEqual(response.status_code, 200)

        updated_info = self.student.getLastProfile().student_info
        self.assertIsNotNone(updated_info)
        self.assertEqual(
            updated_info.graduation_year, self.new_grad_year,
            "Expected StudentInfo to be recreated and graduation year updated.",
        )

    def test_out_of_range_graduation_year_does_not_change_grade(self):
        """Passing a graduation year outside configured grade options should be
        ignored safely, leaving the existing graduation year unchanged."""
        self.client.login(username=self.admin.username, password='password')

        for invalid_year in ('-100', '999999'):
            response = self.client.post(self.userview_base, data={
                'username': self.student.username,
                'graduation_year': invalid_year,
            }, follow=True)
            self.assertEqual(response.status_code, 200)

            info = self.student.getLastProfile().student_info
            self.assertEqual(
                info.graduation_year, self.initial_grad_year,
                "Graduation year changed unexpectedly for invalid input %s"
                % invalid_year,
            )

    def test_invalid_graduation_year_does_not_create_missing_student_info(self):
        """If StudentInfo is missing, invalid input must not recreate it."""
        profile = self.student.getLastProfile()
        profile.student_info = None
        profile.save()

        self.client.login(username=self.admin.username, password='password')
        response = self.client.post(self.userview_base, data={
            'username': self.student.username,
            'graduation_year': 'not_a_number',
        }, follow=True)
        self.assertEqual(response.status_code, 200)

        profile.refresh_from_db()
        self.assertIsNone(
            profile.student_info,
            "StudentInfo should not be created for invalid graduation year input.",
        )

    # ------------------------------------------------------------------
    # Test 7: change_grade_form is present in template context
    # ------------------------------------------------------------------

    def test_change_grade_form_in_context(self):
        """A GET to userview without a graduation_year param should still
        include 'change_grade_form' in the template context so the UI can
        render the grade-change widget."""
        self.client.login(username=self.admin.username, password='password')
        response = self.client.get(self.userview_base, data={
            'username': self.student.username,
        })
        self.assertEqual(response.status_code, 200)
        self.assertIn(
            'change_grade_form', response.context,
            "'change_grade_form' was not found in the userview template context.",
        )

    # ------------------------------------------------------------------
    # Test 8: State-changing actions are ignored on GET (CSRF hardening)
    # ------------------------------------------------------------------

    def test_get_does_not_change_grade(self):
        """A GET carrying graduation_year (e.g. a forged link) must render the
        page without modifying the graduation year."""
        self.client.login(username=self.admin.username, password='password')
        response = self.client.get(self.userview_base, data={
            'username': self.student.username,
            'graduation_year': self.new_grad_year,
        })
        self.assertEqual(response.status_code, 200)

        info = self.student.getLastProfile().student_info
        self.assertEqual(
            info.graduation_year, self.initial_grad_year,
            "Graduation year was modified by a GET request.",
        )

    def test_post_redirects_to_userview(self):
        """A grade-change POST should redirect back to the GET view,
        preserving the username and program."""
        self.client.login(username=self.admin.username, password='password')
        response = self.client.post(self.userview_base, data={
            'username': self.student.username,
            'program': self.program.id,
            'graduation_year': self.new_grad_year,
        })
        self.assertRedirects(
            response,
            '/manage/userview?username=%s&program=%s' % (self.student.username, self.program.id),
            fetch_redirect_response=False,
        )

    def test_grade_change_request_approval_requires_post(self):
        """Approving a grade change request via GET is ignored; via POST it is
        approved and acknowledged by the admin."""
        gcr = GradeChangeRequest.objects.create(
            claimed_grade=12,
            grade_before_request=8,
            reason='test',
            requesting_student=self.student,
        )
        self.client.login(username=self.admin.username, password='password')

        self.client.get(self.userview_base, data={
            'username': self.student.username,
            'approve_request': gcr.id,
        })
        gcr.refresh_from_db()
        self.assertIsNone(gcr.approved)

        self.client.post(self.userview_base, data={
            'username': self.student.username,
            'approve_request': gcr.id,
        })
        gcr.refresh_from_db()
        self.assertTrue(gcr.approved)
        self.assertEqual(gcr.acknowledged_by, self.admin)

    def test_grade_change_request_must_belong_to_viewed_user(self):
        """A request id belonging to a different student is not acted on."""
        other_student = self.students[1]
        gcr = GradeChangeRequest.objects.create(
            claimed_grade=12,
            grade_before_request=8,
            reason='test',
            requesting_student=other_student,
        )
        self.client.login(username=self.admin.username, password='password')
        self.client.post(self.userview_base, data={
            'username': self.student.username,
            'reject_request': gcr.id,
        })
        gcr.refresh_from_db()
        self.assertIsNone(gcr.approved)
