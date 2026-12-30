"""
Comprehensive Django management command to seed the database with consistent
dummy data for local development.

- Uses Faker with a fixed seed for reproducibility across all dev environments.
- Fully idempotent: safe to run multiple times; existing records are skipped.
- Use --flush to wipe seeded data and start fresh.

Covers:
  django_site, auth groups
  users: ESPUser, ContactInfo, StudentInfo, TeacherInfo, GuardianInfo,
         K12School, UserAvailability, Record, RecordType, Permission
  program: Program, ProgramModule, ClassCategories, ClassSubject, ClassSection,
           TeacherBio, RegistrationProfile, RegistrationType,
           StudentRegistration, VolunteerRequest, VolunteerOffer, SplashInfo
  cal: EventType, Event
  resources: ResourceType, Resource, ResourceAssignment
  qsd: NavBarCategory, NavBarEntry, QuasiStaticData
  survey: QuestionType, Survey, Question, SurveyResponse, Answer
  accounting: Account, LineItemType
  tags: Tag
"""

import os

from django.core.management.base import BaseCommand
from django.contrib.auth.models import Group
from django.contrib.sites.models import Site
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.text import slugify
from faker import Faker
import phonenumbers
import random
from datetime import datetime, timedelta

from esp.program.models import (
    Program, RegistrationType, StudentRegistration,
    VolunteerRequest, VolunteerOffer, RegistrationProfile,
    TeacherBio, ProgramModule, SplashInfo,
)
from esp.program.models.class_ import ClassSubject, ClassSection, ClassCategories
from esp.program.modules.program_settings import (
    ClassRegModuleInfo, StudentClassRegModuleInfo,
    AJAXChangeLog, AJAXSectionDetail, DBReceipt,
)
from esp.program.modules.base import ProgramModuleObj
from esp.cal.models import Event, EventType
from esp.resources.models import Resource, ResourceType, ResourceAssignment
from esp.accounting.controllers import GlobalAccountingController, ProgramAccountingController
from esp.accounting.models import Account
from esp.program.setup import prepare_program, create_deadlines
from esp.users.models import (
    ESPUser, StudentInfo, TeacherInfo, GuardianInfo,
    ContactInfo, UserAvailability, K12School, Record, RecordType,
    Permission as ESPPermission,
)
from esp.web.models import NavBarCategory, NavBarEntry
from esp.qsd.models import QuasiStaticData
from esp.survey.models import Survey, SurveyResponse, Question, Answer, QuestionType
from esp.tagdict.models import Tag
from esp.themes.controllers import ThemeController


SEED_USERNAMES = (
    ['admin'] +
    [f'teacher{i}' for i in range(1, 6)] +
    [f'student{i}' for i in range(1, 16)] +
    [f'volunteer{i}' for i in range(1, 4)]
)
SEED_PROGRAM_URLS = ['SplashDev/2026', 'SparkDev/2026']
# Names and defaults match survey migration 0002 and the survey/questions templates.
SEED_QUESTION_TYPES = {
    'Numeric Rating': dict(_param_names='Number of ratings|Lower text|Middle text|Upper text',
                           is_numeric=True, is_countable=True),
    'Long Answer': dict(_param_names='Rows'),
}
# Template-less types created by earlier versions of this command.
LEGACY_QUESTION_TYPE_NAMES = ['yes/no', 'rating', 'open response', 'multiple choice']
# Regular class categories; the open class category is left out of these.
SEED_CATEGORIES = [
    ('M', 'Mathematics', 1), ('S', 'Science', 2),
    ('H', 'Humanities', 3), ('A', 'Arts', 4),
    ('C', 'Computer Science', 5), ('E', 'Engineering', 6),
    ('X', 'Miscellaneous', 7),
]


