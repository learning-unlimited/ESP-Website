from collections import OrderedDict
from django import forms
from django.core.validators import RegexValidator, URLValidator
from django.core.exceptions import ValidationError
from decimal import Decimal
import datetime
import math
import re

from esp.users.forms import _states

import json

def validate_JSON(value):
    try:
        json.loads(value)
    except ValueError:
        raise ValidationError('Enter a valid JSON value.')

class JSONValidatedCharField(forms.CharField):
    default_validators = [validate_JSON]
    widget = forms.Textarea(attrs={'rows': 3})

# The class difficulty ratings used when teacherreg_difficulty_choices isn't set
DEFAULT_DIFFICULTY_CHOICES = [
    ["*", "Should be understandable to everyone in the class."],
    ["**", "Should not be too difficult for most students."],
    ["***", "Will move quickly and will have many difficult parts."],
    ["****", "You should not expect to be able to understand most of this class."],
]

def parse_difficulty_choices(value):
    """Parse a teacherreg_difficulty_choices value into (rating, description) pairs.

    Raises ValueError, with a message for the admin, if it isn't a non-empty
    JSON list of [rating, description] pairs with distinct ratings.
    """
    try:
        choices = json.loads(value)
    except (TypeError, ValueError, RecursionError):
        raise ValueError('Enter a valid JSON value.')
    if not isinstance(choices, list) or not choices:
        raise ValueError('Enter a list of [rating, description] pairs.')
    pairs = []
    for choice in choices:
        if (not isinstance(choice, list) or len(choice) != 2
                or isinstance(choice[0], bool)
                or not isinstance(choice[0], (str, int, float))
                or (isinstance(choice[0], float) and not math.isfinite(choice[0]))
                or not isinstance(choice[1], str)):
            raise ValueError('Each choice must be a [rating, description] pair, '
                             'such as ["**", "Medium"]; %s is not.' % json.dumps(choice))
        pairs.append((str(choice[0]), choice[1]))
    ratings = [rating for rating, _ in pairs]
    if len(set(ratings)) != len(ratings):
        raise ValueError('Each rating may only be listed once.')
    return pairs

def validate_difficulty_choices(value):
    try:
        parse_difficulty_choices(value)
    except ValueError as e:
        raise ValidationError(str(e))

class DifficultyChoicesField(JSONValidatedCharField):
    default_validators = [validate_difficulty_choices]

class TimeOfDayField(forms.CharField):
    """A time of day, picked with a time input and stored as 24-hour HH:MM.
       The control shows whatever the viewer's locale uses (AM/PM in the US).
    """

    widget = forms.TimeInput(attrs={'type': 'time'})
    default_validators = [RegexValidator(r'^([01]?\d|2[0-3]):[0-5]\d$',
                                         'Enter a time of day, such as 12:30.')]

    def prepare_value(self, value):
        # A time input shows nothing unless the hour is zero padded
        if isinstance(value, str) and re.match(r'^\d:\d\d$', value):
            return '0' + value
        return value

    def clean(self, value):
        return self.prepare_value(super().clean(value))


class MultilineCharField(forms.CharField):
    """A CharField for tag values that hold prose, shown as a small textarea."""
    widget = forms.Textarea(attrs={'rows': 2})

# Tag values that are chosen from a set of options rather than typed out.
#
# A tag's 'field' may be a callable instead of a form field instance.  The tag
# settings forms call it as field(key, program) while building the form, which
# is how a field whose choices come from the database, or from another form, is
# built without importing either at module level.

def _hideable_fields(form_class, use_labels=False):
    """The fields of *form_class* that admins are allowed to hide."""
    return [(name, (field.label or name) if use_labels else name)
            for name, field in form_class.declared_fields.items()
            if not field.required]


def _hide_fields_field(form_class, use_labels=False):
    """A two-column selector for the fields of *form_class* that can be hidden.

    Fields move between an 'Available' column (shown on the form) and a 'Chosen'
    column (hidden from it), which is easier to read and to change than a plain
    multiple select.  This is the admin's widget; it needs JS and CSS that the
    tag settings template loads, and is imported here rather than at module
    level so that importing tagdict doesn't pull in the admin app.
    """
    from django.contrib.admin.widgets import FilteredSelectMultiple
    return forms.MultipleChoiceField(
        choices=_hideable_fields(form_class, use_labels=use_labels),
        widget=FilteredSelectMultiple('fields to hide', is_stacked=False))


def profile_hide_fields_field(form_class_name):
    def field(key, program):
        from esp.users.forms import user_profile
        return _hide_fields_field(getattr(user_profile, form_class_name))
    return field


def teacherreg_hide_fields_field(key, program):
    from esp.program.modules.forms.teacherreg import TeacherClassRegForm
    return _hide_fields_field(TeacherClassRegForm, use_labels=True)


def record_types_field(key, program):
    from esp.users.models import RecordType
    return forms.MultipleChoiceField(choices=list(RecordType.desc()))


def finaid_form_fields_field(key, program):
    """The Financial Aid Request fields that the form can be limited to."""
    from esp.program.models import FinancialAidRequest
    return forms.MultipleChoiceField(
        choices=[(f.name, f.name) for f in FinancialAidRequest._meta.fields
                 if f.editable and not f.auto_created])


def survey_filter_field(user_type):
    """The sets of users a program's modules define, e.g. 'class_submitted'."""
    def field(key, program):
        labels = getattr(program, user_type + 'Desc')()
        return forms.MultipleChoiceField(
            choices=[(name, labels.get(name, name))
                     for name in getattr(program, user_type + 's')(True)])
    return field


def class_category_field(key, program):
    from esp.program.models import ClassCategories
    return forms.ChoiceField(
        choices=[('', '---------')] +
                [(str(cat.id), '%s (%s)' % (cat.category, cat.symbol))
                 for cat in ClassCategories.objects.all().order_by('category')])


class AnyOrNamesMultipleChoiceField(forms.MultipleChoiceField):
    """A multiple choice field where picking *any_value* means 'all of them'."""

    def __init__(self, any_value='*', **kwargs):
        self.any_value = any_value
        super().__init__(**kwargs)

    def clean(self, value):
        value = super().clean(value)
        return [self.any_value] if self.any_value in value else value


def registration_type_field(key, program):
    """Registration types other than 'Enrolled', which is always included.

    'All' is a sentinel that RegistrationTypeController expands to every
    registration type, so it is offered alongside the individual ones.
    """
    from esp.program.models import RegistrationType
    names = RegistrationType.objects.exclude(name__in=['Enrolled', 'All'])
    return AnyOrNamesMultipleChoiceField(
        any_value='All',
        choices=[('All', 'All registration types')] +
                [(name, name) for name in
                 names.order_by('name').values_list('name', flat=True).distinct()])


def extra_cost_items_field(key, program):
    """The program's extra cost items, which exclude program admission."""
    from esp.accounting.controllers import ProgramAccountingController
    pac = ProgramAccountingController(program)
    items = pac.get_lineitemtypes(include_donations=False).exclude(
        text__in=pac.admission_items)
    return AnyOrNamesMultipleChoiceField(
        choices=[('*', 'Any extra cost item')] +
                [(item.text, item.text) for item in items])


class MonthDayWidget(forms.SelectDateWidget):
    """A SelectDateWidget without the year, for a date whose year is ignored.

    The year is still submitted, so the value stays a full date; it is just not
    something the admin is asked to pick.
    """

    def __init__(self, year=None, **kwargs):
        self.year = year or datetime.date.today().year
        super().__init__(years=[self.year], **kwargs)

    def get_context(self, name, value, attrs):
        context = super().get_context(name, value, attrs)
        context['widget']['subwidgets'] = [
            subwidget for subwidget in context['widget']['subwidgets']
            if subwidget['name'] != self.year_field % name]
        return context

    def value_from_datadict(self, data, files, name):
        # The year isn't rendered, so supply it rather than read it back
        data = data.copy()
        data[self.year_field % name] = str(self.year)
        return super().value_from_datadict(data, files, name)


# A path on this site: no second leading slash or backslash, which browsers
# read as a protocol-relative URL, and nothing that could break out of an href
_PAGE_PATH = re.compile(r'^/(?![/\\])[^\s"\'<>\\]*$')


def validate_page_url(value):
    """Require a path starting with '/', or a full http(s) URL."""
    if _PAGE_PATH.match(value):
        return
    try:
        URLValidator(schemes=['http', 'https'])(value)
    except ValidationError:
        raise ValidationError('Enter a path starting with "/" '
                              '(e.g. /learn/index.html) or a full http(s) URL.')


