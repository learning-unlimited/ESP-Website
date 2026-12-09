"""The user list picker, on the communications panel of the seeded Splash Dev program."""

import re
from urllib.parse import parse_qsl, urlparse

from scenarios import scenario
from scenarios.program_management import PROG, program, submit

PANEL = f'/manage/{PROG}/commpanel'


def listcount(run):
    """The number of users the comm panel says the chosen list has."""
    m = re.search(r'There are (\d+) distinct users', run.page.inner_text('body'))
    return int(m.group(1)) if m else None


def users(kind, name):
    """The users in one of the program's lists, as ids."""
    lists = program().students() if kind == 'Student' else program().teachers()
    return set(lists[name].values_list('id', flat=True))


def in_grade_range(ids):
    """Those of the given students whose grade this school year is in the program's grade range: the
    comm panel's basic list filters students by it unless the grade filter is changed."""
    from esp.users.models import ESPUser
    prog = program()
    return {u.id for u in ESPUser.objects.filter(id__in=ids)
            if u.getGrade() and prog.grade_min <= u.getGrade() <= prog.grade_max}


def basic(run, recipient_type, base_list):
    run.goto(PANEL)
    run.page.select_option('#form_basic_list [name=recipient_type]', recipient_type)
    run.page.click('#recipient_type_next')
    entry = run.page.locator(f'#list_entry_{base_list}')
    if not entry.is_visible():
        run.page.locator('#recipient_list_options_' + recipient_type + ' button.commpanel_show_all').click()
    run.page.check(f'#list_{base_list}')


@scenario('User list modules > Spot-check "commonly used searches"...')
def common_searches(run):
    run.login_as('admin')
    run.goto(PANEL)
    links = run.page.locator('#common_searches a')
    run.shot('The commonly used searches above the list picker', locator=run.page.locator('#common_searches'))
    found = [(links.nth(i).inner_text(), links.nth(i).get_attribute('href')) for i in range(links.count())]
    run.check('There are searches for students and teachers', len(found) >= 4, found)
    for text, href in found:
        run.goto(PANEL + href)
        params = dict(parse_qsl(urlparse(href).query))
        page = run.page
        shown = {'recipient_type': page.input_value('#form_basic_list [name=recipient_type]'),
                 'base_list': page.locator('#form_basic_list [name=base_list]:checked').first.get_attribute('value')
                 if page.locator('#form_basic_list [name=base_list]:checked').count() else None}
        for key in params:
            if key not in shown:
                shown[key] = page.input_value(f'#form_basic_list [name={key}]')
        run.check(f'"{text}" fills in the picker', shown == params, f'link {params}, page {shown}')
        page.click('#recipient_type_next')
        run.shot(f'"{text}": Step 2 with the list already chosen', full_page=False)
        submit(run, page.locator('#recipient_list_done'))
        count = listcount(run)
        expected = {'enrolled': len(in_grade_range(users('Student', 'enrolled'))),
                    'class_approved': len(users('Teacher', 'class_approved'))}.get(params['base_list'])
        if expected is not None:
            run.check(f'"{text}" finds {expected} users', count == expected, count)
        else:
            run.note(f'"{text}" found {count} users.')
    run.note('The teacher searches also send the student grade filter (grades '
             f'{program().grade_min} to {program().grade_max}, the page\'s default), which no teacher matches; '
             'sr16 has the same code.')


TAB_CONTRAST = """() => {
    const a = document.querySelector('#tabs .ui-tabs-active a');
    const rgb = c => c.match(/[\\d.]+/g).slice(0, 3).map(Number);
    const lum = c => rgb(c).map(v => (v /= 255) <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)
        .reduce((t, v, i) => t + v * [0.2126, 0.7152, 0.0722][i], 0);
    const fg = getComputedStyle(a).color, bg = getComputedStyle(a.parentElement).backgroundColor;
    const [hi, lo] = [lum(fg), lum(bg)].sort((x, y) => y - x);
    return {text: a.textContent, fg, bg, ratio: (hi + 0.05) / (lo + 0.05)};
}"""


@scenario('User list modules > For basic list, spot-check set (Step 2)')
def basic_list(run):
    run.login_as('admin')
    run.goto(PANEL)
    tab = run.page.evaluate(TAB_CONTRAST)
    run.shot('The list picker tabs', locator=run.page.locator('#tabs > ul'))
    run.check(f'The selected "{tab["text"]}" tab\'s text is readable (contrast at least 3:1)', tab['ratio'] >= 3,
              f'text {tab["fg"]} on {tab["bg"]}, {tab["ratio"]:.1f}:1')
    if tab['ratio'] < 3:
        run.note("The theme's link colour rule outranks the comm panel's white text for the selected tab. "
                 "sr16's rule (#content a:link) tied with it; SR17's (#content a:not(.btn)...:link) wins.")
    for kind, name in [('Student', 'enrolled'), ('Student', 'equity_low_hours'), ('Teacher', 'class_rejected'),
                       ('Teacher', 'availability')]:
        basic(run, kind, name)
        if name == 'equity_low_hours':
            run.shot('Step 2 for students, with all the list options shown', full_page=False)
        submit(run, run.page.locator('#recipient_list_done'))
        expected = len(in_grade_range(users(kind, name)) if kind == 'Student' else users(kind, name))
        count = listcount(run)
        run.check(f'{kind}s: "{name}" gives {expected} users' + (' (in the program\'s grades)' if kind == 'Student' else ''),
                  count == expected, count)
    run.shot('The next page, which says how many users were chosen', full_page=False)


