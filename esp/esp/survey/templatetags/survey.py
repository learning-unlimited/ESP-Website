from io import open
__author__    = "Individual contributors (see AUTHORS file)"
__date__      = "$DATE$"
__rev__       = "$REV$"
__license__   = "AGPL v.3"
__copyright__ = """
This file is part of the ESP Web Site
Copyright (c) 2007 by the individual contributors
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

from django import template
from django.conf import settings
from django.contrib.contenttypes.models import ContentType
from django.db.models import Q
from django.http import QueryDict
from django.utils.http import urlencode
from django.template import loader
from esp.program.models import Program, ClassSubject, ClassSection
from esp.utils.cache_inclusion_tag import cache_inclusion_tag

import functools
import logging
import math
import os
import re
import subprocess

try:
    import pickle
except ImportError:
    import pickle

logger = logging.getLogger(__name__)

register = template.Library()

def redraw_missing_charts(tag):
    """ Drop a cache_inclusion_tag's cached output if any chart image in it is
    missing, so the next request draws the chart again. """
    compile_tag = register.tags[tag.__name__]

    @functools.wraps(compile_tag)
    def compile_func(parser, token):
        node = compile_tag(parser, token)
        cached_render = node.render

        def render(context):
            output = cached_render(context)
            #   Web paths are relative to MEDIA_ROOT; PDF paths are absolute.
            charts = re.findall(r'(?:/media/|\{)([^\s{}"]*[0-9a-f]{64}\.png)', output)
            if not all(os.path.exists(os.path.join(settings.MEDIA_ROOT, chart)) for chart in charts):
                tag_args, _ = node.get_resolved_arguments(context)
                tag.cached_function.delete(tag_args)
            return output
        node.render = render
        return node
    register.tag(tag.__name__, compile_func)
    return tag

@redraw_missing_charts
@cache_inclusion_tag(register, 'inclusion/survey/responses_for_program.html')
def render_responses_for_program(survey):
    """Render the survey responses for admin review."""
    return _render_responses_for_program_helper(survey)
render_responses_for_program.cached_function.depend_on_row('survey.Answer', lambda ans: {'survey': ans.question.survey}, filter=lambda ans: (ans.content_type == ContentType.objects.get_for_model(Program)))

@redraw_missing_charts
@cache_inclusion_tag(register, 'inclusion/survey/responses_for_program.tex')
def render_responses_for_program_pdf(survey):
    """Render the survey responses for admin review."""
    return _render_responses_for_program_helper(survey)
render_responses_for_program_pdf.cached_function.depend_on_row('survey.Answer', lambda ans: {'survey': ans.question.survey}, filter=lambda ans: (ans.content_type == ContentType.objects.get_for_model(Program)))

def _render_responses_for_program_helper(survey):
    """Render the survey responses for admin review."""
    questions = survey.questions.filter(per_class=False).order_by('-question_type__is_numeric', 'seq')
    display_data = [ { 'question': y, 'answers': y.answer_set.all() } for y in questions ]
    return {'display_data': display_data, 'survey': survey, 'tl': 'manage'}

@redraw_missing_charts
@cache_inclusion_tag(register, 'inclusion/survey/responses_for_section.html')
def render_responses_for_section(sec, survey, tl):
    """Render the survey responses for teacher review in HTML."""
    return _render_responses_for_section_helper(sec, survey, tl)
render_responses_for_section.cached_function.depend_on_row('survey.Answer', lambda ans: {'survey': ans.question.survey, 'sec': ClassSection.objects.get(id=ans.object_id)}, filter=lambda ans: (ans.content_type == ContentType.objects.get_for_model(ClassSection)))

@redraw_missing_charts
@cache_inclusion_tag(register, 'inclusion/survey/responses_for_section.tex')
def render_responses_for_section_pdf(sec, survey):
    """Render the survey responses for teacher review in LaTeX."""
    return _render_responses_for_section_helper(sec, survey)
render_responses_for_section_pdf.cached_function.depend_on_row('survey.Answer', lambda ans: {'survey': ans.question.survey, 'sec': ClassSection.objects.get(id=ans.object_id)}, filter=lambda ans: (ans.content_type == ContentType.objects.get_for_model(ClassSection)))

def _render_responses_for_section_helper(sec, survey, tl = None):
    """Render the survey responses for teacher review."""
    class_questions = survey.questions.filter(per_class=True).order_by('-question_type__is_numeric', 'seq')
    class_data = [ { 'question': question, 'answers': question.answer_set.filter(Q(content_type=ContentType.objects.get_for_model(ClassSection), object_id=sec.id) | Q(content_type=ContentType.objects.get_for_model(ClassSubject), object_id=sec.parent_class.id)) } for question in class_questions ]
    dict = {'class_data': class_data, 'sec': sec, 'survey': survey}
    if tl: dict['tl'] = tl
    return dict

@register.filter
def midValue(sizeLs0):
    sizeLst = int(sizeLs0)
    if sizeLst%2 == 1:
        return ((sizeLst + 1) // 2 )
    else:
        return -1

@register.filter
def intrange(min_val, max_val):
    return list(range(int(min_val), int(max_val) + 1))

@register.filter
def field_width(min_val, max_val):
    return f'{70 // (int(max_val) - int(min_val) + 1)}%'

@register.filter
def substitute(input_str, item):
    #   Puts all of the attributes of the given item in the context dictionary
    t = template.Template(input_str)
    c = template.Context(item.__dict__)
    return t.render(c)

@register.filter
def uselist(input_str, lst):
    #   Takes a list of stuff and puts it in context as 'lst'
    t = template.Template(input_str)
    c = template.Context({'lst': lst})
    return t.render(c)

@register.filter
def unpack_answers(lst):
    # Pulls out actual, unpickled answers from a list of Answer objects
    return [x.answer for x in lst]

@register.filter
def drop_empty_answers(lst):
    #   Takes a list of answers and drops empty ones. Whitespace-only is empty.
    return [ ans for ans in lst if (not isinstance(ans.answer, str)) or ans.answer.strip() ]

@register.filter
def average(lst):
    if len(lst) == 0:
        return 'N/A'
    try:
        sum = 0.0
        for l in lst:
            sum += float(l)
        return str(round(sum / len(lst), 2))
    except (ValueError, TypeError):
        return 'N/A'

@register.filter
def stdev(lst):
    if len(lst) == 0:
        return 'N/A'
    try:
        sum = 0.0
        std_sum = 0.0
        for l in lst:
            sum += float(l)
        mean = sum / len(lst)
        for l in lst:
            std_sum += (float(l) - mean) ** 2
        return str(round(math.sqrt(std_sum / len(lst)), 2))
    except (ValueError, TypeError):
        return 'N/A'

@register.filter
def ps_string(value):
    """ Escape text for a PostScript string literal, where a backslash or an
    unbalanced parenthesis would otherwise end the string early. """
    text = str(value).replace('\\', '\\\\').replace('(', '\\(').replace(')', '\\)')
    return text.replace('\r', ' ').replace('\n', ' ')

@register.filter
def histogram_options(options):
    """ Encode a question's options as the histogram filter's opts argument, so
    "&", quotes or "+" in an option don't cut it short. """
    return urlencode({'opts': '|'.join(str(option) for option in options)})

