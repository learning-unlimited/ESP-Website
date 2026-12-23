from django import template
from django.contrib.contenttypes.models import ContentType
from django.db.models.signals import pre_delete, pre_save
from django.dispatch import receiver
from django.template.loader import render_to_string

from argcache import cache_function, wildcard
from esp.utils.cache_inclusion_tag import cache_inclusion_tag
from esp.qsdmedia.models import Media as QSDMedia
from esp.program.models import ClassSubject, ClassSection, Program, StudentAppQuestion
from esp.tagdict.models import Tag

register = template.Library()


def _get_difficulty_description(cls):
    """Look up difficulty description from teacherreg_difficulty_choices tag."""
    if not getattr(cls, 'hardness_rating', None):
        return None
    return Tag.getDifficultyDescription(cls.hardness_rating)


@cache_inclusion_tag(register, 'inclusion/program/class_catalog_core.html')
def render_class_core(cls):
    """Render non-user-specific parts of a class for the catalog."""
    prog = cls.parent_program
    scrmi = prog.studentclassregmoduleinfo
    colorstring = prog.getColor()
    if colorstring is not None:
        colorstring = ' background-color: ' + colorstring + ';'

    # Allow tag configuration of whether class descriptions get collapsed
    # when the class is full (default: yes)
    collapse_full = Tag.getBooleanTag('collapse_full_classes', prog)

    difficulty_description = _get_difficulty_description(cls)
    return {'class': cls,
            'collapse_full': collapse_full,
            'colorstring': colorstring,
            'show_enrollment': scrmi.visible_enrollments,
            'show_emailcodes': scrmi.show_emailcodes,
            'show_meeting_times': scrmi.visible_meeting_times,
            'difficulty_description': difficulty_description}
render_class_core.cached_function.depend_on_row(ClassSubject, lambda cls: {'cls': cls})
render_class_core.cached_function.depend_on_row(ClassSection, lambda sec: {'cls': sec.parent_class})
render_class_core.cached_function.depend_on_cache(ClassSection.num_students, lambda self=wildcard, **kwargs: {'cls': self.parent_class})
render_class_core.cached_function.depend_on_m2m(ClassSection, 'meeting_times', lambda sec, ts: {'cls': sec.parent_class})
render_class_core.cached_function.depend_on_row(StudentAppQuestion, lambda ques: {'cls': ques.subject})
render_class_core.cached_function.depend_on_m2m(ClassSubject, 'teachers', lambda cls, user: {'cls': cls})
render_class_core.cached_function.depend_on_row(QSDMedia, lambda media: {'cls': media.owner}, lambda media: isinstance(media.owner, ClassSubject))
# Tag keys whose values can change the rendered output of render_class_core or
# the caches chained off it (render_class, render_class_webapp,
# render_class_direct).  Filtering on this set avoids evicting anything for
# unrelated Tag saves (themes, logos, custom forms, printables, etc.).
_RENDER_CLASS_TAG_KEYS = frozenset({
    # Direct in render_class_core / _render_class_helper:
    'collapse_full_classes',
    'teacherreg_difficulty_choices',
    # Transitive via inclusion/program/class_catalog_core.html:
    'friendly_times_with_date',         # class.friendly_times / sec.friendly_times
    'increment_default_grade_levels',   # class.parent_program.incrementGrade
    # Transitive via chained caches (_render_class_helper & class_catalog_webapp.html):
    'grade_increment_date',             # cls.cannotAdd -> user.getGrade -> current_schoolyear
    'open_class_category',              # cls.parent_program.open_class_category
    'program_size_by_grade',            # cls.cannotAdd -> program.user_can_join
    'switch_time_program_attendance',   # sec.isFullWebapp / cannotAdd(webapp=True)
    'switch_lag_class_attendance',      # sec.isFullWebapp / cannotAdd(webapp=True)
})

_PREV_TAG_LOOKUP_FAILED = object()


@receiver(pre_save, sender=Tag, dispatch_uid='class_render_capture_prev_tag')
def _capture_prev_tag(sender, instance, using=None, **kwargs):
    """Capture the persisted (key, content_type_id, object_id) before an update.

    argcache's depend_on_row callback runs on post_save with only the updated
    Tag instance; capturing the previous key and target lets post_save also
    invalidate the old scope when a Tag is renamed or retargeted in admin.
    """
    if instance._state.adding or instance.pk is None:
        instance._render_class_prev_tag = None
        return
    try:
        qs = Tag.objects.using(using) if using is not None else Tag.objects
        instance._render_class_prev_tag = (
            qs.filter(pk=instance.pk)
            .values_list('key', 'content_type_id', 'object_id')
            .first()
        )
    except Exception:
        instance._render_class_prev_tag = _PREV_TAG_LOOKUP_FAILED


