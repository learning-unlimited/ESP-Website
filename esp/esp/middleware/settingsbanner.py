"""
Adds a banner for admins listing the settings that the current page uses,
each linked to where it can be changed.
"""
import logging

from django.forms.utils import pretty_name
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.cache import cc_delim_re
from django.utils.deprecation import MiddlewareMixin

from esp.program.modules.forms.admincore import StudentRegSettingsForm, TeacherRegSettingsForm
from esp.tagdict import all_global_tags, all_program_tags, is_visible, tag_categories
from esp.tagdict.models import Tag

logger = logging.getLogger(__name__)

# Rendered by elements/banners.html, and replaced here with the banner
PLACEHOLDER = b'<!-- settings-banner -->'

# Read on nearly every page by the base template and context processors
SITE_WIDE_KEYS = {'google_analytics_id', 'grade_increment_date'}

# Program settings page forms whose models record reads: (form, section, title)
REGISTRATION_FORMS = [
    (TeacherRegSettingsForm, 'crmi', 'Program Settings: Teacher Registration'),
    (StudentRegSettingsForm, 'scrmi', 'Program Settings: Student Registration'),
]


def _may_be_cached(response):
    """Whether a cache could store the response and show it to other users."""
    directives = [d.lower() for d in cc_delim_re.split(response.get('Cache-Control', ''))]
    if 'private' in directives or 'no-store' in directives:
        return False
    return 'public' in directives or any(
        d.startswith(('max-age=', 's-maxage=')) and d.partition('=')[2] != '0'
        for d in directives)


def _make_group(legend, program, url, settings):
    settings.sort(key=lambda s: (s['customized'] is None, s['key']))
    return {'legend': legend, 'program': program, 'url': url, 'settings': settings}


def _get_registration_groups(program, reads):
    """Group the registration settings (on the program settings page) among the given reads."""
    groups = []
    for form, section, legend in REGISTRATION_FORMS:
        model = form.Meta.model
        names = [name for _, options in form.Meta.fieldsets for name in options['fields']
                 if (model, program.id, name) in reads]
        if not names:
            continue
        info = model.objects.get(program=program)
        settings = []
        for name in names:
            field = model._meta.get_field(name)
            # Blank and null both mean that the setting is unset
            value, default = (None if v == '' else v for v in
                              (getattr(info, name), field.to_python(field.get_default())))
            settings.append({
                'key': name,
                'anchor': f'setting-{section}-{name}',
                'label': form.base_fields[name].label or pretty_name(name),
                'help_text': field.help_text,
                'customized': 'program' if value != default else None,
            })
        groups.append(_make_group(legend, program, f'{program.get_manage_url()}settings/{section}', settings))
    return groups


def _get_tag_groups(tags, keys, program=None):
    """Group the given tags by section of the program's (or the global) tag settings page."""
    keys = {key for key in keys
            if tags[key].get('is_setting', False) and is_visible(tags[key], key, program)}
    if not keys:
        return []
    customized = Tag.get_customized(keys, program)
    base_url = program.get_manage_url() + 'tags/' if program else reverse('manage_tags') + '/'
    groups = []
    for category, legend in tag_categories.items():
        settings = [{
            'key': key,
            'anchor': f'setting-{key}',
            'label': pretty_name(key),
            'help_text': tags[key].get('help_text', ''),
            'customized': customized.get(key),
        } for key in keys if tags[key].get('category') == category]
        if settings:
            groups.append(_make_group(legend, program, base_url + category, settings))
    return groups


def get_settings_used(request):
    """
    Return the settings this request has read so far that the user can change,
    grouped by settings page section.
    """
    user = getattr(request, 'user', None)
    if user is None or not user.is_authenticated:
        return []
    program = getattr(request, 'program', None)
    # Copied because the checks below can read more settings
    registration_reads = set(getattr(request, '_active_registration_settings', ()))
    program_keys = set(getattr(request, '_active_program_tag_keys', ())) & all_program_tags.keys()
    global_keys = set(getattr(request, '_active_global_tag_keys', ())) & all_global_tags.keys() - SITE_WIDE_KEYS

    groups = []
    if program is not None and user.isAdministrator(program=program):
        groups += _get_registration_groups(program, registration_reads)
        groups += _get_tag_groups(all_program_tags, program_keys, program)
        # getProgramTag() records both kinds when it falls back to the global value
        global_keys -= program_keys
    if user.isAdministrator():
        groups += _get_tag_groups(all_global_tags, global_keys)
    return groups


class SettingsBannerMiddleware(MiddlewareMixin):
    """
    Fills in the banner once the page is rendered, so that it includes the
    settings read by templates.
    """
    def process_response(self, request, response):
        if (response.streaming or response.status_code != 200
                or not response.get('Content-Type', '').startswith('text/html')
                or PLACEHOLDER not in response.content):
            return response
        # Checked before touching request.user, so that cacheable pages never read the session
        if _may_be_cached(response):
            return response
        try:
            groups = get_settings_used(request)
            if groups:
                settings = [s for group in groups for s in group['settings']]
                banner = render_to_string('elements/settings_banner.html', {
                    'groups': groups,
                    'num_settings': len(settings),
                    'num_customized': sum(s['customized'] is not None for s in settings),
                })
                response.content = response.content.replace(PLACEHOLDER, banner.encode(response.charset), 1)
        except Exception:
            # Never let the banner break the page
            logger.exception("Could not add the settings banner to %s", request.path)
        return response