@register.filter
def histogram(answer_list, args='format=html'):
    """ Generate Postscript code for a histogram of the provided results, save it and return a string pointing to it. """
    HISTOGRAM_PATH = 'images/histograms/'
    HISTOGRAM_DIR = settings.MEDIA_ROOT + HISTOGRAM_PATH
    import tempfile

    image_width = 2.75

    args_dict = QueryDict(args)

    processed_list = []
    for ans in answer_list:
        if isinstance(ans, list):
            processed_list.extend(ans)
        else:
            processed_list.append(ans)
    answer_list = processed_list

    #   Place results in key, value pairs where keys contain values and values contain frequencies.
    context = {}
    context['title'] = 'Results of survey'
    context['num_responses'] = len(answer_list)

    if args_dict.get('max'):
        context['results'] = [{'value': str(x), 'freq': 0} for x in range(1, int(args_dict.get('max')) + 1)]
    elif args_dict.get('opts'):
        context['results'] = [{'value': str(x), 'freq': 0} for x in args_dict.get('opts').split("|")]
    else:
        context['results'] = []

    for ans in answer_list:
        try:
            i = [r['value'] for r in context['results']].index(str(ans))
            context['results'][i]['freq'] += 1
        except ValueError:
            context['results'].append({'value': ans, 'freq': 1})

    # sorting key to handle text & number labels
    def sort_key(x):
        try:
            return (0, float(x['value']), '')
        except ValueError:
            return (1, 0, x['value'])
    context['results'].sort(key=sort_key)

    #   Compute simple stats so postscript doesn't have to
    max_freq = 0
    context['num_keys'] = len(context['results'])
    for item in context['results']:
        if item['freq'] > max_freq:
            max_freq = item['freq']
            context['max_freq'] = max_freq

    max_label_length = max([len(r['value']) for r in context['results']], default=1)

    def decide_label_rotate(bar_width_pts, num_keys, max_label_length):
        if bar_width_pts < 9:
            return 90
        elif bar_width_pts < 12 or (num_keys * max_label_length > 36):
            return 45
        else:
            return 0

    num_keys_safe = max(context['num_keys'], 1)

    bar_width_pts = 180 / num_keys_safe
    context['label_rotate'] = decide_label_rotate(bar_width_pts, context['num_keys'], max_label_length)

    # second pass for crowded (rotated) layouts: use 168pt, which matches the EPS width when crowded
    if context['label_rotate'] > 0:
        bar_width_pts = 168 / num_keys_safe
        context['label_rotate'] = decide_label_rotate(bar_width_pts, context['num_keys'], max_label_length)

    context['crowded'] = context['label_rotate'] > 0

    # Compute font size based on bars number
    if context['num_keys'] > 15:
        context['font_size'] = 7
    elif context['num_keys'] > 10:
        context['font_size'] = 8
    else:
        context['font_size'] = 10

    # Dynamically avoiding label overlap
    # Arial average width is ~0.55 * font_size
    max_label_width_pts = max_label_length * context['font_size'] * 0.55
    context['yspaceneg'] = -12

    if context['label_rotate'] == 45:
        # 45 deg rotation (counter-clockwise), right-aligned, labels extend to the left and down from the tick.
        left_extent = max_label_width_pts * 0.707 # label_width * cos(45)
        label_descent = max_label_width_pts * 0.707 # label_width * sin(45)
    elif context['label_rotate'] == 90:
        # Straight down (-90 deg clockwise, anchored at start)
        label_descent = max_label_width_pts
        left_extent = context['font_size']
    else:
        # Horizontal (centered)
        label_descent = 0
        left_extent = max_label_width_pts / 2

    # Spacing for axis labels and title
    RESPONSE_TITLE_HEIGHT = 12
    PADDING = 10

    PLOT_WIDTH, PLOT_HEIGHT = 180, 100
    MIN_LEFT_MARGIN, MIN_BOTTOM_MARGIN = 18, 36
    MARGIN_TOP, MARGIN_RIGHT = 20, 18
    # offsety (space below the x-axis)
    # The label descent starts from y_tick_label_base (abs val of yspaceneg)
    context['offsety'] = int(max(MIN_BOTTOM_MARGIN,
        abs(context['yspaceneg']) + label_descent + RESPONSE_TITLE_HEIGHT + PADDING))

    # Calculate response_label_y (relative to the axis origin, so negative)
    # Place at the bottom-most possible position within offsety
    context['response_label_y'] = - (context['offsety'] - PADDING)

    # Calculate horizontal geometry (offsetx and pX, bb_width)
    num_keys_safe = max(context['num_keys'], 1)
    context['pX'] = PLOT_WIDTH
    sectionwidth = context['pX'] / num_keys_safe
    xlabel0 = sectionwidth / 2

    # offsetx: needed space to the left of the axis start
    context['offsetx'] = int(max(MIN_LEFT_MARGIN,
        left_extent - xlabel0 + PADDING))

    # Calculate pY (bar height) and bb dimensions
    context['pY'] = PLOT_HEIGHT
    context['bb_height'] = context['offsety'] + context['pY'] + MARGIN_TOP
    context['bb_width'] = context['offsetx'] + context['pX'] + MARGIN_RIGHT

    # Ghostscript parameters
    HISTOGRAM_DPI = 192
    HISTOGRAM_HTML_DOWNSCALE_FACTOR = 2
    HISTOGRAM_HTML_WIDTH_PX = int((context['bb_width'] * HISTOGRAM_DPI / 72) / HISTOGRAM_HTML_DOWNSCALE_FACTOR) # to achieve Nx downscale ratio -> (DEVICE_WIDTH_PT * DPI / 72) / N

    import hashlib
    template_file = os.path.join(settings.TEMPLATES[0]['DIRS'][0],
                                 'survey', 'histogram_base.eps')
    #   Key on the template too, so a template change doesn't reuse old images.
    #   A change to ps_string's output needs a new key by hand.
    with open(template_file, 'rb') as template_handle:
        template_bytes = template_handle.read()
    file_base = hashlib.sha256(pickle.dumps(context) + template_bytes).hexdigest()
    file_name = os.path.join(tempfile.gettempdir(), file_base+'.eps')

    context['file_name'] = file_name # This guy depends on the hash

    #  No point in hash-caching these guys; they're in /tmp
    file_contents = loader.render_to_string(template_file, context)
    file_obj = open(file_name, 'w')
    file_obj.write(file_contents)
    file_obj.close()

    #   We have the necessary EPS file, now we do any necessary conversions and include
    #   it into the output.
    png_filename = f"{file_base}.png"
    if args_dict.get('format') == 'tex':
        image_path = os.path.join(tempfile.gettempdir(), png_filename)
    elif args_dict.get('format') == 'html':
        image_path = os.path.join(HISTOGRAM_DIR, png_filename)
    if not os.path.exists(image_path):
        #   Draw into a temporary file beside the final one and move it into
        #   place only once Ghostscript has finished successfully. Writing
        #   straight to image_path left a half-drawn PNG behind whenever gs
        #   failed or was interrupted, and every later request then served that
        #   broken chart, because the file existed.
        image_dir = os.path.dirname(image_path)
        os.makedirs(image_dir, exist_ok=True)
        handle, temporary_path = tempfile.mkstemp(suffix='.png', dir=image_dir)
        os.close(handle)
        try:
            returncode = subprocess.call([
                'gs',
                '-dBATCH', '-dNOPAUSE', '-dTextAlphaBits=4',
                f"-dDEVICEWIDTHPOINTS={context['bb_width']}",
                f"-dDEVICEHEIGHTPOINTS={context['bb_height']}",
                '-sDEVICE=png16m',
                f'-r{HISTOGRAM_DPI}',
                '-sOutputFile=' + temporary_path,
                file_name
            ])
            if returncode == 0 and os.path.getsize(temporary_path) > 0:
                #   mkstemp files are private, but the web server serves this one.
                os.chmod(temporary_path, 0o644)
                os.replace(temporary_path, image_path)
            else:
                logger.warning('Ghostscript did not draw %s (exit status %s)', image_path, returncode)
        finally:
            if os.path.exists(temporary_path):
                os.remove(temporary_path)
    if args_dict.get('format') == 'tex':
        return f'\\includegraphics[width={image_width}in]{{{image_path}}}'
    if args_dict.get('format') == 'html':
        return f'<img src="/media/{HISTOGRAM_PATH}{png_filename}" style="width: {HISTOGRAM_HTML_WIDTH_PX}px; max-width: 100%; height: auto;"/>'