class Command(BaseCommand):
    help = 'Seeds the database with consistent dummy data for local development'

    def add_arguments(self, parser):
        parser.add_argument(
            '--flush', action='store_true',
            help='Clear existing seeded data before creating new data',
        )

    def handle(self, *args, **options):
        Faker.seed(42)
        random.seed(42)
        self.fake = Faker('en_US')

        with transaction.atomic():
            if options['flush']:
                self.stdout.write('Flushing existing seed data...')
                self.flush_seeded_data()

            self.stdout.write('Starting database seeding...')

            # SplashInfo.save() invokes sibling-discount accounting that expects
            # global accounts to exist.
            GlobalAccountingController().setup_accounts()

            self._seed_site()
            self._seed_groups()
            self._seed_lookup_data()
            self._seed_navbar()

            admin = self._create_admin()
            school = self._create_school(admin)
            programs = self._create_programs()
            self._create_global_qsd(admin, programs[0].name)

            for program in programs:
                self.stdout.write(f'  Seeding program: {program.name}')
                timeslots  = self._create_timeslots(program)
                classrooms = self._create_classrooms(program, timeslots)
                teachers, sections = self._create_teachers(program, timeslots, classrooms)
                self._backfill_section_durations(program)
                students = self._create_students(program, sections, school)
                self._create_volunteers(program)
                self._create_survey(program, teachers)
                self._create_tags(program)
                self._create_qsd(program, admin)
                self._create_splash_info(program, students)

            self._remove_legacy_question_types()
            self._ensure_theme_media()

        self.stdout.write(self.style.SUCCESS('✓ Database seeding completed successfully!'))
        self.stdout.write('Admin credentials: username=admin  password=password')

    # ── theme media ─────────────────────────────────────────────────────────

    def _ensure_theme_media(self):
        """Install default logo/header if missing and refresh cache-bust tags."""
        ThemeController().ensure_theme_media()

    # ── flush ─────────────────────────────────────────────────────────────────

    def flush_seeded_data(self):
        from django.db.models import Q

        programs = Program.objects.filter(url__in=SEED_PROGRAM_URLS)
        if not programs.exists():
            self.stdout.write('  Nothing to flush.')
            return

        sections = ClassSection.objects.filter(
            parent_class__parent_program__in=programs)
        subjects = ClassSubject.objects.filter(parent_program__in=programs)

        StudentRegistration.objects.filter(section__in=sections).delete()
        ResourceAssignment.objects.filter(target__in=sections).delete()
        sections.delete()
        subjects.delete()

        vol_requests = VolunteerRequest.objects.filter(program__in=programs)
        VolunteerOffer.objects.filter(request__in=vol_requests).delete()
        vol_requests.delete()
        RegistrationProfile.objects.filter(program__in=programs).delete()
        TeacherBio.objects.filter(program__in=programs).delete()

        events = Event.objects.filter(program__in=programs)
        UserAvailability.objects.filter(event__in=events).delete()
        resources = Resource.objects.filter(event__in=events)
        ResourceAssignment.objects.filter(resource__in=resources).delete()
        resources.delete()
        # One at a time: Event compares by start time, so a bulk delete keeps
        # only one of the events that start together
        for event in events:
            event.delete()

        surveys = Survey.objects.filter(program__in=programs)
        responses = SurveyResponse.objects.filter(survey__in=surveys)
        Answer.objects.filter(survey_response__in=responses).delete()
        responses.delete()
        Question.objects.filter(survey__in=surveys).delete()
        surveys.delete()

        AJAXChangeLog.objects.filter(program__in=programs).delete()
        AJAXSectionDetail.objects.filter(program__in=programs).delete()
        StudentClassRegModuleInfo.objects.filter(program__in=programs).delete()
        ClassRegModuleInfo.objects.filter(program__in=programs).delete()
        DBReceipt.objects.filter(program__in=programs).delete()
        ProgramModuleObj.objects.filter(program__in=programs).delete()

        ESPPermission.objects.filter(program__in=programs).delete()
        Record.objects.filter(program__in=programs).delete()

        SplashInfo.objects.filter(program__in=programs).delete()
        programs.delete()

        qsd_filter = Q(url='index') | Q(url='faq') | Q(url='contact')
        qsd_filter |= Q(url='learn/index') | Q(url='teach/index') | Q(url='volunteer/index')
        for prog_url in SEED_PROGRAM_URLS:
            qsd_filter |= Q(url__contains=prog_url)
        QuasiStaticData.objects.filter(qsd_filter).delete()

        K12School.objects.filter(name='Dev High School').delete()
        Tag.objects.filter(key='seeded_data').delete()
        NavBarCategory.objects.filter(name='Dev Navbar').delete()
        for username in SEED_USERNAMES:
            ESPUser.objects.filter(username=username).delete()
        Group.objects.filter(name__in=[
            'seed_students', 'seed_teachers', 'seed_volunteers', 'seed_admins',
        ]).delete()

    # ── site & groups ─────────────────────────────────────────────────────────

    def _seed_site(self):
        site, _ = Site.objects.get_or_create(id=1, defaults=dict(
            domain='devsite.learningu.org', name='LU Dev Site'))
        site.domain = 'devsite.learningu.org'
        site.name = 'LU Dev Site'
        site.save()

    def _seed_groups(self):
        for name in ['Student', 'Teacher', 'Guardian', 'Educator',
                     'Volunteer', 'Administrator', 'StudentRep',
                     'seed_students', 'seed_teachers', 'seed_volunteers', 'seed_admins']:
            Group.objects.get_or_create(name=name)

    # ── lookup / reference data ───────────────────────────────────────────────

    def _seed_lookup_data(self):
        for desc in ['Class Time Block', 'Open Block', 'Lunch', 'Setup', 'Teardown', 'Volunteer']:
            EventType.objects.get_or_create(description=desc)

        # Choices are pipe-delimited, like the ones esp.resources installs
        for name, desc, choices in [
            ('Classroom',    'A standard classroom', 'Lecture|Discussion|Outdoor|Lab|Open space'),
            ('Projector',    'LCD projector',        'Yes'),
            ('Whiteboard',   'Whiteboard in room',   'Yes'),
            ('Computer Lab', 'Room with computers',  'Yes'),
        ]:
            ResourceType.objects.get_or_create(name=name, defaults=dict(
                description=desc, consumable=False, priority_default=0,
                only_one=False, attributes_dumped=choices, autocreated=False, hidden=False))
            # Earlier seeds stored '[]', which the class form offered as a choice
            ResourceType.objects.filter(name=name, attributes_dumped='[]').update(
                attributes_dumped=choices)

        for symbol, category, seq in SEED_CATEGORIES:
            ClassCategories.objects.get_or_create(symbol=symbol,
                defaults=dict(category=category, seq=seq))

        for name, category in [
            ('Enrolled', 'student'), ('Waitlisted', 'student'),
            ('Rejected', 'student'), ('Teaching', 'teacher'),
        ]:
            RegistrationType.objects.get_or_create(name=name, category=category,
                defaults=dict(description=f'{name} registration'))

        for name, desc in [
            ('reg_confirmed',        'Student confirmed registration'),
            ('attended',             'Student attended program'),
            ('teacher_checked_in',   'Teacher checked in'),
            ('volunteer_checked_in', 'Volunteer checked in'),
        ]:
            RecordType.objects.get_or_create(name=name, defaults=dict(description=desc))

        for handler, admin_title, module_type, seq, required in [
            # Core modules (main entry-point views)
            ('StudentRegCore',        'Core Student Registration',  'learn',      -9999, False),
            ('TeacherRegCore',        'Core Teacher Registration',  'teach',      -9999, False),
            ('AdminCore',             'Program Dashboard',          'manage',     -9999, False),
            ('OnsiteCore',            'Onsite Reg Core Module',     'onsite',     -1000, False),
            ('VolunteerSignup',       'Volunteer Sign-up Module',   'volunteer',      0, False),
            # Registration & profile modules
            ('StudentClassRegModule', 'Student Class Registration', 'learn',         10, True),
            ('TeacherClassRegModule', 'Teacher Class Registration', 'teach',         10, False),
            ('AvailabilityModule',    'Teacher Availability',       'teach',          1, True),
            ('TeacherBioModule',      'Teacher Biography Editor',   'teach',       -111, False),
            # Management modules
            ('ResourceModule',        'Resource Management',        'manage',    -99999, False),
            ('VolunteerManage',       'Volunteer Management',       'manage',         0, False),
            ('SurveyManagement',      'Survey Management',          'manage',        25, False),
            ('ProgramPrintables',     'Program Printables',         'manage',         5, False),
            ('AdminVitals',           'Program Vitals',             'manage',        -2, False),
            # JSON data (needed by scheduling, catalog, etc.)
            ('JSONDataModule',        'JSON Data Module',           'json',           0, False),
            # Profile modules
            ('StudentRegProfileModule', 'Student Profile Editor',   'learn',          0, True),
            ('TeacherRegProfileModule', 'Teacher Profile Editor',   'teach',          0, True),
        ]:
            ProgramModule.objects.get_or_create(
                handler=handler, module_type=module_type,
                defaults=dict(admin_title=admin_title, seq=seq,
                              required=required, choosable=1))

        # Supplement with all other choosable=1 modules from the handlers directory
        from esp.program.modules import handlers as handlers_pkg
        import importlib
        import pkgutil
        import inspect

        for _, mod_name, _ in pkgutil.iter_modules(handlers_pkg.__path__):
            module_dotted_name = f'esp.program.modules.handlers.{mod_name}'
            try:
                mod = importlib.import_module(module_dotted_name)
            except Exception as e:
                self.stdout.write(self.style.WARNING(
                    f'  Skipping handler module {module_dotted_name}: {e!r}'
                ))
                continue
            for _name, cls in inspect.getmembers(mod, inspect.isclass):
                # Only consider classes actually defined in this handler file,
                # not ones that happen to be imported into it.
                if cls.__module__ != module_dotted_name:
                    continue
                try:
                    is_handler = issubclass(cls, ProgramModuleObj) and cls is not ProgramModuleObj
                except TypeError:
                    continue
                if not is_handler:
                    continue
                try:
                    all_props = cls.module_properties_autopopulated()
                except Exception as e:
                    self.stdout.write(self.style.WARNING(
                        f'  Skipping module_properties for {module_dotted_name}.{cls.__name__}: {e!r}'
                    ))
                    continue
                for props in all_props:
                    if props.get('choosable') == 1:
                        ProgramModule.objects.update_or_create(
                            handler=props['handler'],
                            module_type=props['module_type'],
                            defaults=dict(
                                admin_title=props.get('admin_title', props['handler']),
                                link_title=props.get('link_title'),
                                inline_template=props.get('inline_template'),
                                seq=props.get('seq', 200),
                                required=props.get('required', False),
                                choosable=1,
                            ))

        for name, defaults in SEED_QUESTION_TYPES.items():
            QuestionType.objects.get_or_create(name=name, defaults=defaults)

    # ── navbar ────────────────────────────────────────────────────────────────

    def _seed_navbar(self):
        cat, _ = NavBarCategory.objects.get_or_create(name='Dev Navbar', defaults=dict(
            path='/', include_auto_links=True, long_explanation='Dev nav'))
        for rank, text, link in [
            (1, 'Home', '/'), (2, 'Programs', '/learn/'),
            (3, 'Teach', '/teach/'), (4, 'Volunteer', '/volunteer/'),
        ]:
            NavBarEntry.objects.get_or_create(category=cat, text=text,
                defaults=dict(sort_rank=rank, link=link, indent=False))

    # ── admin ─────────────────────────────────────────────────────────────────

    def _create_admin(self):
        user, created = ESPUser.objects.get_or_create(username='admin', defaults=dict(
            email='admin@example.com', first_name='Admin', last_name='User',
            is_staff=True, is_superuser=True))
        if created:
            user.set_password('password')
            user.save()
            user.makeRole('Administrator')
            user.groups.add(Group.objects.get(name='seed_admins'))
            self._make_contact(user, 'Admin', 'User')
        return user

    # ── school ────────────────────────────────────────────────────────────────

    def _create_school(self, admin):
        school, created = K12School.objects.get_or_create(
            name='Dev High School',
            defaults=dict(school_type='Public', grades='7-12'))
        if created:
            contact, _ = ContactInfo.objects.get_or_create(
                user=admin, first_name='School', last_name='Office',
                defaults=dict(e_mail='office@devhighschool.edu', phone_day='555-0100',
                              address_country='US', receive_txt_message=False))
            school.contact = contact
            school.save()
        return school

    # ── programs ──────────────────────────────────────────────────────────────

    def _create_programs(self):
        programs = []
        for spec in [
            dict(name='Splash Dev', url='SplashDev/2026', grade_min=7,  grade_max=12),
            dict(name='Spark Dev',  url='SparkDev/2026',  grade_min=9,  grade_max=12),
        ]:
            program, created = Program.objects.get_or_create(
                url=spec['url'],
                defaults=dict(
                    name=spec['name'], grade_min=spec['grade_min'],
                    grade_max=spec['grade_max'],
                    director_email='director@devsite.learningu.org',
                    director_cc_email='', director_confidential_email='',
                    program_size_max=200, program_allow_waitlist=True,
                ))
            modules_qs = ProgramModule.objects.filter(choosable=1)

            if created:
                program.class_categories.set(self._seed_categories())
                program.program_modules.set(modules_qs)

                # Seed ProgramModuleObj instances so the program has active modules
                for pm in modules_qs:
                    ProgramModuleObj.objects.get_or_create(
                        program=program,
                        module=pm,
                        defaults=dict(
                            seq=pm.seq,
                            required=pm.required,
                            required_label='',
                        )
                    )

                # Setting program_modules has already created these with model
                # defaults (maybe_create_module_ext), so update them in place.
                StudentClassRegModuleInfo.objects.update_or_create(
                    program=program, defaults=dict(
                        enforce_max=True, use_priority=False,
                        priority_limit=3, visible_enrollments=True,
                        visible_meeting_times=True,
                        register_from_catalog=False,
                        force_show_required_modules=True,
                    ))
                ClassRegModuleInfo.objects.update_or_create(
                    program=program, defaults=dict(
                        allow_coteach=True, set_prereqs=True,
                        class_max_duration=120, class_min_cap=5,
                        class_max_size=40, class_size_step=5,
                        num_teacher_questions=1, allowed_sections='1,2',
                        session_counts='1',
                        open_class_registration=True,
                    ))
                # Create the open class category now, before concurrent
                # requests can each create one (Program.open_class_category).
                # A fresh instance, since this one holds the old settings row.
                Program.objects.get(pk=program.pk).open_class_category

            # Backfill ProgramModuleObj rows unconditionally so re-runs fix missing rows
            for pm in modules_qs:
                ProgramModuleObj.objects.get_or_create(
                    program=program,
                    module=pm,
                    defaults=dict(
                        seq=pm.seq,
                        required=pm.required,
                        required_label='',
                    )
                )

            self._create_deadlines(program, modules_qs)
            self._create_accounting(program)
            programs.append(program)
        return programs

    def _seed_categories(self):
        return ClassCategories.objects.filter(symbol__in=[c[0] for c in SEED_CATEGORIES])

    def _create_deadlines(self, program, modules_qs):
        """Open the deadlines the program creation form would set, for a year from now."""
        # Skip programs that already have role-wide deadlines, so re-runs don't duplicate them
        if ESPPermission.deadlines().filter(program=program, user__isnull=True).exists():
            return
        start = timezone.now()
        end = start + timedelta(days=365)
        perms, _ = prepare_program(program, dict(
            student_reg_start=start, student_reg_end=end,
            teacher_reg_start=start, teacher_reg_end=end,
            program_modules=list(modules_qs)))
        create_deadlines(program, perms)

    def _create_accounting(self, program):
        """Set up the accounts and admission line item the program creation form would."""
        pac = ProgramAccountingController(program)
        # Like setup_accounts(), but account names are unique site-wide and another
        # program may share this one's name; also keeps an edited account on re-runs
        if pac.default_program_account() is None:
            base = name = slugify(program.name)
            suffix = 0
            while Account.objects.filter(name=name).exists():
                suffix += 1
                name = '%s-%d-%d' % (base, program.id, suffix)
            Account.objects.create(name=name, description='Main account', program=program)
        # Skip programs that already have one, so re-runs don't undo a changed cost
        if pac.default_admission_lineitemtype() is None:
            pac.setup_lineitemtypes(0)

    # ── timeslots ─────────────────────────────────────────────────────────────

    def _create_timeslots(self, program):
        et = EventType.objects.get(description='Class Time Block')
        base = datetime(2026, 3, 21, 9, 0)
        slots = []
        for i in range(5):
            start = base + timedelta(hours=i)
            event, _ = Event.objects.get_or_create(
                program=program, name=f'Timeslot {i+1}',
                defaults=dict(event_type=et, start=start,
                              end=start + timedelta(hours=1),
                              short_description=f'Block {i+1}',
                              description=f'Block {i+1} for {program.name}'))
            slots.append(event)
        return slots

    # ── classrooms ────────────────────────────────────────────────────────────

    def _create_classrooms(self, program, timeslots):
        ct = ResourceType.objects.get(name='Classroom')
        prefix = 100 if 'Splash' in program.name else 200
        rooms = []
        for slot in timeslots:
            for i in range(5):
                res, _ = Resource.objects.get_or_create(
                    name=f'Room {prefix + i + 1}', event=slot,
                    defaults=dict(res_type=ct, num_students=random.randint(20, 40)))
                rooms.append(res)
        return rooms

    # ── teachers ──────────────────────────────────────────────────────────────

    def _create_teachers(self, program, timeslots, classrooms):
        tgroup = Group.objects.get(name='Teacher')
        cats = list(self._seed_categories())
        teachers, sections = [], []

        for i in range(1, 6):
            username = f'teacher{i}'
            first = self.fake.first_name()
            last  = self.fake.last_name()

            user, created = ESPUser.objects.get_or_create(username=username,
                defaults=dict(email=f'{username}@example.com',
                              first_name=first, last_name=last))
            if created:
                user.set_password('password')
                user.save()
                user.makeRole('Teacher')
                user.groups.add(Group.objects.get(name='seed_teachers'))

            ti, _ = TeacherInfo.objects.get_or_create(user=user, defaults=dict(
                graduation_year=str(random.randint(2010, 2024)),
                college=self.fake.company(), affiliation=self.fake.company(),
                major=random.choice(['CS', 'Math', 'Physics', 'Biology', 'English']),
                bio=self.fake.text(max_nb_chars=200)))

            contact = self._make_contact(user, user.first_name, user.last_name)

            TeacherBio.objects.get_or_create(user=user, program=program, defaults=dict(
                bio=self.fake.text(max_nb_chars=300),
                last_ts=timezone.now(), hidden=False))

            avail = random.sample(timeslots, random.randint(3, 5))
            for slot in avail:
                UserAvailability.objects.get_or_create(
                    user=user, event=slot, defaults=dict(role=tgroup))

            # Re-runs keep a teacher's classes; new ones each get their own timeslot
            taught = list(ClassSection.objects.filter(
                parent_class__parent_program=program, parent_class__teachers=user))
            sections.extend(taught)

            for slot in random.sample(avail, 0 if taught else random.randint(1, 2)):
                cat   = random.choice(cats)
                title = f'{self.fake.catch_phrase()} - {cat.category}'

                subj, sc = ClassSubject.objects.get_or_create(
                    parent_program=program, title=title,
                    defaults=dict(category=cat, class_info=self.fake.text(max_nb_chars=500),
                                  grade_min=program.grade_min, grade_max=program.grade_max,
                                  class_size_max=30, status=10, allow_lateness=False,
                                  message_for_directors='', session_count=1, duration=1.0))
                if sc:
                    subj.teachers.add(user)
                    subj.meeting_times.add(slot)

                sec, secc = ClassSection.objects.get_or_create(
                    parent_class=subj,
                    defaults=dict(status=10, registration_status=0,
                                  duration=1.0,
                                  max_class_capacity=random.randint(20, 30),
                                  enrolled_students=0, attending_students=0))
                if secc:
                    sec.meeting_times.add(slot)
                    cands = [r for r in classrooms if r.event == slot]
                    if cands:
                        room = random.choice(cands)
                        ResourceAssignment.objects.get_or_create(
                            resource=room, target=sec)
                        classrooms.remove(room)

                sections.append(sec)

            self._make_reg_profile(user, program, contact_user=contact, teacher_info=ti)

            ESPPermission.objects.get_or_create(
                user=user, program=program, permission_type='Teacher',
                defaults=dict(start_date=timezone.now(),
                              end_date=timezone.now() + timedelta(days=365)))
            teachers.append(user)

        return teachers, sections

    def _backfill_section_durations(self, program):
        """Set duration=1.0 on any ClassSection with null duration (fixes getTaughtTime)."""
        ClassSection.objects.filter(
            parent_class__parent_program=program,
            duration__isnull=True,
        ).update(duration=1.0)

    # ── students ──────────────────────────────────────────────────────────────

    def _create_students(self, program, sections, school):
        enrolled_type   = RegistrationType.objects.get(name='Enrolled', category='student')
        confirmed_rtype = RecordType.objects.get(name='reg_confirmed')
        current_year = timezone.now().year
        students = []

        for i in range(1, 16):
            username = f'student{i}'
            first = self.fake.first_name()
            last  = self.fake.last_name()

            user, created = ESPUser.objects.get_or_create(username=username,
                defaults=dict(email=f'{username}@example.com',
                              first_name=first, last_name=last))
            if created:
                user.set_password('password')
                user.save()
                user.makeRole('Student')
                user.groups.add(Group.objects.get(name='seed_students'))

            grade = random.randint(program.grade_min, program.grade_max)
            dob = datetime(current_year - grade - 6, random.randint(1, 12), random.randint(1, 28))

            si, _ = StudentInfo.objects.get_or_create(user=user, defaults=dict(
                graduation_year=current_year + (12 - grade), k12school=school,
                dob=dob, gender=random.choice(['Male', 'Female', 'Other/Prefer not to say']),
                studentrep=False, post_hs='', transportation='',
                schoolsystem_optout=False))

            cu  = self._make_contact(user, first, last)
            cg  = self._make_contact(user, self.fake.first_name(), last)
            ce  = self._make_contact(user, self.fake.first_name(), self.fake.last_name())

            gi, _ = GuardianInfo.objects.get_or_create(user=user, defaults=dict(
                num_kids=random.randint(1, 3), year_finished=random.randint(1980, 2000)))

            self._make_reg_profile(user, program, contact_user=cu,
                contact_guardian=cg, contact_emergency=ce,
                student_info=si, guardian_info=gi)

            # Re-runs keep a student's classes; new ones never share a timeslot
            if not StudentRegistration.objects.filter(
                    user=user, relationship=enrolled_type,
                    section__parent_class__parent_program=program).exists():
                num_classes = random.randint(2, 3)
                taken = set()
                for sec in random.sample(sections, len(sections)):
                    slots = set(sec.meeting_times.values_list('id', flat=True))
                    if not slots & taken:
                        StudentRegistration.objects.create(
                            user=user, section=sec, relationship=enrolled_type)
                        taken |= slots
                        num_classes -= 1
                    if num_classes == 0:
                        break

            Record.objects.get_or_create(user=user, program=program, event=confirmed_rtype)

            ESPPermission.objects.get_or_create(
                user=user, program=program, permission_type='Student',
                defaults=dict(start_date=timezone.now(),
                              end_date=timezone.now() + timedelta(days=365)))
            students.append(user)

        return students

    # ── volunteers ────────────────────────────────────────────────────────────

    def _create_volunteers(self, program):
        volunteers = []
        for i in range(1, 4):
            username = f'volunteer{i}'
            user, created = ESPUser.objects.get_or_create(username=username,
                defaults=dict(email=f'{username}@example.com',
                              first_name=self.fake.first_name(),
                              last_name=self.fake.last_name()))
            if created:
                user.set_password('password')
                user.save()
                user.makeRole('Volunteer')
                user.groups.add(Group.objects.get(name='seed_volunteers'))
            contact = self._make_contact(user, user.first_name, user.last_name)
            self._make_reg_profile(user, program, contact_user=contact)
            volunteers.append(user)

        # Earlier seeds asked for volunteers in class timeslots, which the
        # sign-up grid leaves out when it groups shifts
        VolunteerRequest.objects.filter(
            program=program, timeslot__event_type__description='Class Time Block').delete()

        # Shifts are 'Volunteer' events, as the shift form on /manage/.../volunteering
        # makes them. Their start times differ from the class timeslots', since
        # Event compares by start time.
        et = EventType.objects.get(description='Volunteer')
        for i, (start, minutes, desc) in enumerate([((8, 0), 60, 'Check-in'),
                                                    ((9, 30), 150, 'Hallway help'),
                                                    ((12, 30), 60, 'Lunch'),
                                                    ((14, 0), 60, 'Clean-up')], 1):
            start = datetime(2026, 3, 21, *start)
            slot, _ = Event.objects.get_or_create(
                program=program, event_type=et, name=f'Volunteer shift {i}',
                defaults=dict(start=start, end=start + timedelta(minutes=minutes),
                              short_description=desc, description=desc))
            req, _ = VolunteerRequest.objects.get_or_create(
                program=program, timeslot=slot, defaults=dict(num_volunteers=2))
            for vol in random.sample(volunteers, random.randint(1, 2)):
                VolunteerOffer.objects.get_or_create(
                    request=req, user=vol, defaults=dict(confirmed=True))

    # ── survey ────────────────────────────────────────────────────────────────

    def _create_survey(self, program, teachers):
        """A student survey and a teacher survey, with the same two questions."""
        rt = QuestionType.objects.get(name='Numeric Rating')
        ot = QuestionType.objects.get(name='Long Answer')

        for name, category in [(f'Dev Survey - {program.name}', 'learn'),
                               (f'Dev Teacher Survey - {program.name}', 'teach')]:
            survey, survey_created = Survey.objects.get_or_create(
                name=name, program=program, defaults=dict(category=category))

            # Question has: survey, name, question_type (FK), seq, per_class
            # There is no 'question' text field — the name IS the question label.
            # _param_values fill the question type's _param_names, in order.
            # update_or_create repairs questions seeded with the legacy types.
            q1, _ = Question.objects.update_or_create(survey=survey, name='Overall rating',
                defaults=dict(seq=1, question_type=rt, _param_values='5|Poor|Okay|Excellent'))
            q2, _ = Question.objects.update_or_create(survey=survey, name='Feedback',
                defaults=dict(seq=2, question_type=ot, _param_values='4'))

            # SurveyResponse has no user field; only create responses when the
            # survey itself is new to keep the seeder idempotent.
            # Answer stores text via the 'answer' property (drives value/value_type).
            if survey_created:
                for _ in teachers[:3]:
                    resp = SurveyResponse.objects.create(
                        survey=survey, time_filled=timezone.now())
                    ans1 = Answer(question=q1, survey_response=resp)
                    ans1.answer = str(random.randint(3, 5))
                    ans1.save()
                    ans2 = Answer(question=q2, survey_response=resp)
                    ans2.answer = self.fake.sentence()
                    ans2.save()

    def _remove_legacy_question_types(self):
        # Only unreferenced rows, so no one's questions are cascade-deleted.
        QuestionType.objects.filter(
            name__in=LEGACY_QUESTION_TYPE_NAMES, question__isnull=True).delete()

    # ── tags ─────────────────────────────────────────────────────────────────

    def _create_tags(self, program):
        from django.contrib.contenttypes.models import ContentType
        ct = ContentType.objects.get_for_model(Program)
        for key, value in [
            ('seeded_data',          'true'),
            ('show_preregistration', 'false'),
            ('grade_range_type',     'grade'),
        ]:
            Tag.objects.get_or_create(key=key, content_type=ct, object_id=program.id,
                defaults=dict(value=value))

    # ── QSD ──────────────────────────────────────────────────────────────────

    def _get_nav_cat(self):
        cat, _ = NavBarCategory.objects.get_or_create(name='Dev Navbar',
            defaults=dict(path='/', include_auto_links=True, long_explanation=''))
        return cat

    def _create_global_qsd(self, admin, first_program_name):
        nav_cat = self._get_nav_cat()
        for url, name, title, content in self._global_qsd_pages(first_program_name):
            QuasiStaticData.objects.get_or_create(url=url, name=name, defaults=dict(
                title=title, content=content, author=admin, nav_category=nav_cat,
                create_date=timezone.now(), disabled=False))

    def _create_qsd(self, program, admin):
        nav_cat = self._get_nav_cat()
        for url, name, title, content in self._program_qsd_pages(program.name, program.url):
            QuasiStaticData.objects.get_or_create(url=url, name=name, defaults=dict(
                title=title, content=content, author=admin, nav_category=nav_cat,
                create_date=timezone.now(), disabled=False))

    def _global_qsd_pages(self, program_name):
        """Site-wide pages (only created once; idempotent via get_or_create)."""
        return [
            ('index', 'index', 'Home',
             '## Welcome to the Learning Unlimited Dev Site\n\n'
             'This is a development environment seeded with dummy data.\n\n'
             '### Quick Links\n\n'
             '- [Student Registration](/learn/index.html)\n'
             '- [Teacher Registration](/teach/index.html)\n'
             '- [Volunteer Sign-up](/volunteer/index.html)\n'
             '- [Admin Dashboard](/manage/programs)\n'),

            ('learn/index', 'index', 'Learn with Us',
             '## Upcoming Programs\n\n'
             'Browse our programs and register for classes.\n\n'
             f'- [{program_name}](/learn/{program_name.replace(" ", "")}/2026/studentreg)\n'),

            ('teach/index', 'index', 'Teach with Us',
             'Want to share your knowledge? Click below to get started.\n'),

            ('volunteer/index', 'index', 'Volunteer',
             '## Volunteer Opportunities\n\n'
             'Help us make our programs a success.\n\n'
             f'- [{program_name}](/volunteer/{program_name.replace(" ", "")}/2026/signup)\n'),

            ('faq', 'faq', 'Frequently Asked Questions',
             '## FAQ\n\n'
             '**Q: Who can take classes?**\n\n'
             'A: Students in grades 7\u201312 are welcome to register.\n\n'
             '**Q: How much does it cost?**\n\n'
             'A: Our programs are free of charge.\n\n'
             '**Q: How do I sign up to teach?**\n\n'
             'A: Create a teacher account and fill out the class registration form.\n\n'
             '**Q: Who are the teachers?**\n\n'
             'A: Our teachers are college students and community volunteers who are passionate about sharing knowledge.\n'),

            ('contact', 'contact', 'Contact Us',
             '## Contact Us\n\n'
             '**Email:** devsite@learningu.org\n\n'
             '**Address:** 84 Massachusetts Ave, Cambridge, MA 02139\n\n'
             'For technical issues, email web-team@learningu.org.\n'),
        ]

    def _program_qsd_pages(self, pn, pu):
        """Per-program QSD pages referenced by templates."""
        return [
            # Student registration flow
            (f'learn/{pu}/studentregheader', 'studentregheader',
             f'{pn} \u2014 Student Registration',
             f'## Welcome to {pn} Registration\n\n'
             'Please complete each step below to finish your registration. '
             'You can save your progress and return at any time.\n'),

            (f'learn/{pu}/studentreg', 'studentreg',
             f'{pn} \u2014 Registration Steps',
             '### Registration Checklist\n\n'
             '1. Fill out your personal information\n'
             '2. Select your classes\n'
             '3. Review and confirm your schedule\n\n'
             '*Tip:* Have a backup class in mind in case your first choice is full.\n'),

            (f'learn/{pu}/studentregfooter', 'studentregfooter',
             f'{pn} \u2014 Registration Footer',
             '---\n\n'
             'Questions about registration? '
             'Email us at devsite@learningu.org.\n'),

            (f'learn/{pu}/catalog', 'catalog',
             f'{pn} \u2014 Course Catalog',
             f'## {pn} Course Catalog\n\n'
             'Browse the classes being offered this session. '
             'Click on a class title to see full details including the teacher bio, '
             'room assignment, and time slot.\n'),

            (f'learn/{pu}/fillslot', 'fillslot',
             f'{pn} \u2014 Choose a Class',
             '## Select a Class for This Time Slot\n\n'
             'The classes below are available during the selected time block. '
             'Click **Add Class** to enroll.\n'),

            (f'learn/{pu}/waitlist', 'waitlist',
             f'{pn} \u2014 Waitlist',
             '## You Have Been Waitlisted\n\n'
             'The class you selected is currently full. '
             'You have been placed on the waitlist and will be notified if a spot opens up.\n'),

            (f'learn/{pu}/medliab', 'medliab',
             f'{pn} \u2014 Medical & Liability',
             '## Medical Information & Liability Waiver\n\n'
             'Please complete the medical liability form before attending the program. '
             'A parent or guardian signature is required for students under 18.\n'),

            (f'learn/{pu}/finaidapp', 'finaidapp',
             f'{pn} \u2014 Financial Aid',
             '## Financial Aid Application\n\n'
             'If you need financial assistance to attend this program, '
             'please fill out the form below. All applications are reviewed confidentially.\n'),

            # Teacher registration flow
            (f'teach/{pu}/teacherreg', 'teacherreg',
             f'Teach at {pn}',
             f'## Teach at {pn}\n\n'
             'Thank you for your interest in teaching! '
             'Please complete the steps below to register your class.\n\n'
             '### What to Expect\n\n'
             '- Fill out your teacher profile\n'
             '- Mark your availability\n'
             '- Submit your class proposal\n'),

            (f'teach/{pu}/classedit_create', 'classedit_create',
             f'{pn} \u2014 Create a Class',
             '## Create a New Class\n\n'
             'Fill in the details for your class below. '
             'Include a clear description so students know what to expect.\n'),

            (f'teach/{pu}/classedit_edit', 'classedit_edit',
             f'{pn} \u2014 Edit Class',
             '## Edit Your Class\n\n'
             'Update the details for your class below. '
             'Changes will be visible to students once saved.\n'),

            (f'teach/{pu}/teacherpreview', 'teacherpreview',
             f'{pn} \u2014 Teacher Dashboard',
             f'## Your {pn} Dashboard\n\n'
             'Here you can view your class details, '
             'check your schedule, and see which students are enrolled.\n'),

            (f'teach/{pu}/teacher_class_import_description', 'teacher_class_import_description',
             f'{pn} \u2014 Import a Class',
             '## Import a Class from a Previous Program\n\n'
             'You can copy a class you previously taught into this program. '
             'Select a class below to pre-fill the form with your old details.\n'),

            # Volunteer flow
            (f'volunteer/{pu}/volunteer_signup', 'volunteer_signup',
             f'Volunteer at {pn}',
             f'## Volunteer at {pn}\n\n'
             'Select the time slots you are available to volunteer. '
             'We will confirm your assignment before the program.\n'),

            (f'volunteer/{pu}/volunteer_complete', 'volunteer_complete',
             f'{pn} \u2014 Volunteer Confirmation',
             '## Thank You for Volunteering!\n\n'
             'Your volunteer sign-up is confirmed. '
             'You will receive an email with further details before the event.\n'),

            (f'volunteer/{pu}/volunteer_cancelled', 'volunteer_cancelled',
             f'{pn} \u2014 Volunteer Cancelled',
             '## Volunteer Sign-up Cancelled\n\n'
             'Your volunteer registration has been cancelled. '
             'If this was a mistake, you can sign up again from the volunteer page.\n'),

            # Onsite / admin
            (f'onsite/{pu}/status', 'status',
             f'{pn} \u2014 Onsite Status',
             f'## {pn} Onsite Status\n\n'
             'Check-in is open. Volunteers, please direct students '
             'to the check-in desk in the main lobby.\n'),

            (f'manage/{pu}/main_bottom', 'main_bottom',
             f'{pn} \u2014 Admin Notes',
             f'## Admin Notes for {pn}\n\n'
             '- Director email: director@devsite.learningu.org\n'
             f'- Program capacity: 200 students\n'
             '- Waitlist enabled: Yes\n'),
        ]

    # ── splash info ───────────────────────────────────────────────────────────

    def _create_splash_info(self, program, students):
        if 'Splash' not in program.name:
            return
        lunch_choices = ['pizza', 'sandwich', 'vegetarian']
        for student in students:
            if not SplashInfo.objects.filter(student=student, program=program).exists():
                info = SplashInfo(
                    student=student, program=program,
                    lunchsat=random.choice(lunch_choices),
                    lunchsun=random.choice(lunch_choices),
                    siblingdiscount=False,
                    siblingname='',
                    submitted=True,
                )
                info.save()

    # ── contact helper ────────────────────────────────────────────────────────

    def _make_contact(self, user, first_name, last_name):
        state = self.fake.state_abbr()
        try:
            zip_code = self.fake.zipcode_in_state(state)
        except Exception:
            zip_code = self.fake.numerify('#####')

        contact, _ = ContactInfo.objects.get_or_create(
            user=user, first_name=first_name, last_name=last_name,
            defaults=dict(
                e_mail=f'{first_name.lower()}.{last_name.lower()}@example.com',
                phone_day=self._generate_valid_demo_phone(),
                phone_cell=self._generate_valid_demo_phone(),
                address_street=self.fake.street_address(),
                address_city=self.fake.city(),
                address_state=state,
                address_zip=zip_code,
                address_country='US',
                receive_txt_message=False,
            ))
        return contact

    def _generate_valid_demo_phone(self):
        """
        Generate a syntactically valid demo US phone number in a 555 range.
        """
        region = getattr(settings, 'PHONENUMBER_DEFAULT_REGION', 'US')
        for _ in range(20):
            area_code = random.randint(200, 999)
            suffix = random.randint(0, 99)
            phone = f'+1{area_code}55501{suffix:02d}'
            try:
                parsed = phonenumbers.parse(phone, region)
                if phonenumbers.is_valid_number(parsed):
                    return phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)
            except phonenumbers.NumberParseException:
                pass
        return '+12125550100'

    # ── registration profile helper ───────────────────────────────────────────

    def _make_reg_profile(self, user, program, contact_user=None,
                          contact_guardian=None, contact_emergency=None,
                          student_info=None, teacher_info=None, guardian_info=None):
        profile, _ = RegistrationProfile.objects.get_or_create(
            user=user, program=program,
            defaults=dict(
                contact_user=contact_user, contact_guardian=contact_guardian,
                contact_emergency=contact_emergency, student_info=student_info,
                teacher_info=teacher_info, guardian_info=guardian_info,
                most_recent_profile=True, last_ts=timezone.now()))
        return profile