def validate_catalog_sort_fields(value):
    """Reject catalog sort fields that the catalog can't order classes by."""
    from esp.program.models.class_ import (
        CATALOG_UNSORTABLE_FIELDS, parse_catalog_sort_fields, unresolvable_catalog_sort_fields)
    order_args = parse_catalog_sort_fields(value)
    unsortable = [field.lstrip('-') for field in order_args
                  if field.lstrip('-') in CATALOG_UNSORTABLE_FIELDS]
    if unsortable:
        raise ValidationError(
            'The catalog cannot be sorted by %s.' % ', '.join(unsortable))
    unresolvable = unresolvable_catalog_sort_fields(order_args)
    if unresolvable:
        raise ValidationError(
            'The catalog cannot be sorted by %s: no such field.' % ', '.join(unresolvable))


def on_fruitsalad_theme(key, program):
    """Whether the site is on the theme whose own settings these are."""
    from esp.themes.controllers import ThemeController
    return ThemeController().get_current_theme() == 'fruitsalad'


def is_visible(tag_info, key, program=None):
    """Whether a tag's setting applies right now (see 'visible_if' above)."""
    visible_if = tag_info.get('visible_if')
    return visible_if is None or visible_if(key, program)


def initial_choices(value, json_list=False):
    """Split a stored tag value into the list a multiple choice field wants."""
    if json_list:
        try:
            value = json.loads(value)
        except ValueError:
            return []
        return value if isinstance(value, list) else []
    return [choice.strip() for choice in value.split(',') if choice.strip()]


def join_choices(values, json_list=False):
    """Turn a multiple choice value back into the string stored in the tag."""
    if not values:
        return ""
    return json.dumps(values) if json_list else ",".join(values)


def preserve_current_choice(field, value):
    """Keep a stored value selectable when *field* no longer offers it.

    Choices can come from the database or from another form, so a value that
    was valid when it was set may not be offered any more.  Without this, the
    next save of the settings page would silently drop it.
    """
    if not isinstance(field, forms.ChoiceField):
        return
    values = value if isinstance(value, list) else [value]
    offered = {choice[0] for choice in field.choices}
    extra = [(val, '%s (current value)' % val)
             for val in values if val and val not in offered]
    if extra:
        field.choices = list(field.choices) + extra


# Lists of all tags used anywhere in the codebase
# Populated by hand, so don't be too surprised if something is missing

# Format:
#   'key': {
#       'is_boolean': is tag used with getBooleanTag? (boolean),
#       'help_text': 'some help text for admins',
#       'default': default value (normally a string or None, but can be a boolean if is_boolean is True or some other type if a custom field is set below),
#       'category': 'category name' (see dictionary at the bottom of this file),
#       'is_setting': show on tag settings page? (boolean),
#       (optional) 'field': a django form field instance (e.g. forms.IntegerField()),
#                  or a callable taking (key, program) that returns one, for
#                  choices that aren't known when this module is imported,
#       (optional) 'json_list': store a multiple choice value as a JSON list
#                  instead of a comma-separated one? (boolean),
#       (optional) 'visible_if': a callable taking (key, program) that says
#                  whether the setting applies right now; when it doesn't, the
#                  tag is left off the settings page and its value is left alone
#   }