@scenario('User list modules > For combination list, spot-check some boolean combinations')
def combo_list(run):
    run.login_as('admin')
    combos = [('Teacher:class_submitted', [('and', 'class_approved', True)], 'Teacher',
               lambda: users('Teacher', 'class_submitted') - users('Teacher', 'class_approved'),
               'teachers who submitted a class AND NOT those with an approved class'),
              ('Teacher:class_approved', [('or', 'class_rejected', False)], 'Teacher',
               lambda: users('Teacher', 'class_approved') | users('Teacher', 'class_rejected'),
               'teachers with an approved class OR a rejected one'),
              ('Student:enrolled', [('and', 'equity_low_hours', False)], 'Student',
               lambda: users('Student', 'enrolled') & users('Student', 'equity_low_hours'),
               'enrolled students AND those with few class hours'),
              ('Student:enrolled', [('and', 'equity_low_hours', True)], 'Student',
               lambda: users('Student', 'enrolled') - users('Student', 'equity_low_hours'),
               'enrolled students AND NOT those with few class hours')]
    for start, parts, kind, expected, caption in combos:
        run.goto(PANEL)
        run.page.click('#tab_select_combo')
        run.page.select_option('[name=combo_base_list]', start)
        run.page.click('#combo_base_next')
        for op, name, negate in parts:
            run.page.click(f'label[for=checkbox_{op}_{name}]')
            if negate:
                run.page.click(f'label[for=checkbox_not_{name}]')
        if parts == combos[0][1]:
            run.shot(f'Combination list: {caption}', full_page=False)
        submit(run, run.page.locator('#combo_options_done'))
        want = len(expected())
        count = listcount(run)
        run.check(f'{caption.capitalize()}: {want} users', count == want, count)


def visible_filters(run):
    return [h.inner_text() for h in run.page.locator('#filter_accordion > h4:visible').all()]


@scenario('User list modules > Filters > Filtered based on the selected user type',
          'User list modules > Filters > Values are reset when switching user type')
def filters(run):
    from esp.users.models import ESPUser
    prog = program()
    run.login_as('admin')
    basic(run, 'Student', 'enrolled')
    run.page.click('#recipient_list_next')
    student_filters = visible_filters(run)
    run.shot('Step 3 for students', full_page=False)
    run.check('Students get school, grade and class filters but not teacher ones',
              {'School', 'Grade', 'Class registrations'} <= set(student_filters)
              and not {'Graduation year', 'Teaching times'} & set(student_filters), student_filters)
    run.page.locator('#filter_accordion > h4', has_text='Last name').click()
    run.page.fill('#last_name', 'Release')
    run.page.locator('#filter_accordion > h4', has_text='Grade').click()
    run.page.fill('#filter_accordion [name=grade_min]', '9')
    run.page.click('#recipient_filter_back')
    run.page.click('#recipient_list_back')
    run.page.select_option('#form_basic_list [name=recipient_type]', 'Teacher')
    run.page.click('#recipient_type_next')
    run.page.check('#list_class_approved')
    run.page.click('#recipient_list_next')
    teacher_filters = visible_filters(run)
    run.shot('Step 3 after switching to teachers', full_page=False)
    run.check('Teachers get graduation year and teaching filters but not student ones',
              {'Graduation year', 'Teaching times'} <= set(teacher_filters)
              and not {'School', 'Grade', 'Class registrations'} & set(teacher_filters), teacher_filters)
    run.check('The last name typed for students is cleared', run.page.input_value('#last_name') == '',
              run.page.input_value('#last_name'))
    run.page.click('#recipient_filter_back')
    run.page.click('#recipient_list_back')
    run.page.select_option('#form_basic_list [name=recipient_type]', 'Student')
    grades = (run.page.input_value('#filter_accordion [name=grade_min]'),
              run.page.input_value('#filter_accordion [name=grade_max]'))
    run.check("Switching back to students puts the grades back to the program's range",
              grades == (str(prog.grade_min), str(prog.grade_max)), grades)

    student = ESPUser.objects.filter(id__in=in_grade_range(users('Student', 'enrolled'))).order_by('last_name').first()
    basic(run, 'Student', 'enrolled')
    run.page.click('#recipient_list_next')
    run.page.locator('#filter_accordion > h4', has_text='Last name').click()
    run.page.fill('#last_name', student.last_name)
    run.shot(f'Filtering enrolled students by the last name "{student.last_name}"', full_page=False)
    submit(run, run.page.locator('#recipient_filter_done'))
    want = len(in_grade_range(ESPUser.objects.filter(id__in=users('Student', 'enrolled'),
                                                     last_name__icontains=student.last_name)
                              .values_list('id', flat=True)))
    run.check(f'The filter leaves {want} enrolled student(s)', listcount(run) == want, listcount(run))


@scenario('User list modules > Checklist (only on comm panel selector)')
def checklist(run):
    run.login_as('admin')
    basic(run, 'Student', 'enrolled')
    run.page.click('#recipient_list_next')
    submit(run, run.page.locator('#recipient_filter_checklist'))
    boxes = run.page.locator('form[name=checklist] input.chk')
    run.check("The checklist lists every enrolled student in the program's grades",
              boxes.count() == len(in_grade_range(users('Student', 'enrolled'))), boxes.count())
    for i in range(3):
        boxes.nth(i).check()
    run.shot('The recipient checklist with three students ticked')
    submit(run, run.page.locator('form[name=checklist] [type=submit]'))
    run.shot('The next page', full_page=False)
    run.check('Only the three ticked students are chosen', listcount(run) == 3, listcount(run))
    run.goto(f'/manage/{PROG}/printoptions')
    run.goto(f'/manage/{PROG}/studentschedules/')
    run.check('The list picker for printables has no checklist button',
              run.page.locator('#form_basic_list').count() == 1
              and run.page.locator('#recipient_filter_checklist, #combo_filter_checklist').count() == 0)