@receiver(pre_delete, sender=Tag, dispatch_uid='class_render_clear_prev_tag')
def _clear_prev_tag_on_delete(sender, instance, **kwargs):
    """Drop any stale pre_save snapshot before post_delete runs."""
    if hasattr(instance, '_render_class_prev_tag'):
        delattr(instance, '_render_class_prev_tag')


def _program_class_key_sets(program_id):
    """Return argcache key sets for every class belonging to a program.

    Falls back to {} (evict all) if program_id is missing or the lookup fails.
    """
    if program_id is None:
        return {}
    try:
        return [{'cls': c} for c in ClassSubject.objects.filter(parent_program_id=program_id)]
    except Exception:
        return {}


def _modinfo_class_key_sets(modinfo):
    """Map a StudentClassRegModuleInfo or ClassRegModuleInfo to its program's classes."""
    try:
        return _program_class_key_sets(modinfo.program_id)
    except Exception:
        return {}


def _tag_affects_render_class(tag):
    """Return True if either the saved or previous Tag key affects class rendering."""
    prev = getattr(tag, '_render_class_prev_tag', None)
    if prev is _PREV_TAG_LOOKUP_FAILED:
        return True
    if tag.key in _RENDER_CLASS_TAG_KEYS:
        return True
    if prev is not None and prev[0] in _RENDER_CLASS_TAG_KEYS:
        return True
    if hasattr(tag, '_render_class_prev_tag'):
        delattr(tag, '_render_class_prev_tag')
    return False


def _tag_class_key_sets(tag):
    """Map a Tag save/delete to the affected class key sets for render_class_core.

    Evaluates both the saved state and (on updates) the previous persisted
    state so renaming a tag's key or retargeting it invalidates every affected
    scope.  Global (untargeted) tags can affect every program (either directly,
    like teacherreg_difficulty_choices or grade_increment_date, or via
    getProgramTag's global fallback), so they evict globally ({}).
    Program-targeted tags only affect that program's classes.  Tags targeted at
    other models do not affect render_class_core.
    """
    prev = getattr(tag, '_render_class_prev_tag', None)
    if hasattr(tag, '_render_class_prev_tag'):
        delattr(tag, '_render_class_prev_tag')

    if prev is _PREV_TAG_LOOKUP_FAILED:
        return {}

    try:
        states = []
        if tag.key in _RENDER_CLASS_TAG_KEYS:
            states.append((tag.content_type_id, tag.object_id))
        if prev is not None and prev[0] in _RENDER_CLASS_TAG_KEYS:
            states.append((prev[1], prev[2]))

        if not states:
            return []

        program_ct_id = ContentType.objects.get_for_model(Program).id
        program_ids = set()
        for ct_id, obj_id in states:
            if ct_id is None:
                return {}
            if ct_id == program_ct_id:
                if obj_id is None:
                    return {}
                program_ids.add(obj_id)

        if not program_ids:
            return []
        return [
            {'cls': c}
            for c in ClassSubject.objects.filter(parent_program_id__in=program_ids)
        ]
    except Exception:
        return {}


render_class_core.cached_function.depend_on_row(
    'modules.StudentClassRegModuleInfo',
    _modinfo_class_key_sets,
)
render_class_core.cached_function.depend_on_row(
    'modules.ClassRegModuleInfo',
    _modinfo_class_key_sets,
)
render_class_core.cached_function.depend_on_row(
    'tagdict.Tag',
    _tag_class_key_sets,
    _tag_affects_render_class,
)


@cache_inclusion_tag(register, 'inclusion/program/class_catalog.html')
def render_class(cls, user=None, filter=False, timeslot=None):
    """Render the entire class for the catalog, including user-specific parts.

    Calls render_class_core for non-user-specific parts.  Used in fillslot.
    """
    return _render_class_helper(cls, user, filter, timeslot)
render_class.cached_function.depend_on_cache(render_class_core.cached_function, lambda cls=wildcard, **kwargs: {'cls': cls})
render_class.cached_function.get_or_create_token(('cls',))
# We need to depend on not only the user's StudentRegistrations for this
# section, but in fact on their StudentRegistrations for all sections, because
# of things like lunch constraints -- a change made in another block could
# affect whether you can add a class in this one.  So we depend on all SRs for
# this user.  This only applies to tags that can depend on a user.
render_class.cached_function.depend_on_row('program.StudentRegistration', lambda reg: {'user': reg.user})
render_class.cached_function.get_or_create_token(('user',))