# Any tag used with Tag.getTag()
# or Tag.getBooleanTag() with no program argument
all_global_tags = {
    'teacherreg_custom_forms': {
        'is_boolean': False,
        'help_text': 'JSON list of names of teacher registration custom forms to include in the class registration form',
        'default': None,
        'category': 'teach',
        'is_setting': True,
        'field': JSONValidatedCharField(),
    },
    'allow_global_restypes': {
        'is_boolean': True,
        'help_text': 'Include global resource types in the manage resources and teacher registration options',
        'default': False,
        'category': 'teach',
        'is_setting': True,
    },
    'fruitsalad_sounds': {
        'is_boolean': True,
        'help_text': 'Play sounds when the user enters cheat codes and hovers over elements in the Fruitsalad theme (just for fun)',
        'default': False,
        'category': 'theme',
        'is_setting': True,
        'visible_if': on_fruitsalad_theme,
    },
    'full_group_name': {
        'is_boolean': False,
        'help_text': 'For places that demand an official-sounding name for the group that goes beyond the INSTITUTION_NAME and ORGANIZATION_SHORT_NAME settings.',
        'default': None,
        'category': 'manage',
        'is_setting': True,
    },
    'nearly_full_threshold': {
        'is_boolean': False,
        'help_text': 'Fraction (as a decimal) of section capacity that determines if a class is \'nearly full\'',
        'default': Decimal(0.75),
        'category': 'teach',
        'is_setting': True,
        'field': forms.DecimalField(min_value=Decimal(0.00), max_value=Decimal(1.00), decimal_places=2),
    },
    'use_class_size_optimal': {
        'is_boolean': True,
        'help_text': 'Should teachers be asked for an optimal class size (instead of maximum size)? Must be set to True for optimal class size options in the class registration module info to have any effect.',
        'default': False,
        'category': 'teach',
        'is_setting': True,
    },
    'teacherreg_difficulty_choices': {
        'is_boolean': False,
        'help_text': 'This controls the choices of the \'Difficulty\' field on the class creation/editing form, and the difficulty filter and descriptions in the catalog. This should be a JSON-formatted list of [rating, description] pairs, each with a different rating. Example: [[1, "Easy"], [2, "Medium"], [3, "Hard"]]',
        'default': json.dumps(DEFAULT_DIFFICULTY_CHOICES),
        'category': 'teach',
        'is_setting': True,
        'field': DifficultyChoicesField(),
    },
    'class_style_choices': {
        'is_boolean': False,
        'help_text': 'If set, adds a \'class style\' field to the class creation form. Options are set with the tag, with the value in the JSON format, where the first element of each list is the value stored in the database, and the second value is the option shown on the form (e.g. [["Lecture", "Lecture Style Class"], ["Seminar", "Seminar Style Class"]])',
        'default': None,
        'category': 'teach',
        'is_setting': True,
        'field': JSONValidatedCharField(),
    },
    'volunteer_tshirt_options': {
        'is_boolean': True,
        'help_text': 'Should the volunteer form include t-shirt fields (size and type)?',
        'default': False,
        'category': 'volunteer',
        'is_setting': True,
    },
    'volunteer_tshirt_type_selection': {
        'is_boolean': True,
        'help_text': 'Should the volunteer form include the t-shirt type field?',
        'default': False,
        'category': 'volunteer',
        'is_setting': True,
    },
    'volunteer_shirt_sizes': {
        'is_boolean': False,
        'help_text': 'Comma-separated list of shirt size options for volunteers',
        'default': 'XS, S, M, L, XL, XXL',
        'category': 'volunteer',
        'is_setting': True,
    },
    'volunteer_allow_comments': {
        'is_boolean': True,
        'help_text': 'Should the volunteer form include a comments field?',
        'default': False,
        'category': 'volunteer',
        'is_setting': True,
    },
    'min_available_timeslots': {
        'is_boolean': False,
        'help_text': 'If set, requires teachers to offer availability for at least this many timeslots before allowing them to proceed to registering a class. (Needs to be a plain integer of 0 or higher.)',
        'default': None,
        'category': 'teach',
        'is_setting': True,
        'field': forms.IntegerField(min_value=0),
    },
    'availability_group_timeslots': {
        'is_boolean': True,
        'help_text': 'Should timeslots be grouped into contiguous blocks in the availability interface?',
        'default': True,
        'category': 'teach',
        'is_setting': True,
    },
    'group_phone_number': {
        'is_boolean': False,
        'help_text': 'Phone number that will be displayed on nametags and room rosters',
        'default': None,
        'category': 'manage',
        'is_setting': True,
        'field': forms.CharField(validators=[RegexValidator(r'^(\+\d{1,2}\s?)?1?\-?\.?\s?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}$', 'Enter a valid phone number.')])
    },
    'finaid_form_fields': {
        'is_boolean': False,
        'help_text': 'Select the Financial Aid Request field(s) to include in the form (all fields are shown if none are selected)',
        'default': None,
        'category': 'learn',
        'is_setting': True,
        'field': finaid_form_fields_field,
    },
    'onsite_classlist_min_refresh': {
        'is_boolean': False,
        'help_text': 'Maximum refresh speed for the onsite classlist to avoid server overload (in seconds).',
        'default': '10',
        'category': 'onsite',
        'is_setting': True,
        'field': forms.IntegerField(min_value=1),
    },
    'onsite_classchange_grid_refresh': {
        'is_boolean': False,
        'help_text': 'How often the onsite class changes grid automatically refreshes its data (in seconds). Lower values increase server load, especially when several admins have the grid open.',
        'default': '30',
        'category': 'onsite',
        'is_setting': True,
        'field': forms.IntegerField(min_value=10),
    },
    'onsite_show_paid_field': {
        'is_boolean': True,
        'help_text': 'Should the onsite registration form include a "paid in full" checkbox?',
        'default': True,
        'category': 'onsite',
        'is_setting': True,
    },
    'oktimes_collapse': {
        'is_boolean': True,
        'help_text': 'Collapse feasible start times into a single column in the Viable Times Spreadsheet?',
        'default': False,
        'category': 'manage',
        'is_setting': True,
    },
    'qsd_display_date_author': {
        'is_boolean': False,
        'help_text': 'Specifies whether to display \'Last modified by [author] on [date] at [time].\' at the bottom of all website pages for non-admins.',
        'default': 'Both',
        'category': 'manage',
        'is_setting': True,
        'field': forms.ChoiceField(choices=[('Both', 'Display author, date, and time'), ('Date', 'Display the date and time but not the author'), ('None', 'Display nothing')]),
    },
    'current_theme_name': {
        'is_boolean': False,
        'help_text': 'The name of the current website theme (should only be modified via the theme settings page)',
        'default': 'default',
        'category': 'theme',
        'is_setting': False,
    },
    'prev_theme_customization': {
        'is_boolean': False,
        'help_text': 'The name of the previous website theme (should only be modified via the theme settings page)',
        'default': 'None',
        'category': 'theme',
        'is_setting': False,
    },
    'current_theme_params': {
        'is_boolean': False,
        'help_text': 'The current theme parameters (should only be modified via the theme settings page)',
        'default': '{}',
        'category': 'theme',
        'is_setting': False,
    },
    'theme_template_control': {
        'is_boolean': False,
        'help_text': 'The current theme settings (should only be modified via the theme settings page)',
        'default': '{}',
        'category': 'theme',
        'is_setting': False,
    },
    'current_theme_palette': {
        'is_boolean': False,
        'help_text': 'The current theme palette (should only be modified via the theme settings page)',
        'default': '{}',
        'category': 'theme',
        'is_setting': False,
    },
    'bootswatch_theme': {
        'is_boolean': False,
        'help_text': 'The Bootswatch skin applied to the current SCSS theme (empty string means no skin)',
        'default': '',
        'category': 'theme',
        'is_setting': False,
    },
    'request_student_phonenum': {
        'is_boolean': True,
        'help_text': 'Whether to request a student home phone number',
        'default': True,
        'category': 'learn',
        'is_setting': True,
    },
    'require_student_phonenum': {
        'is_boolean': True,
        'help_text': 'Whether to require a student phone (home or cell) number',
        'default': True,
        'category': 'learn',
        'is_setting': True,
    },
    'allow_change_grade_level': {
        'is_boolean': True,
        'help_text': 'Should students be allowed to change their grade level in the profile form?',
        'default': False,
        'category': 'learn',
        'is_setting': True,
    },
    'show_studentrep_application': {
        'is_boolean': False,
        'help_text': 'Should the student rep application be shown as part of the student profile, and if so, with an explanation textbox?',
        'default': None,
        'category': 'learn',
        'is_setting': True,
        'field': forms.ChoiceField(choices=[('', 'Do not show the student rep application'),
                                            ('yes', 'Show it, with an explanation box'),
                                            ('no_expl', 'Show it, without an explanation box')]),
    },
    'show_student_tshirt_size_options': {
        'is_boolean': True,
        'help_text': 'Show shirt size field in the student profile?',
        'default': False,
        'category': 'learn',
        'is_setting': True,
    },
    'studentinfo_shirt_type_selection': {
        'is_boolean': True,
        'help_text': 'Show shirt type field in the student profile?',
        'default': False,
        'category': 'learn',
        'is_setting': True,
    },
    'student_shirt_sizes': {
        'is_boolean': False,
        'help_text': 'Comma-separated list of shirt size options for students',
        'default': 'XS, S, M, L, XL, XXL',
        'category': 'learn',
        'is_setting': True,
    },
    'show_student_vegetarianism_options': {
        'is_boolean': True,
        'help_text': 'Ask students about their dietary restrictions as part of the student profile?',
        'default': False,
        'category': 'learn',
        'is_setting': True,
    },
    'food_choices': {
        'is_boolean': False,
        'help_text': 'Comma-separated list of food choices for students (requires \'show_student_vegetarianism_options\' to be enabled)',
        'default': 'Anything, Vegetarian, Vegan',
        'category': 'learn',
        'is_setting': True,
    },
    'show_student_graduation_years_not_grades': {
        'is_boolean': True,
        'help_text': 'List graduation years rather than grade numbers in the student profile?',
        'default': False,
        'category': 'learn',
        'is_setting': True,
    },
    'ask_student_about_post_hs_plans': {
        'is_boolean': True,
        'help_text': 'Ask in the student profile about a student\'s post-high-school plans (go to college, go to trade school, get a job, etc)? (deprecated)',
        'default': False,
        'category': 'learn',
        'is_setting': False,
    },
    'ask_student_about_transportation_to_program': {
        'is_boolean': True,
        'help_text': 'Ask in the student profile about how the student is going to get to the upcoming program?',
        'default': False,
        'category': 'learn',
        'is_setting': True,
    },
    'student_medical_needs': {
        'is_boolean': True,
        'help_text': 'Show students a text box where they can enter \'special medical needs\' in the student profile?',
        'default': False,
        'category': 'learn',
        'is_setting': True,
    },
    'require_school_field': {
        'is_boolean': True,
        'help_text': 'Should the \'School\' field be required in the student profile form?',
        'default': False,
        'category': 'learn',
        'is_setting': True,
    },
    'teacherinfo_shirt_options': {
        'is_boolean': True,
        'help_text': 'Include t-shirt fields (size and type) on the teacher profile form?',
        'default': True,
        'category': 'teach',
        'is_setting': True,
    },
    'teacherinfo_shirt_type_selection': {
        'is_boolean': True,
        'help_text': 'Include the t-shirt type field on the teacher profile form? (overrides \'teacherinfo_shirt_options\')',
        'default': True,
        'category': 'teach',
        'is_setting': True,
    },
    'teacher_shirt_sizes': {
        'is_boolean': False,
        'help_text': 'Comma-separated list of shirt size options for teachers',
        'default': 'XS, S, M, L, XL, XXL',
        'category': 'teach',
        'is_setting': True,
    },
    'teacher_profile_hide_fields': {
        'is_boolean': False,
        'help_text': 'Select the field(s) to hide in the teacher profile form (only fields that are not required may be hidden)',
        'default': '',
        'category': 'teach',
        'is_setting': True,
        'field': profile_hide_fields_field('TeacherProfileForm'),
    },
    'student_profile_hide_fields': {
        'is_boolean': False,
        'help_text': 'Select the field(s) to hide in the student profile form (only fields that are not required may be hidden)',
        'default': '',
        'category': 'learn',
        'is_setting': True,
        'field': profile_hide_fields_field('StudentProfileForm'),
    },
    'student_profile_show_guardian_info': {
        'is_boolean': True,
        'help_text': 'Should the student profile form ask for parent/guardian contact information?',
        'default': True,
        'category': 'learn',
        'is_setting': True,
    },
    'volunteer_profile_hide_fields': {
        'is_boolean': False,
        'help_text': 'Select the field(s) to hide in the volunteer profile form (only fields that are not required may be hidden)',
        'default': '',
        'category': 'volunteer',
        'is_setting': True,
        'field': profile_hide_fields_field('VolunteerProfileForm'),
    },
    'educator_profile_hide_fields': {
        'is_boolean': False,
        'help_text': 'Select the field(s) to hide in the educator profile form (only fields that are not required may be hidden)',
        'default': '',
        'category': 'teach',
        'is_setting': True,
        'field': profile_hide_fields_field('EducatorProfileForm'),
    },
    'guardian_profile_hide_fields': {
        'is_boolean': False,
        'help_text': 'Select the field(s) to hide in the guardian profile form (only fields that are not required may be hidden)',
        'default': '',
        'category': 'learn',
        'is_setting': True,
        'field': profile_hide_fields_field('GuardianProfileForm'),
    },
    'student_grade_options': {
        'is_boolean': False,
        'help_text': 'A JSON list of grade choices that can be used to override the defaults',
        'default': '[7,8,9,10,11,12]',
        'category': 'learn',
        'is_setting': True,
        'field': JSONValidatedCharField(),
    },
    'user_types': {
        'is_boolean': False,
        'help_text': 'A JSON list of user types that can be used to override the defaults',
        'default': '[["Student", {"label": "Student (up through 12th grade)", "profile_form": "StudentProfileForm"}],["Teacher", {"label": "Volunteer Teacher", "profile_form": "TeacherProfileForm"}],["Guardian", {"label": "Guardian of Student", "profile_form": "GuardianProfileForm"}],["Educator", {"label": "K-12 Educator", "profile_form": "EducatorProfileForm"}],["Volunteer", {"label": "Onsite Volunteer", "profile_form": "VolunteerProfileForm"}]]',
        'category': 'manage',
        'is_setting': True,
        'field': JSONValidatedCharField(),
    },
    'student_profile_gender_field': {
        'is_boolean': True,
        'help_text': 'Ask about student gender in profile form?',
        'default': False,
        'category': 'learn',
        'is_setting': True,
    },
    'student_profile_pronoun_field': {
        'is_boolean': True,
        'help_text': "Ask about student's preferred pronouns in profile form (and display their pronouns in various printables)?",
        'default': False,
        'category': 'learn',
        'is_setting': True,
    },
    'teacher_profile_pronoun_field': {
        'is_boolean': True,
        'help_text': "Ask about teacher's preferred pronouns in profile form (and display their pronouns in various printables)?",
        'default': False,
        'category': 'teach',
        'is_setting': True,
    },
    'ask_about_duplicate_accounts': {
        'is_boolean': True,
        'help_text': 'Before creating an account for an email address already in the database, ask if the user wants to log into an existing account instead',
        'default': True,
        'category': 'manage',
        'is_setting': True,
    },
    'require_email_validation': {
        'is_boolean': True,
        'help_text': 'Require users to click on a link in an e-mail sent to their account, before they can use their account?',
        'default': False,
        'category': 'manage',
        'is_setting': True,
    },
    'automatic_registration_redirect': {
        'is_boolean': True,
        'help_text': 'If student/teacher registration is open for exactly one program, redirect to registration after account creation',
        'default': True,
        'category': 'manage',
        'is_setting': True,
    },
    'text_messages_to_students': {
        'is_boolean': True,
        'help_text': 'Ask students if they want to receive text messages about the program, in the student profile',
        'default': False,
        'category': 'learn',
        'is_setting': True,
    },
    'local_state': {
        'is_boolean': False,
        'help_text': 'The default value for state fields in the profile form',
        'default': None,
        'category': 'manage',
        'is_setting': True,
        'field': forms.ChoiceField(required=True, choices=list(zip(_states, _states)))
    },
    'teacher_address_required': {
        'is_boolean': True,
        'help_text': 'Is an address required for a teacher profile?',
        'default': False,
        'category': 'teach',
        'is_setting': True,
    },
    'random_constraints': {
        'is_boolean': False,
        'help_text': 'Constraints for /random in a JSON dictionary (e.g. {"bad_program_names": ["Delve", "SATPrep", "9001", "Test"], "bad_titles": ["Lunch Period"]})',
        'default': '{}',
        'category': 'manage',
        'is_setting': True,
        'field': JSONValidatedCharField(),
    },
    'admin_home_page': {
        'is_boolean': False,
        'help_text': 'The page to which admins get redirected after logging in (a path starting with "/", or a full URL)',
        'default': None,
        'category': 'manage',
        'is_setting': True,
        'field': forms.CharField(validators=[validate_page_url]),
    },
    'teacher_home_page': {
        'is_boolean': False,
        'help_text': 'The page to which teachers get redirected after logging in (a path starting with "/", or a full URL)',
        'default': "/teach/index.html",
        'category': 'teach',
        'is_setting': True,
        'field': forms.CharField(validators=[validate_page_url]),
    },
    'student_home_page': {
        'is_boolean': False,
        'help_text': 'The page to which students get redirected after logging in (a path starting with "/", or a full URL)',
        'default': "/learn/index.html",
        'category': 'learn',
        'is_setting': True,
        'field': forms.CharField(validators=[validate_page_url]),
    },
    'default_restypes': {
        'is_boolean': False,
        'help_text': 'A JSON list of the resource types (by name) to create when making a new program',
        'default': None,
        'category': 'manage',
        'is_setting': True,
        'field': JSONValidatedCharField(),
    },
    'google_analytics_id': {
        'is_boolean': False,
        'help_text': 'A <a href="https://support.google.com/analytics/answer/12270356?hl=en" target="_blank">measurement ID</a> for a <a href="https://developers.google.com/analytics" target="_blank">Google Analytics</a> property. The format of a measurement ID in Google Analytics 4 is "G-" followed by a combination of numbers and letters, such as "G-PSW1MY7HB4". Setting this value will enable the passing of traffic data to Google Analytics.',
        'default': '',
        'category': 'manage',
        'is_setting': True,
        'field': forms.CharField(validators=[RegexValidator(r'^[A-Za-z]{1,4}-[A-Za-z0-9-]+$',
                                                   'Enter a measurement ID, such as G-PSW1MY7HB4.')]),
    },
    'shirt_types': {
        'is_boolean': False,
        'help_text': 'Comma-separated list of shirt type options',
        'default': 'Straight cut, Fitted cut',
        'category': 'manage',
        'is_setting': True,
    },
    'grade_increment_date': {
        'is_boolean': False,
        'help_text': 'When should students\' grades rollover/increment? (the year is ignored)',
        'default': datetime.date(datetime.date.today().year, 7, 31),
        'category': 'learn',
        'is_setting': True,
        'field': forms.DateField(widget=MonthDayWidget()),
    },
    'current_theme_version': {
        'is_boolean': False,
        'help_text': 'A random hexadecimal string to force browser refreshing of theme files',
        'default': "8daf9a",
        'category': 'theme',
        'is_setting': False,
    },
    'current_logo_version': {
        'is_boolean': False,
        'help_text': 'A random hexadecimal string to force browser refreshing of the logo file',
        'default': "8daf9a",
        'category': 'theme',
        'is_setting': False,
    },
    'current_header_version': {
        'is_boolean': False,
        'help_text': 'A random hexadecimal string to force browser refreshing of the header file',
        'default': "8daf9a",
        'category': 'theme',
        'is_setting': False,
    },
    'current_favicon_version': {
        'is_boolean': False,
        'help_text': 'A random hexadecimal string to force browser refreshing of the favicon file',
        'default': "8daf9a",
        'category': 'theme',
        'is_setting': False,
    },
    'hide_empty_categories': {
        'is_boolean': True,
        'help_text': 'Should categories with no classes be hidden in the catalog? (this includes when filtering)',
        'default': True,
        'category': 'learn',
        'is_setting': True,
    },
    'contact_form_enabled': {
        'is_boolean': True,
        'help_text': 'Should the contact form at /contact/contact be enabled?',
        'default': False,
        'category': 'manage',
        'is_setting': True,
    },
}

