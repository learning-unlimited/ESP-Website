"""Template overrides, statistics and generic program links."""

from scenarios import scenario
from scenarios.program_management import PROG, submit

SPARK = 'SparkDev/2026'
OVERRIDE = 'inclusion/program/class_catalog_core.html'
MARK = 'release-check-override'


def marks(run, path, user):
    """How many times the override's marker shows on a page, and the marker texts, as a user."""
    if user:
        run.login_as(user)
    else:
        run.new_context()
    run.goto(path)
    found = run.page.locator(f'.{MARK}')
    return found.count(), sorted(set(found.all_inner_texts()))


def catalogs(run):
    """The marker on both programs' catalogs, for a visitor and a student."""
    return {f'{prog} as {user or "a visitor"}': marks(run, f'/learn/{prog}/catalog', user)
            for prog in (PROG, SPARK) for user in (None, 'student1')}


@scenario('Template overrides (use themes for most things) should take effect immediately everywhere...')
def template_overrides(run):
    from django.conf import settings
    from esp.utils.models import TemplateOverride
    TemplateOverride.objects.filter(name=OVERRIDE).delete()
    before = catalogs(run)
    run.check('Before the override, no catalog shows the marker', all(n == 0 for n, _ in before.values()), before)

    run.login_as('admin')
    run.goto('/admin/utils/templateoverride/add/')
    run.page.fill('#id_name', OVERRIDE)
    run.page.click('#load-default-template-btn')
    run.page.wait_for_function("document.querySelector('#id_content').value.length > 0")
    with open(f'{settings.PROJECT_ROOT}/templates/{OVERRIDE}', encoding='utf-8') as f:
        default = f.read()
    run.check('"Load default template" fills in the template as it is on disk',
              run.page.input_value('#id_content').strip() == default.strip())
    run.page.fill('#id_content', f'<p class="{MARK}">Release check override, version 1</p>\n' + default)
    run.shot('Adding an override of the catalog entry template (default loaded, a marker line added)')
    submit(run, run.page.locator('[name=_save]'))
    override = TemplateOverride.objects.filter(name=OVERRIDE).first()
    run.require('The override was saved', override is not None)
    try:
        after = catalogs(run)
        run.goto(f'/learn/{PROG}/catalog')
        run.shot('The Splash Dev catalog straight after saving: each class shows the marker')
        run.check('Straight away, every catalog shows version 1 on each class',
                  all(n > 0 and texts == ['Release check override, version 1'] for n, texts in after.values()), after)

        run.login_as('admin')
        run.goto(f'/admin/utils/templateoverride/{override.id}/change/')
        run.page.fill('#id_content', run.page.input_value('#id_content').replace('version 1', 'version 2'))
        submit(run, run.page.locator('[name=_save]'))
        edited = catalogs(run)
        run.check('After editing it, every catalog shows version 2 straight away',
                  all(n > 0 and texts == ['Release check override, version 2'] for n, texts in edited.values()), edited)
        run.login_as('admin')
        run.goto(f'/manage/templateoverride/{override.id}')
        run.shot('The difference between the override and the template on disk')
    finally:
        run.login_as('admin')
        for o in TemplateOverride.objects.filter(name=OVERRIDE):
            run.goto(f'/admin/utils/templateoverride/{o.id}/delete/')
            submit(run, run.page.locator('[type=submit]', has_text="Yes"))
    gone = catalogs(run)
    run.check('After deleting it, no catalog shows the marker', all(n == 0 for n, _ in gone.values()), gone)


STAT_QUERIES = ['demographics', 'zipcodes', 'schools', 'startreg', 'repeats', 'heardabout', 'hours',
                'student_reg', 'teacher_reg', 'class_reg']


def splash_teachers():
    """Teachers the statistics form counts: those in the teacher lists the form offers."""
    from esp.program.models import Program
    lists = Program.objects.get(url=PROG).teachers()
    return {u.id for name in ('teacher_profile', 'class_proposed', 'class_approved', 'class_rejected',
                              'teacher_survey') for u in lists[name]}


def wait_for_chart(page):
    """Let a chart on the page finish its drawing animation, which hides the lines at first."""
    if page.locator('.highcharts-container').count():
        page.wait_for_timeout(1500)


@scenario('Multi-program statistics page: /manage/statistics/')
def statistics(run):
    run.login_as('admin')
    run.goto('/manage/statistics/')
    run.shot('The statistics page')
    failed = {}
    for query in STAT_QUERIES:
        run.goto('/manage/statistics/')
        page = run.page
        page.select_option('[name=query]', query)
        page.wait_for_load_state('networkidle')
        label = page.locator(f'[name=query] option[value={query}]').inner_text()
        if page.is_checked('[name=program_type_all]'):
            page.uncheck('[name=program_type_all]')
        page.select_option('[name=program_type]', 'SplashDev')
        submit(run, page.locator('input[value="Go!"]'))
        result = page.locator('#result')
        text = result.inner_text() if result.count() else ''
        if 'matched by the query' not in text or 'error' in text.lower():
            failed[query] = text[:200]
        if query == 'teacher_reg':
            matched = text.split(' users were matched')[0].strip()
            run.check('The teacher query matches as many users as Splash Dev has teachers',
                      matched == str(len(splash_teachers())), f'{matched} matched, {len(splash_teachers())} teachers')
        wait_for_chart(page)
        run.shot(f'{label} (Splash Dev)', locator=result if result.count() else None)
    run.check('Each query returns results for Splash Dev', not failed, failed)
    run.note('With several programs, a line near the top of a chart can sit under the legend. '
             'The numbers are in the tables above the charts.')
    run.goto('/manage/statistics/')
    run.page.select_option('[name=query]', 'student_reg')
    run.page.wait_for_load_state('networkidle')
    if not run.page.is_checked('[name=program_type_all]'):
        run.page.check('[name=program_type_all]')
    submit(run, run.page.locator('input[value="Go!"]'))
    wait_for_chart(run.page)
    text = run.page.locator('#result').inner_text()
    run.shot('How many students registered, across all programs', locator=run.page.locator('#result'))
    run.check('Across all programs, both Splash Dev and Spark Dev are listed',
              'Splash Dev' in text and 'Spark Dev' in text, text[:300])


@scenario('Generic program links ([site].learningu.org/[tl]/[one]/current/[view])')
def generic_links(run):
    links = [('student1', '/learn/SplashDev/current/catalog', f'/learn/{PROG}/catalog'),
             ('teacher1', '/teach/SparkDev/current/teacherreg', f'/teach/{SPARK}/teacherreg'),
             ('admin', '/manage/SplashDev/current/dashboard', f'/manage/{PROG}/dashboard')]
    for user, link, real in links:
        run.login_as(user)
        status = run.goto(link)
        title = run.page.title()
        run.goto(real)
        run.check(f'{link} shows the same page as {real}', status == 200 and run.page.title() == title,
                  f'{status} "{title}" vs "{run.page.title()}"')
        run.goto(link)
        run.shot(f'{link} as {user}', full_page=False)
    status = run.goto('/learn/NoSuchProgram/current/catalog')
    run.check('A program type that does not exist gives "not found"', status == 404, status)
    run.shot('/learn/NoSuchProgram/current/catalog', full_page=False)