@register.filter
def answer_to_list(ans):
    # If the answer is not a list, turn it into a one-element list.
    # Then if the answer is a list of classes, return a list of their titles.
    if isinstance(ans.answer, list):
        value = ans.answer
    else:
        value = [ ans.answer ]

    if ans.question.question_type.name == 'Favorite Class':
        return [ c.emailcode() + ': ' + c.title for c in ClassSubject.objects.filter(id__in=value) ]

    return value

@register.filter
def favorite_classes(answer_list, limit=20):
    result_list = []
    class_dict = {}

    for a in answer_list:
        if isinstance(a, list):
            l = a
        else:
            l = [ a ]
        for i in l:
            ind = int(i)
            if ind in class_dict:
                class_dict[ind] += 1
            else:
                class_dict[ind] = 1

    key_list = list(class_dict.keys())
    key_list.sort(key=lambda x: -class_dict[x])

    max_count = min(limit, len(key_list))

    for key in key_list[:max_count]:
        cl = ClassSubject.objects.filter(id=key)
        if cl.count() == 1:
            result_list.append({'title': f'{cl[0].emailcode()}: {cl[0].title}', 'votes': class_dict[key]})

    return result_list

@register.filter(is_safe=True)
def dictlookup(key, dict):
    '''Get the correct column for the answer, for dump_survey.'''
    return dict[key]