# Any tag used with Tag.getProgramTag()
# or Tag.getBooleanTag() with a program argument
all_program_tags = {
    'increment_default_grade_levels': {
        'is_boolean': True,
        'help_text': 'Consider all students to be one grade level higher (useful for summer programs)',
        'default': False,
        'category': 'learn',
        'is_setting': True,
    },
    'open_class_category': {
        'is_boolean': False,
        'help_text': 'Class category used for open classes (classes for which students don\'t register in advance)',
        'default': None,
        'category': 'learn',
        'is_setting': True,
        'field': class_category_field,
    },
    'sibling_discount': {
        'is_boolean': False,
        'help_text': 'The monetary value of the sibling discount',
        'default': Decimal(0.00),
        'category': 'learn',
        'is_setting': False, # This is already included in the program settings
        'field': forms.DecimalField(min_value=Decimal(0.00), decimal_places=2),
    },
    'catalog_sort_fields': {
        'is_boolean': False,
        'help_text': 'A comma-separated list of fields by which to sort the course catalog (e.g. \'category__symbol\', \'category__category\', \'earliest_start\', \'_num_students\', \'id\'). Use \'earliest_start\' for time-based sorting; legacy \'sections__meeting_times__start\' and \'timeblock\' values are automatically translated. \'media_count\', \'_index_qsd\', \'_studentapps_count\' and fields that don\'t exist are rejected. If the first field is a category field, the catalog\'s category headings follow it.',
        'default': 'category__symbol',
        'category': 'manage',
        'is_setting': True,
        'field': forms.CharField(validators=[validate_catalog_sort_fields]),
    },
    'separate_catalog_pages': {
        'is_boolean': True,
        'help_text': 'Show category-specific catalog pages instead of a single combined catalog page.',
        'default': False,
        'category': 'learn',
        'is_setting': True,
    },
    'multiweek_schedule': {
        'is_boolean': True,
        'help_text': 'Expand recurring/multi-date class sections into one row per meeting date on printable student and teacher schedules (useful for multi-week programs).',
        'default': False,
        'category': 'manage',
        'is_setting': True,
    },
    # These help_text tags are in order of the fields in TeacherClassRegForm
    'teacherreg_help_text_title': {
        'is_boolean': False,
        'help_text': 'If set, overrides the help text for the class registration title field',
        'default': None,
        'category': 'class',
        'is_setting': True,
        'field': MultilineCharField(),
    },
    'teacherreg_help_text_category': {
        'is_boolean': False,
        'help_text': 'If set, overrides the help text for the class registration category field',
        'default': None,
        'category': 'class',
        'is_setting': True,
        'field': MultilineCharField(),
    },
    'teacherreg_help_text_class_info': {
        'is_boolean': False,
        'help_text': 'If set, overrides the help text for the class registration class info field',
        'default': None,
        'category': 'class',
        'is_setting': True,
        'field': MultilineCharField(),
    },
    'teacherreg_help_text_prereqs': {
        'is_boolean': False,
        'help_text': 'If set, overrides the help text for the class registration prerequisites field',
        'default': None,
        'category': 'class',
        'is_setting': True,
        'field': MultilineCharField(),
    },
    'teacherreg_help_text_duration': {
        'is_boolean': False,
        'help_text': 'If set, overrides the help text for the class registration duration field',
        'default': None,
        'category': 'class',
        'is_setting': True,
        'field': MultilineCharField(),
    },
    'teacherreg_help_text_num_sections': {
        'is_boolean': False,
        'help_text': 'If set, overrides the help text for the class registration number of sections field',
        'default': None,
        'category': 'class',
        'is_setting': True,
        'field': MultilineCharField(),
    },
    'teacherreg_help_text_session_count': {
        'is_boolean': False,
        'help_text': 'If set, overrides the help text for the class registration session count field',
        'default': None,
        'category': 'class',
        'is_setting': True,
        'field': MultilineCharField(),
    },
    'teacherreg_help_text_grade_range': {
        'is_boolean': False,
        'help_text': 'If set, overrides the help text for the class registration grade range field',
        'default': None,
        'category': 'class',
        'is_setting': True,
        'field': MultilineCharField(),
    },
    'teacherreg_help_text_grade_min': {
        'is_boolean': False,
        'help_text': 'If set, overrides the help text for the class registration minimum grade field',
        'default': None,
        'category': 'class',
        'is_setting': True,
        'field': MultilineCharField(),
    },
    'teacherreg_help_text_grade_max': {
        'is_boolean': False,
        'help_text': 'If set, overrides the help text for the class registration maximum grade field',
        'default': None,
        'category': 'class',
        'is_setting': True,
        'field': MultilineCharField(),
    },
    'teacherreg_help_text_class_size_max': {
        'is_boolean': False,
        'help_text': 'If set, overrides the help text for the class registration class size max field',
        'default': None,
        'category': 'class',
        'is_setting': True,
        'field': MultilineCharField(),
    },
    'teacherreg_help_text_class_size_optimal': {
        'is_boolean': False,
        'help_text': 'If set, overrides the help text for the class registration class size optimal field',
        'default': None,
        'category': 'class',
        'is_setting': True,
        'field': MultilineCharField(),
    },
    'teacherreg_help_text_optimal_class_size_range': {
        'is_boolean': False,
        'help_text': 'If set, overrides the help text for the class registration optimal class size range field',
        'default': None,
        'category': 'class',
        'is_setting': True,
        'field': MultilineCharField(),
    },
    'teacherreg_help_text_allowable_class_size_ranges': {
        'is_boolean': False,
        'help_text': 'If set, overrides the help text for the class registration allowable class size ranges field',
        'default': None,
        'category': 'class',
        'is_setting': True,
        'field': MultilineCharField(),
    },
    'teacherreg_help_text_class_style': {
        'is_boolean': False,
        'help_text': 'If set, overrides the help text for the class registration class style field',
        'default': None,
        'category': 'class',
        'is_setting': True,
        'field': MultilineCharField(),
    },
    'teacherreg_help_text_hardness_rating': {
        'is_boolean': False,
        'help_text': 'If set, overrides the help text for the class registration difficulty field',
        'default': None,
        'category': 'class',
        'is_setting': True,
        'field': MultilineCharField(),
    },
    'teacherreg_help_text_allow_lateness': {
        'is_boolean': False,
        'help_text': 'If set, overrides the help text for the class registration punctuality field',
        'default': None,
        'category': 'class',
        'is_setting': True,
        'field': MultilineCharField(),
    },
    'teacherreg_help_text_requested_room': {
        'is_boolean': False,
        'help_text': 'If set, overrides the help text for the class registration requested room field',
        'default': None,
        'category': 'class',
        'is_setting': True,
        'field': MultilineCharField(),
    },
    'teacherreg_help_text_requested_special_resources': {
        'is_boolean': False,
        'help_text': 'If set, overrides the help text for the class registration special requests field',
        'default': None,
        'category': 'class',
        'is_setting': True,
        'field': MultilineCharField(),
    },
    'teacherreg_help_text_purchase_requests': {
        'is_boolean': False,
        'help_text': 'If set, overrides the help text for the class registration purchase requests field',
        'default': None,
        'category': 'class',
        'is_setting': True,
        'field': MultilineCharField(),
    },
    'teacherreg_help_text_message_for_directors': {
        'is_boolean': False,
        'help_text': 'If set, overrides the help text for the class registration message for directors field',
        'default': None,
        'category': 'class',
        'is_setting': True,
        'field': MultilineCharField(),
    },
    # These label tags are in order of the fields in TeacherClassRegForm
    'teacherreg_label_title': {
        'is_boolean': False,
        'help_text': 'If set, overrides the label for the class registration title field',
        'default': None,
        'category': 'class',
        'is_setting': True,
    },
    'teacherreg_label_category': {
        'is_boolean': False,
        'help_text': 'If set, overrides the label for the class registration category field',
        'default': None,
        'category': 'class',
        'is_setting': True,
    },
    'teacherreg_label_class_info': {
        'is_boolean': False,
        'help_text': 'If set, overrides the label for the class registration description field',
        'default': None,
        'category': 'class',
        'is_setting': True,
    },
    'teacherreg_label_prereqs': {
        'is_boolean': False,
        'help_text': 'If set, overrides the label for the class registration prerequisites field',
        'default': None,
        'category': 'class',
        'is_setting': True,
    },
    'teacherreg_label_duration': {
        'is_boolean': False,
        'help_text': 'If set, overrides the label for the class registration duration field',
        'default': None,
        'category': 'class',
        'is_setting': True,
    },
    'teacherreg_label_num_sections': {
        'is_boolean': False,
        'help_text': 'If set, overrides the label for the class registration number of sections field',
        'default': None,
        'category': 'class',
        'is_setting': True,
    },
    'teacherreg_label_session_count': {
        'is_boolean': False,
        'help_text': 'If set, overrides the label for the class registration session count field',
        'default': None,
        'category': 'class',
        'is_setting': True,
    },
    'teacherreg_label_grade_range': {
        'is_boolean': False,
        'help_text': 'If set, overrides the label for the class registration grade range field',
        'default': None,
        'category': 'class',
        'is_setting': True,
    },
    'teacherreg_label_grade_min': {
        'is_boolean': False,
        'help_text': 'If set, overrides the label for the class registration minimum grade field',
        'default': None,
        'category': 'class',
        'is_setting': True,
    },
    'teacherreg_label_grade_max': {
        'is_boolean': False,
        'help_text': 'If set, overrides the label for the class registration maximum grade field',
        'default': None,
        'category': 'class',
        'is_setting': True,
    },
    'teacherreg_label_class_size_max': {
        'is_boolean': False,
        'help_text': 'If set, overrides the label for the class registration class size max field',
        'default': None,
        'category': 'class',
        'is_setting': True,
    },
    'teacherreg_label_class_size_optimal': {
        'is_boolean': False,
        'help_text': 'If set, overrides the label for the class registration class size optimal field',
        'default': None,
        'category': 'class',
        'is_setting': True,
    },
    'teacherreg_label_optimal_class_size_range': {
        'is_boolean': False,
        'help_text': 'If set, overrides the label for the class registration optimal class size range field',
        'default': None,
        'category': 'class',
        'is_setting': True,
    },
    'teacherreg_label_allowable_class_size_ranges': {
        'is_boolean': False,
        'help_text': 'If set, overrides the label for the class registration allowable class size ranges field',
        'default': None,
        'category': 'class',
        'is_setting': True,
    },
    'teacherreg_label_class_style': {
        'is_boolean': False,
        'help_text': 'If set, overrides the label for the class registration class style field',
        'default': None,
        'category': 'class',
        'is_setting': True,
    },
    'teacherreg_label_hardness_rating': {
        'is_boolean': False,
        'help_text': 'If set, overrides the label for the class registration difficulty field',
        'default': None,
        'category': 'class',
        'is_setting': True,
    },
    'teacherreg_label_allow_lateness': {
        'is_boolean': False,
        'help_text': 'If set, overrides the label for the class registration punctuality field',
        'default': None,
        'category': 'class',
        'is_setting': True,
    },
    'teacherreg_label_requested_room': {
        'is_boolean': False,
        'help_text': 'If set, overrides the label for the class registration room request field',
        'default': None,
        'category': 'class',
        'is_setting': True,
    },
    'teacherreg_label_requested_special_resources': {
        'is_boolean': False,
        'help_text': 'If set, overrides the label for the class registration special requests field',
        'default': None,
        'category': 'class',
        'is_setting': True,
    },
    'teacherreg_label_purchase_requests': {
        'is_boolean': False,
        'help_text': 'If set, overrides the label for the class registration purchase requests field',
        'default': None,
        'category': 'class',
        'is_setting': True,
    },
    'teacherreg_label_message_for_directors': {
        'is_boolean': False,
        'help_text': 'If set, overrides the label for the class registration message for directors field',
        'default': None,
        'category': 'class',
        'is_setting': True,
    },
    'teacherreg_hide_fields': {
        'is_boolean': False,
        'help_text': 'Select the field(s) you want to hide from teachers during teacher registration (only fields that are not required may be hidden)',
        'default': None,
        'category': 'class',
        'is_setting': True,
        'field': teacherreg_hide_fields_field,
    },
    'teacherreg_default_min_grade': {
        'is_boolean': False,
        'help_text': 'The default minimum grade selected in the class creation/editing form',
        'default': None,
        'category': 'class',
        'is_setting': True,
        'field': forms.IntegerField(min_value=1),
    },
    'teacherreg_default_max_grade': {
        'is_boolean': False,
        'help_text': 'The default maximum grade selected in the class creation/editing form',
        'default': None,
        'category': 'class',
        'is_setting': True,
        'field': forms.IntegerField(min_value=1),
    },
    'teacherreg_default_class_size_max': {
        'is_boolean': False,
        'help_text': 'The default class size max in the class creation/editing form',
        'default': None,
        'category': 'class',
        'is_setting': True,
        'field': forms.IntegerField(min_value=1),
    },
    'moderatorreg_help_text_will_moderate': {
        'is_boolean': False,
        'help_text': 'If set, overrides the help text for the "Will you moderate?" field for the moderator registration form',
        'default': None,
        'category': 'moderate',
        'is_setting': True,
        'field': MultilineCharField(),
    },
    'moderatorreg_help_text_num_slots': {
        'is_boolean': False,
        'help_text': 'If set, overrides the help text for the "Number of timeslots?" field for the moderator registration form',
        'default': None,
        'category': 'moderate',
        'is_setting': True,
        'field': MultilineCharField(),
    },
    'moderatorreg_help_text_class_categories': {
        'is_boolean': False,
        'help_text': 'If set, overrides the help text for the class categories field for the moderator registration form',
        'default': None,
        'category': 'moderate',
        'is_setting': True,
        'field': MultilineCharField(),
    },
    'moderatorreg_help_text_comments': {
        'is_boolean': False,
        'help_text': 'If set, overrides the help text for the comments field for the moderator registration form',
        'default': None,
        'category': 'moderate',
        'is_setting': True,
        'field': MultilineCharField(),
    },
    'moderatorreg_label_will_moderate': {
        'is_boolean': False,
        'help_text': 'If set, overrides the label for the "Will you moderate?" field for the moderator registration form',
        'default': None,
        'category': 'moderate',
        'is_setting': True,
    },
    'moderatorreg_label_num_slots': {
        'is_boolean': False,
        'help_text': 'If set, overrides the label for the "Number of timeslots?" field for the moderator registration form',
        'default': None,
        'category': 'moderate',
        'is_setting': True,
    },
    'moderatorreg_label_class_categories': {
        'is_boolean': False,
        'help_text': 'If set, overrides the label for the class categories field for the moderator registration form',
        'default': None,
        'category': 'moderate',
        'is_setting': True,
    },
    'moderatorreg_label_comments': {
        'is_boolean': False,
        'help_text': 'If set, overrides the label for the comments field for the moderator registration form',
        'default': None,
        'category': 'moderate',
        'is_setting': True,
    },
    'stripe_settings': {
        'is_boolean': False,
        'help_text': 'Settings for the Stripe Credit Card Module (JSON dictionary with values for any number of the following keys: "donation_text" (invoice line item), "donation_options" (list of donation dollar amount options), "offer_donation" (boolean for whether to prompt for a donation to LU), and "invoice_prefix" (prefix for invoice line item)',
        'default': '{}',
        'category': 'learn',
        'is_setting': True,
        'field': JSONValidatedCharField(),
    },
    'learn_extraform_id': {
        'is_boolean': False,
        'help_text': 'Form ID of the custom form used for student registration',
        'default': None,
        'category': 'learn',
        'is_setting': False,
        'field': forms.IntegerField(min_value=1),
    },
    'teach_extraform_id': {
        'is_boolean': False,
        'help_text': 'Form ID of the custom form used for teacher registration',
        'default': None,
        'category': 'teach',
        'is_setting': False,
        'field': forms.IntegerField(min_value=1),
    },
    'donation_settings': {
        'is_boolean': False,
        'help_text': 'Settings for the Donation Module (JSON dictionary with values for any number of the following keys: "donation_text" (invoice line item) and "donation_options" (list of donation dollar amount options)',
        'default': '{}',
        'category': 'learn',
        'is_setting': True,
        'field': JSONValidatedCharField(),
    },
    'no_overlap_classes': {
        'is_boolean': False,
        'help_text': 'A list of classes that the Scheduling Check Module checks aren\'t overlapping. The tag should contain a dict of {"comment": [list,of,class,ids]}',
        'default': '{}',
        'category': 'manage',
        'is_setting': True,
        'field': JSONValidatedCharField(),
    },
    'special_classroom_types': {
        'is_boolean': False,
        'help_text': 'A dictionary mapping resource request type desired_value regexes to a list of classrooms (by resource ID)',
        'default': '{}',
        'category': 'manage',
        'is_setting': True,
        'field': JSONValidatedCharField(),
    },
    'collapse_full_classes': {
        'is_boolean': True,
        'help_text': 'Should full classes be collapsed in the catalog/student registration?',
        'default': True,
        'category': 'learn',
        'is_setting': True,
    },
    'friendly_times_with_date': {
        'is_boolean': True,
        'help_text': 'Should dates be included when displaying class details?',
        'default': False,
        'category': 'learn',
        'is_setting': True,
    },
    'grade_range_popup': {
        'is_boolean': True,
        'help_text': 'If selected grade min and grade max are at least 4 grades apart, show a popup for teachers',
        'default': True,
        'category': 'class',
        'is_setting': True,
    },
    'quiz_form_id': {
        'is_boolean': False,
        'help_text': 'The ID of the customform to associate with the Teacher Quiz Module',
        'default': None,
        'category': 'teach',
        'is_setting': False,
        'field': forms.IntegerField(min_value=1),
    },
    'display_registration_names': {
        'is_boolean': False,
        'help_text': 'Which registration types (in addition to "Enrolled") should be included in the inline student schedule?',
        'default': None,
        'category': 'learn',
        'is_setting': True,
        'field': registration_type_field,
        'json_list': True,
    },
    'program_size_by_grade': {
        'is_boolean': False,
        'help_text': 'A JSON dictionary specifying the program capacities for grades or grade ranges (e.g. {"7-8": 1000, "9": 300, "10-12": 1500})',
        'default': None,
        'category': 'learn',
        'is_setting': True,
        'field': JSONValidatedCharField(),
    },
    'grade_ranges': {
        'is_boolean': False,
        'help_text': 'JSON list of grade ranges that replace min and max grade options in teacher class reg (e.g. "[[7,9],[9,10],[9,12],[10,12],[11,12]]")',
        'default': None,
        'category': 'class',
        'is_setting': True,
        'field': JSONValidatedCharField(),
    },
    'studentschedule_show_empty_blocks': {
        'is_boolean': True,
        'help_text': 'Should student schedules include time slots for which students have no classes?',
        'default': False,
        'category': 'learn',
        'is_setting': True,
    },
    'student_lottery_run': {
        'is_boolean': True,
        'help_text': 'Has the Phase Zero Student Lottery been run?',
        'default': False,
        'category': 'learn',
        'is_setting': False,
    },
    'formstack_id': {
        'is_boolean': False,
        'help_text': 'Formstack form ID for the Formstack MedLiab Module',
        'default': None,
        'category': 'learn',
        'is_setting': True,
    },
    'formstack_viewkey': {
        'is_boolean': False,
        'help_text': 'Formstack form viewing key for the Formstack MedLiab Module',
        'default': None,
        'category': 'learn',
        'is_setting': True,
    },
    'autoscheduler_constraint_overrides': {
        'is_boolean': False,
        'help_text': 'See the <a href="https://github.com/learning-unlimited/ESP-Website/blob/main/esp/esp/program/controllers/autoscheduler/README.rst" target="_blank">autoscheduler documentation</a> for details.',
        'default': '{}',
        'category': 'manage',
        'is_setting': True,
        'field': JSONValidatedCharField(),
    },
    'autoscheduler_scorer_weight_overrides': {
        'is_boolean': False,
        'help_text': 'See the <a href="https://github.com/learning-unlimited/ESP-Website/blob/main/esp/esp/program/controllers/autoscheduler/README.rst" target="_blank">autoscheduler documentation</a> for details.',
        'default': '{}',
        'category': 'manage',
        'is_setting': True,
        'field': JSONValidatedCharField(),
    },
    'autoscheduler_resource_constraint_overrides': {
        'is_boolean': False,
        'help_text': 'See the <a href="https://github.com/learning-unlimited/ESP-Website/blob/main/esp/esp/program/controllers/autoscheduler/README.rst" target="_blank">autoscheduler documentation</a> for details.',
        'default': '{}',
        'category': 'manage',
        'is_setting': True,
        'field': JSONValidatedCharField(),
    },
    'autoscheduler_resource_scoring_overrides': {
        'is_boolean': False,
        'help_text': 'See the <a href="https://github.com/learning-unlimited/ESP-Website/blob/main/esp/esp/program/controllers/autoscheduler/README.rst" target="_blank">autoscheduler documentation</a> for details.',
        'default': '{}',
        'category': 'manage',
        'is_setting': True,
        'field': JSONValidatedCharField(),
    },
    'num_stars': {
        'is_boolean': False,
        'help_text': 'The preferred number of starred classes per timeslot for student two-phase registration',
        'default': '10',
        'category': 'learn',
        'is_setting': True,
        'field': forms.IntegerField(min_value=1),
    },
    'twophase_min_classes': {
        'is_boolean': False,
        'help_text': 'The minimum number of classes a student must select before submitting two-phase registration',
        'default': '0',
        'category': 'learn',
        'is_setting': True,
        'field': forms.IntegerField(min_value=0),
    },
    'survey_teacher_filter': {
        'is_boolean': False,
        'help_text': 'Which sets of teachers are allowed to fill out the post-program survey?',
        'default': 'class_submitted',
        'category': 'teach',
        'is_setting': True,
        'field': survey_filter_field('teacher'),
    },
    'survey_student_filter': {
        'is_boolean': False,
        'help_text': 'Which sets of students are allowed to fill out the post-program survey?',
        'default': 'classreg',
        'category': 'learn',
        'is_setting': True,
        'field': survey_filter_field('student'),
    },
    'volunteer_help_text_comments': {
        'is_boolean': False,
        'help_text': 'If set, overrides the help text for the comments field for the volunteer form',
        'default': None,
        'category': 'volunteer',
        'is_setting': True,
        'field': MultilineCharField(),
    },
    'volunteer_label_comments': {
        'is_boolean': False,
        'help_text': 'If set, overrides the label for the comments field for the volunteer form',
        'default': None,
        'category': 'volunteer',
        'is_setting': True,
    },
    'volunteer_help_text_requests': {
        'is_boolean': False,
        'help_text': 'If set, overrides the help text for the timeslots field for the volunteer form',
        'default': None,
        'category': 'volunteer',
        'is_setting': True,
        'field': MultilineCharField(),
    },
    'volunteer_help_text_confirm': {
        'is_boolean': False,
        'help_text': 'If set, overrides the text of the confirmation checkbox for the volunteer form',
        'default': None,
        'category': 'volunteer',
        'is_setting': True,
        'field': MultilineCharField(),
    },
    'volunteer_require_auth': {
        'is_boolean': True,
        'help_text': 'Do volunteers need to have accounts before signing up? (If not, one will be created when they sign up)',
        'default': False,
        'category': 'volunteer',
        'is_setting': True,
    },
    'bigboard_graph_drop_beg': {
        'is_boolean': False,
        'help_text': 'How many of the earliest data points each big board registration graph series starts after. Raise this to stop a handful of very early registrations from flattening the graph.',
        'default': '4',
        'category': 'manage',
        'is_setting': True,
        'field': forms.IntegerField(min_value=0),
    },
    'bigboard_graph_drop_end': {
        'is_boolean': False,
        'help_text': 'How many of the latest data points each big board registration graph series stops before.',
        'default': '0',
        'category': 'manage',
        'is_setting': True,
        'field': forms.IntegerField(min_value=0),
    },
    'bigboard_graph_min_points': {
        'is_boolean': False,
        'help_text': 'The minimum number of data points a series must have to be shown on the big board registration graphs.',
        'default': '5',
        'category': 'manage',
        'is_setting': True,
        'field': forms.IntegerField(min_value=1),
    },
    'program_center': {
        'is_boolean': False,
        'help_text': 'The geographic center for a program, following the form "lat, long" (e.g., "37.427490, -122.170267"). Enables maps in the teacher and student onsite webapps.',
        'default': None,
        'category': 'manage',
        'is_setting': True,
        'field': forms.CharField(validators=[RegexValidator(r'^[-+]?([1-8]?\d(\.\d+)?|90(\.0+)?),\s*[-+]?(180(\.0+)?|((1[0-7]\d)|([1-9]?\d))(\.\d+)?)$', 'Enter a valid location.')])
    },
    'program_center_zoom': {
        'is_boolean': False,
        'help_text': 'The initial zoom level of the map in the teacher and student onsite webapps.',
        'default': '17',
        'category': 'manage',
        'is_setting': True,
        'field': forms.IntegerField(min_value=0, max_value=21),
    },
    'student_webapp_isstep': {
        'is_boolean': True,
        'help_text': 'Should the student onsite webapp be shown as a step in student registration?',
        'default': False,
        'category': 'learn',
        'is_setting': True,
    },
    'teacher_webapp_isstep': {
        'is_boolean': True,
        'help_text': 'Should the teacher onsite webapp be shown as a step in teacher registration?',
        'default': False,
        'category': 'teach',
        'is_setting': True,
    },
    'switch_time_program_attendance': {
        'is_boolean': False,
        'help_text': 'At what time should the student onsite webapp use program attendance if available (instead of enrollment) to determine if a class is full? If blank, program attendance numbers will not be used.',
        'default': None,
        'category': 'onsite',
        'is_setting': True,
        'field': TimeOfDayField(),
    },
    'switch_lag_class_attendance': {
        'is_boolean': False,
        'help_text': 'How many minutes into a class should the student onsite webapp use class attendance numbers if available (instead of enrollment or program attendance) to determine if a class is full? If blank, class attendance numbers will not be used.',
        'default': None,
        'category': 'onsite',
        'is_setting': True,
        'field': forms.IntegerField(min_value=0),
    },
    'student_lottery_group_max': {
        'is_boolean': False,
        'help_text': 'What is the maximum number of students that can be in the same lottery group? (set to 1 to not allow groups)',
        'default': 4,
        'category': 'learn',
        'is_setting': True,
        'field': forms.IntegerField(min_value=1),
    },
    'student_survey_isstep': {
        'is_boolean': True,
        'help_text': 'Should the student survey be shown as a step in student registration once the event has started?',
        'default': False,
        'category': 'learn',
        'is_setting': True,
    },
    'teacher_survey_isstep': {
        'is_boolean': True,
        'help_text': 'Should the teacher survey be shown as a step in teacher registration once the event has started?',
        'default': False,
        'category': 'teach',
        'is_setting': True,
    },
    'teacher_onsite_checkin_note': {
        'is_boolean': False,
        'help_text': 'The message that is shown at the top of the teacher webapp schedule when a teacher is NOT checked in.',
        'default': 'Note: Please make sure to check in before your first class today.',
        'category': 'onsite',
        'is_setting': True,
        'field': MultilineCharField(widget=forms.Textarea(attrs={'rows': 4})),
    },
    'student_onsite_checkin_note': {
        'is_boolean': False,
        'help_text': 'The message that is shown at the top of the student webapp schedule when a student is NOT checked in.',
        'default': 'Note: You will not be able to see your classrooms until after your check-in has been processed by the admin team.',
        'category': 'onsite',
        'is_setting': True,
        'field': MultilineCharField(widget=forms.Textarea(attrs={'rows': 4})),
    },
    'availability_group_tolerance': {
        'is_boolean': False,
        'help_text': 'Time blocks must be less than this many minutes apart to be shown as contiguous for the availability module(s). This will not impact the calculation of possible class durations (see the "Timeblock contiguous tolerance" tag below).',
        'default': '20',
        'category': 'teach',
        'is_setting': True,
        'field': forms.IntegerField(min_value=0),
    },
    'timeblock_contiguous_tolerance': {
        'is_boolean': False,
        'help_text': 'Time blocks must be less than this many minutes apart to be considered contiguous for a single class.',
        'default': '20',
        'category': 'teach',
        'is_setting': True,
        'field': forms.IntegerField(min_value=0),
    },
    'moderator_title': {
        'is_boolean': False,
        'help_text': 'The name used to refer to a section moderator throughout the website.',
        'default': 'Moderator',
        'category': 'moderate',
        'is_setting': True,
    },
    'student_reg_records': {
        'is_boolean': False,
        'help_text': 'Additional records that must be completed for student registration (e.g., if a form must be submitted via email).',
        'default': '',
        'category': 'learn',
        'is_setting': True,
        'field': record_types_field,
    },
    'teacher_reg_records': {
        'is_boolean': False,
        'help_text': 'Additional records that must be completed for teacher registration (e.g., if a form must be submitted via email).',
        'default': '',
        'category': 'teach',
        'is_setting': True,
        'field': record_types_field,
    },
    'student_certificate': {
        'is_boolean': False,
        'help_text': 'Which students will be offered a completion certificate via the student certificate module '
                     'following the end of the program? If based on class attendance, the certificate will be filtered to '
                     'only attended classes (as will the program printable version).',
        'default': 'program_attendance',
        'category': 'learn',
        'is_setting': True,
        'field': forms.ChoiceField(choices=[('all', 'All students'),
                                            ('program_attendance', 'Only students who attended the program'),
                                            ('class_attendance', 'Only students who attended at least one class')]),
    },
    'student_self_checkin': {
        'is_boolean': False,
        'help_text': 'Which student self checkin mode would you like to use? Note that, when enabled, '
                     'students must have completed all required steps of student registration before '
                     'they can check themselves in. The self checkin page is intentionally not linked '
                     'to from anywhere in student registration. If this is enabled, you will need to '
                     'provide the <a href="{{ program.get_learn_url }}selfcheckin">URL</a> to students somehow '
                     '(e.g., via a printed QR code). If unique codes are required, these can be printed '
                     'on nametags via the <a href="{{ program.get_manage_url }}selectidoptions">nametag module</a>.',
        'default': 'none',
        'category': 'onsite',
        'is_setting': True,
        'field': forms.ChoiceField(choices=[('none', 'None (disable student self checkin)'),
                                            ('open', 'Students only need to access the self checkin page'),
                                            ('code', 'Students must enter their unique code to check themselves in')]),
    },
    'student_self_checkin_paid': {
        'is_boolean': True,
        'help_text': 'Whether students must have already paid their entire balance before they can check themselves in.',
        'default': True,
        'category': 'onsite',
        'is_setting': True,
    },
    'already_paid_extracosts_allowed': {
        'is_boolean': True,
        'help_text': 'Whether students should be able to return to the extracosts page to add items or change options after they have already paid once via credit card.',
        'default': True,
        'category': 'learn',
        'is_setting': True,
    },
    'already_paid_extracosts_text': {
        'is_boolean': False,
        'help_text': 'The message that will be shown to users who have already paid by credit card and have returned to the extra costs page, if allowed.',
        'default': 'You have already paid for this program via credit card. You are welcome to change your '
                   'selections below. If your new balance is larger than what you have already paid, '
                   'you can pay the remaining balance via credit card. If your new balance is smaller '
                   'than what you have already paid, we will treat the negative balance as a donation '
                   'to our program (thanks!).',
        'category': 'learn',
        'is_setting': True,
        'field': MultilineCharField(widget=forms.Textarea(attrs={'rows': 4})),
    },
    'creditcard_required_for_extracosts': {
        'is_boolean': False,
        'help_text': 'Select the extra cost item(s) that make the Credit Card module required, '
                     'or "Any extra cost item" to trigger on all of them. '
                     'Does not trigger on program admission costs alone. '
                     'Balances under $0.50 are ignored to avoid gateway minimum charge rejections.',
        'default': '',
        'category': 'learn',
        'is_setting': True,
        'field': extra_cost_items_field,
    },
    'student_schedule_format': {
        'is_boolean': False,
        'help_text': 'The formatting settings for PDF student schedules (in json format).',
        'default': None,
        'category': 'manage',
        'is_setting': False,
        'field': JSONValidatedCharField(),
    },
    'student_schedule_pretext': {
        'is_boolean': False,
        'help_text': 'The text that is included right above the schedule in PDF student schedules (LaTeX is supported).',
        'default': '',
        'category': 'manage',
        'is_setting': False,
    },
    'test_student_id': {
        'is_boolean': False,
        'help_text': 'PK of the designated test student account for this program (managed by Admin Testing Mode; do not edit manually)',
        'default': None,
        'category': 'manage',
        'is_setting': False,
    },
    'test_teacher_id': {
        'is_boolean': False,
        'help_text': 'PK of the designated test teacher account for this program (managed by Admin Testing Mode; do not edit manually)',
        'default': None,
        'category': 'manage',
        'is_setting': False,
    },
    'student_schedule_posttext': {
        'is_boolean': False,
        'help_text': 'The text that is included right below the schedule in PDF student schedules (LaTeX is supported).',
        'default': r"""\begin{center}
\begin{tabularx}{17cm}{X c}
\multicolumn{2}{c}{\small
\textit{Please see your map for building directions, or ask anyone for help.}
\normalsize } \\
\multicolumn{2}{c}{\small
\textit{If you are not signed up for a full day of classes, we encourage you to add more!}
\normalsize } \\
~ & ~
\end{tabularx}
\end{center}""",
        'category': 'manage',
        'is_setting': False,
    },
}

# Dictionary of categories that tags fall into (for grouping on the tag settings page)
# Each key is the string in the tuples above, each value is the human-readable string that will be shown in the template/form
tag_categories = OrderedDict([
    ('theme', 'Theme Settings'),
    ('manage', 'General Management Settings'),
    ('teach', 'Teacher Registration Settings'),
    ('class', 'Class Registration Settings'),
    ('moderate', 'Moderator Settings'),
    ('learn', 'Student Registration Settings'),
    ('volunteer', 'Volunteer Registration Settings'),
    ('onsite', 'Onsite Settings')
])