@cache_inclusion_tag(register, 'inclusion/program/class_catalog_webapp.html')
def render_class_webapp(cls, prog, user=None, filter=False, timeslot=None, checked_in=False):
    """Render the entire class for the webapp, including user-specific parts.

    Calls render_class_core for non-user-specific parts.
    """
    context = _render_class_helper(cls,  user, filter, timeslot, webapp = True, prereg_suffix = 'onsiteaddclass')
    context['checked_in'] = checked_in
    return context
render_class_webapp.cached_function.depend_on_cache(render_class_core.cached_function, lambda cls=wildcard, **kwargs: {'cls': cls})
render_class_webapp.cached_function.get_or_create_token(('cls',))
# We need to depend on not only the user's StudentRegistrations for this
# section, but in fact on their StudentRegistrations for all sections, because
# of things like lunch constraints -- a change made in another block could
# affect whether you can add a class in this one.  So we depend on all SRs for
# this user.  This only applies to tags that can depend on a user.
render_class_webapp.cached_function.depend_on_row('program.StudentRegistration', lambda reg: {'user': reg.user})
render_class_webapp.cached_function.get_or_create_token(('user',))
render_class_webapp.cached_function.depend_on_row('users.Record', lambda record: {'prog': record.program}, lambda record: record.event and record.event.name == 'attended')

@cache_function
def render_class_direct(cls):
    """Like render_class, but as a function instead of an inclusion tag.

    Used in the main catalog.
    """
    return render_to_string('inclusion/program/class_catalog.html', _render_class_helper(cls))
render_class_direct.depend_on_cache(render_class_core.cached_function, lambda cls=wildcard, **kwargs: {'cls': cls})


def _render_class_helper(cls, user=None, filter=False, timeslot=None, webapp = False, prereg_suffix = 'addclass'):
    """Computes the context for render_class and render_class_direct."""
    scrmi = cls.parent_program.studentclassregmoduleinfo
    crmi = cls.parent_program.classregmoduleinfo

    if timeslot:
        section = cls.get_section(timeslot=timeslot)
    else:
        section = None

    if (crmi.open_class_registration and
            cls.category == cls.parent_program.open_class_category):
        prereg_url = None
    else:
        prereg_url = cls.parent_program.get_learn_url() + prereg_suffix

    if user and prereg_url and timeslot:
        errormsg = cls.cannotAdd(user, which_section=section, webapp = webapp)
    else:
        errormsg = None

    show_class = (not filter) or (not errormsg)

    # Allow tag configuration of whether class descriptions get collapsed
    # when the class is full (default: yes)
    collapse_full = Tag.getBooleanTag('collapse_full_classes', cls.parent_program)

    return {'class':      cls,
            'collapse_full': collapse_full,
            'section':    section,
            'user':       user,
            'prereg_url': prereg_url,
            'errormsg':   errormsg,
            'temp_full_message': scrmi.temporarily_full_text,
            'show_class': show_class}


# The following two need to be inclusion tags rather than template includes
# because we want to cache them.
@cache_inclusion_tag(register, 'inclusion/program/class_catalog_preview.html')
def render_class_preview(cls):
    """Render a class for the teacherreg class preview."""
    return {'class': cls}
render_class_preview.cached_function.depend_on_row(ClassSubject, lambda cls: {'cls': cls})
render_class_preview.cached_function.depend_on_m2m(ClassSubject, 'teachers', lambda cls, user: {'cls': cls})


@cache_inclusion_tag(register, 'inclusion/program/class_catalog_row.html')
def render_class_row(cls):
    """Render a class for the onsite class list."""
    return {'class': cls}
render_class_row.cached_function.depend_on_row(ClassSubject, lambda cls: {'cls': cls})
render_class_row.cached_function.depend_on_row(ClassSection, lambda sec: {'cls': sec.parent_class})
render_class_row.cached_function.depend_on_cache(ClassSection.num_students, lambda self=wildcard, **kwargs: {'cls': self.parent_class})
render_class_row.cached_function.depend_on_m2m(ClassSubject, 'teachers', lambda cls, user: {'cls': cls})
render_class_row.cached_function.depend_on_m2m(ClassSection, 'meeting_times', lambda sec, ts: {'cls': sec.parent_class})
render_class_row.cached_function.depend_on_row(
    'modules.StudentClassRegModuleInfo',
    _modinfo_class_key_sets,
)
render_class_row.cached_function.depend_on_row('resources.ResourceAssignment', lambda ra: {'cls': ra.target.parent_class})
