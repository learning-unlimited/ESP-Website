"""The user list picker, on the communications panel of the seeded Splash Dev program."""

import csv
import io
import re
from collections import Counter
from html import escape
from urllib.parse import parse_qsl, urlparse

from scenarios import scenario
from scenarios.program_management import PROG, program, submit

PANEL = f'/manage/{PROG}/commpanel'
LISTGEN = f'/manage/{PROG}/selectList'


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


def not_graduated(gradyear_min):
    """The number of teachers whose latest profile gives a graduation year from gradyear_min on, which is
    how the comm panel's graduation year filter picks them."""
    from esp.users.models import ESPUser
    years = [str(y) for y in range(int(gradyear_min), 2120)]
    return ESPUser.objects.filter(groups__name='Teacher', registrationprofile__most_recent_profile=True,
                                  registrationprofile__teacher_info__graduation_year__in=years).distinct().count()


def basic(run, recipient_type, base_list, path=PANEL):
    run.goto(path)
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
        if 'gradyear_min' in params:
            expected = not_graduated(params['gradyear_min'])
        if expected is not None:
            run.check(f'"{text}" finds {expected} users', count == expected, count)
        else:
            run.note(f'"{text}" found {count} users.')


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


def offered(run, name):
    """The labels of the options the list generator offers for a field."""
    if name == 'fields':
        return run.page.locator('[name=fields]').evaluate_all('els => els.map(e => e.labels[0].innerText.trim())')
    return [o for o in run.page.locator(f'[name={name}] option').all_inner_texts() if o.strip()]


def list_options(run, recipient_type, base_list):
    """Choose a basic list on the list generator and go on to its output options."""
    basic(run, recipient_type, base_list, path=LISTGEN)
    submit(run, run.page.locator('#recipient_list_done'))


def csv_table(rows, caption):
    head, *body = rows
    cells = ''.join(f'<th>{escape(c)}</th>' for c in head)
    lines = ''.join('<tr>' + ''.join(f'<td>{escape(c)}</td>' for c in r) + '</tr>' for r in body)
    return (f'<style>body{{font:14px sans-serif;margin:16px}}td,th{{border:1px solid #999;padding:3px 8px}}'
            f'table{{border-collapse:collapse}}</style><p>{escape(caption)}</p><table><tr>{cells}</tr>{lines}</table>')


@scenario('User list modules > After selecting which users, make sure the following work: > Fields',
          'User list modules > After selecting which users, make sure the following work: > Split By',
          'User list modules > After selecting which users, make sure the following work: > Output Type')
def list_output(run):
    from esp.users.models import ESPUser
    run.login_as('admin')
    page = run.page
    # Unlike the comm panel, the list generator doesn't default to the program's grade range.
    students = ESPUser.objects.filter(id__in=users('Student', 'enrolled'), is_active=True)

    list_options(run, 'Student', 'enrolled')
    run.shot('The list generator\'s options for enrolled students')
    fields, splits = offered(run, 'fields'), offered(run, 'split_by')
    run.check('Students are offered student fields but not teacher ones',
              {'Grad Year', 'Guardian Name', 'School'} <= set(fields) and not {'Major', 'Affiliation'} & set(fields),
              fields)
    run.check('Split By offers the same fields', splits == fields, splits)
    run.check('The page counts the chosen students', f'You have selected {students.count()} users' in
              page.inner_text('body'), students.count())

    page.check('[name=fields][value="14_gradyear"]')
    page.select_option('[name=split_by]', '14_gradyear')
    page.select_option('[name=output_type]', 'html')
    run.shot('Adding Grad Year, split by Grad Year, as HTML', locator=page.locator('form:has([name=split_by])'))
    options = page.url
    submit(run, page.locator('input[value=Go]'))
    run.shot('The HTML list, split by graduation year')
    headings = page.locator('h2').all_inner_texts()
    sizes = {h: page.locator('div', has=page.locator('h2', has_text=h)).locator('tr').count() - 1 for h in headings}
    want = Counter(s.getLastProfile().student_info.graduation_year for s in students)
    got = {int(h.rsplit('=', 1)[1]): n for h, n in sizes.items()}
    run.check('There is one table per graduation year, holding that year\'s students', got == dict(want),
              f'page {got}, profiles {dict(want)}')
    head = page.locator('table').first.locator('th').all_inner_texts()
    run.check('The tables have the chosen columns', head == ['Username', 'First Name', 'Last Name', 'E-mail',
                                                                'Grad Year'], head)

    page.go_back()
    page.wait_for_load_state()
    if page.url != options:
        run.goto(options)
    page.select_option('[name=split_by]', '')
    page.select_option('[name=output_type]', 'csv')
    with page.expect_download() as info:
        page.click('input[value=Go]')
    download = info.value
    rows = list(csv.reader(io.StringIO(open(download.path(), encoding='utf-8').read())))
    rows = [r for r in rows if r]
    run.check('CSV output downloads as user_list.csv', download.suggested_filename == 'user_list.csv',
              download.suggested_filename)
    run.check('The CSV has the chosen columns and a row per student',
              rows[0] == ['#', 'Username', 'First Name', 'Last Name', 'E-mail', 'Grad Year']
              and sorted(r[1] for r in rows[1:]) == sorted(students.values_list('username', flat=True)),
              f'{rows[0]}, {len(rows) - 1} rows')
    page.set_content(csv_table(rows, 'user_list.csv, as downloaded'))
    run.shot('The downloaded CSV, shown as a table')

    list_options(run, 'Teacher', 'class_approved')
    fields = offered(run, 'fields')
    run.shot('The list generator\'s options for teachers', locator=page.locator('form:has([name=split_by])'))
    run.check('Teachers are offered teacher fields but not student ones',
              {'Major', 'Affiliation', 'Grad Year'} <= set(fields)
              and not {'Guardian Name', 'Date of Birth', 'Gender'} & set(fields), fields)
