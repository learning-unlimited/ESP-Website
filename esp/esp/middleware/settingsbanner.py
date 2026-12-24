"""
Adds a banner for admins listing the tag settings that the current page uses,
each linked to where it can be changed.
"""
import logging

from django.forms.utils import pretty_name
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.cache import cc_delim_re
from django.utils.deprecation import MiddlewareMixin

from esp.tagdict import all_global_tags, all_program_tags, is_visible, tag_categories
from esp.tagdict.models import Tag

logger = logging.getLogger(__name__)

# Rendered by elements/banners.html, and replaced here with the banner
PLACEHOLDER = b'<!-- settings-banner -->'

# Read on nearly every page by the base template and context processors
SITE_WIDE_KEYS = {'google_analytics_id', 'grade_increment_date'}


def _may_be_cached(response):
    """Whether a cache could store the response and show it to other users."""
    directives = [d.lower() for d in cc_delim_re.split(response.get('Cache-Control', ''))]
    if 'private' in directives or 'no-store' in directives:
        return False
    return 'public' in directives or any(
        d.startswith(('max-age=', 's-maxage=')) and d.partition('=')[2] != '0'
        for d in directives)


def get_settings_used(request):
    """
    Return the settings this request has read so far that the user can change,
    grouped by settings page section.
    """
    user = getattr(request, 'user', None)
    if user is None or not user.is_authenticated:
        return []
    program = getattr(request, 'program', None)
    # Copied because the checks below can read more tags
    program_keys = set(getattr(request, '_active_program_tag_keys', ()))
    global_keys = set(getattr(request, '_active_global_tag_keys', ())) - SITE_WIDE_KEYS
    if program is None or not user.isAdministrator(program=program):
        program_keys = set()
    if not user.isAdministrator():
        global_keys = set()

    # getProgramTag() records both kinds when it falls back to the global value
    program_keys &= all_program_tags.keys()
    global_keys = (global_keys & all_global_tags.keys()) - program_keys
    groups = []
    for tags, keys, target in ((all_program_tags, program_keys, program), (all_global_tags, global_keys, None)):
        keys = {key for key in keys
                if tags[key].get('is_setting', False) and is_visible(tags[key], key, target)}
        if not keys:
            continue
        customized = Tag.get_customized(keys, target)
        base_url = target.get_manage_url() + 'tags/' if target else reverse('manage_tags') + '/'
        for category, legend in tag_categories.items():
            settings = [{
                'key': key,
                'label': pretty_name(key),
                'help_text': tags[key].get('help_text', ''),
                'customized': customized.get(key),
            } for key in keys if tags[key].get('category') == category]
            if settings:
                settings.sort(key=lambda s: (s['customized'] is None, s['key']))
                groups.append({
                    'legend': legend,
                    'program': target,
                    'url': base_url + category,
                    'settings': settings,
                })
    return groups


class SettingsBannerMiddleware(MiddlewareMixin):
    """
    Fills in the banner once the page is rendered, so that it includes the tags
    read by templates.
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
