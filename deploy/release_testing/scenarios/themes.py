"""The theme pages under /themes. Each scenario puts the site's theme tags and theme files back as it
found them, so later scenarios still see the usual theme."""

import json
import os
import shutil
import tempfile
import time
from contextlib import contextmanager

from scenarios import scenario

THEME_TAGS = ['current_theme_name', 'current_theme_params', 'current_theme_palette', 'current_theme_version',
              'theme_template_control', 'bootswatch_theme', 'prev_theme_customization', 'current_logo_version',
              'current_header_version', 'current_favicon_version']
# Under MEDIA_ROOT: what the theme pages write.
THEME_FILES = ['images', 'scripts/theme', 'styles/theme_compiled.css', 'theme_editor/themes']


@contextmanager
def theme_preserved():
    """Restore the theme tags and files on the way out."""
    from django.conf import settings
    from esp.tagdict.models import Tag
    tags = {key: Tag.objects.filter(key=key, content_type__isnull=True).values_list('value', flat=True).first()
            for key in THEME_TAGS}
    saved = tempfile.mkdtemp(prefix='themes-')
    for part in THEME_FILES:
        src = os.path.join(settings.MEDIA_ROOT, part)
        if os.path.isdir(src):
            shutil.copytree(src, os.path.join(saved, part))
        elif os.path.exists(src):
            os.makedirs(os.path.dirname(os.path.join(saved, part)), exist_ok=True)
            shutil.copy2(src, os.path.join(saved, part))
    try:
        yield
    finally:
        for part in THEME_FILES:
            dest, src = os.path.join(settings.MEDIA_ROOT, part), os.path.join(saved, part)
            if os.path.isdir(src):
                shutil.rmtree(dest, ignore_errors=True)
                shutil.copytree(src, dest)
            elif os.path.exists(src):
                shutil.copy2(src, dest)
        for key, value in tags.items():
            if value is None:
                Tag.unSetTag(key)
            else:
                Tag.setTag(key, value=value)
        shutil.rmtree(saved)


def current_theme():
    from esp.themes.controllers import ThemeController
    return ThemeController().get_current_theme()


@contextmanager
def on_fruitsalad():
    """theme_preserved, with the site on fruitsalad, for scenarios that check that theme's own markup."""
    from esp.themes.controllers import ThemeController
    with theme_preserved():
        if current_theme() != 'fruitsalad':
            ThemeController().load_theme('fruitsalad')
        yield


def template_settings():
    from esp.themes.controllers import ThemeController
    return ThemeController().get_template_settings()


def fresh_home(run):
    """The home page, past the copy the browser may have cached."""
    fresh_home.count = getattr(fresh_home, 'count', 0) + 1
    run.goto(f'/?fresh={fresh_home.count}')


def stylesheet_marker(run):
    """The compiled stylesheet's version, as the page links it."""
    return run.page.locator('link[href*="theme_compiled.css"]').first.get_attribute('href')


def choose_theme(run, name):
    """Pick a theme on /themes/select and go through whatever pages follow until the choice is saved."""
    run.goto('/themes/select')
    run.page.select_option('#id_theme', label=f'{name}')
    run.page.click('button[type=submit]:has-text("Apply")')
    run.page.wait_for_load_state()
    steps = []
    if run.page.locator('input[name=confirm_overwrite][value="1"]').count():
        steps.append('confirm overwrite')
        run.page.locator('form:has(input[name=confirm_overwrite][value="1"]) [type=submit]').first.click()
        run.page.wait_for_load_state()
    if run.page.locator('#theme_setup_form').count():
        steps.append('setup form')
        for field in ('#id_titlebar_prefix', '#id_full_group_name'):
            if run.page.locator(field).count() and not run.page.input_value(field):
                run.page.fill(field, 'Release check')
        if not run.page.locator('#nav_structure_entries > li').count():
            # The nav structure is required, and the seed site has none.
            steps.append('adding a nav tab')
            add_nav_tab(run.page)
        run.page.click('#theme_setup_form button[type=submit]')
        run.page.wait_for_load_state()
    return steps


@scenario('Theme changer (/themes/select)')
def theme_changer(run):
    with theme_preserved():
        run.login_as('admin')
        start = current_theme()
        run.goto('/themes/select')
        options = run.page.locator('#id_theme option').all_inner_texts()
        run.shot('The theme selector')
        run.check('The selector lists the themes and marks the current one',
                  f'{start} (current)' in options
                  and {'bigpicture', 'droplets'} <= {o.removesuffix(' (current)') for o in options}, options)
        fresh_home(run)
        before = stylesheet_marker(run)
        other = 'droplets' if start != 'droplets' else 'bigpicture'
        steps = choose_theme(run, other)
        run.note(f'Choosing {other} went through: {", ".join(steps) or "no extra pages"}.')
        run.check(f'The site theme is now {other}', current_theme() == other, current_theme())
        fresh_home(run)
        run.shot(f'The home page on {other}', full_page=False)
        run.check('The home page links a newly compiled stylesheet', stylesheet_marker(run) != before,
                  stylesheet_marker(run))
        choose_theme(run, start)
        run.check(f'Switching back makes {start} current again', current_theme() == start, current_theme())
        fresh_home(run)
        run.shot(f'The home page back on {start}', full_page=False)


def add_nav_tab(page, nav=None):
    nav = nav or NAV
    page.click('#nav_structure_options > button:has-text("Add tab")')
    tab = page.locator('#nav_structure_entries > li').last
    tab.locator('.data_header').fill(nav['header'])
    tab.locator('.data_header_link').fill(nav['header_link'])
    tab.locator('ul .data_text').last.fill(nav['text'])
    tab.locator('ul .data_link').last.fill(nav['link'])


NAV = {'header': 'Release check', 'header_link': '/learn/', 'text': 'Release link', 'link': '/learn/index.html'}
CONTACT = 'Release check office\nRoom 101'
LINK_TEXT = "Parents' night"


@scenario('Theme setup (/themes/setup) > Nav structure', 'Theme setup (/themes/setup) > Contact info',
          'Contact info customization (/themes/setup)')
def theme_setup(run):
    with on_fruitsalad():
        run.login_as('admin')
        page = run.page
        run.goto('/themes/setup')
        run.shot('The theme setup page')
        for field in ('#id_titlebar_prefix', '#id_full_group_name'):
            if not page.input_value(field):
                page.fill(field, 'Release check')
        page.fill('#id_contact_info', CONTACT)
        page.check('#id_show_email')

        page.click('#contact_links_options > button:has-text("Add link")')
        link = page.locator('#contact_links_entries > li').last
        link.locator('.data_text').fill(LINK_TEXT)
        link.locator('.data_link').fill('/parents.html')
        link.locator('.data_link').dispatch_event('change')

        add_nav_tab(page)
        run.shot('Adding contact info, a contact link and a nav tab', locator=page.locator('#theme_setup_form'))
        page.click('#theme_setup_form button[type=submit]')
        page.wait_for_load_state()

        saved = template_settings()
        run.check('The contact info, contact link and nav tab are saved',
                  saved.get('contact_info', '').replace('\r\n', '\n') == CONTACT
                  and {'text': LINK_TEXT, 'link': '/parents.html'}.items()
                  <= next((li for li in saved.get('contact_links', []) if li.get('link') == '/parents.html'), {}).items()
                  and any(t.get('header') == NAV['header'] for t in saved.get('nav_structure') or []),
                  json.dumps({k: saved.get(k) for k in ('contact_info', 'contact_links', 'nav_structure')})[:600])

        run.goto(NAV['link'])
        header = page.locator('#contact_info')
        run.shot('The page header with the new contact info and links', locator=page.locator('#header'))
        text = header.inner_text()
        run.check('The header shows the contact info, email and contact link',
                  'Release check office' in text and 'Room 101' in text and 'Email:' in text and LINK_TEXT in text,
                  text)
        run.check('The new tab is in the top nav', page.locator('#cross_link a', has_text=NAV['header']).count() == 1,
                  page.locator('#cross_link').inner_text())
        run.check("On a page under the tab's link, its link is in the side menu",
                  page.locator('#menu a', has_text=NAV['text'].upper()).count() == 1,
                  page.locator('#menu').inner_text())

        run.goto('/themes/setup')
        shown = page.locator('#contact_links_entries > li .data_text').evaluate_all('els => els.map(e => e.value)')
        run.shot('The setup page after saving', locator=page.locator('#id_contact_links').locator('xpath=../..'))
        run.check('Reopening the setup page shows the contact link text as saved', LINK_TEXT in shown, shown)


def image(path, colour, size, fmt='PNG'):
    from PIL import Image, ImageDraw
    img = Image.new('RGB', size, colour)
    ImageDraw.Draw(img).text((8, size[1] // 2 - 6), 'release check', fill='white')
    img.save(path, fmt)
    return path


@scenario('logo/header/favicon upload/picker interface (/themes/logos)',
          'logo/header/favicon upload/picker interface (/themes/logos) > Old logos are saved',
          'New logos, headers, and favicons are loaded immediately')
def logos(run):
    from django.conf import settings
    with on_fruitsalad(), tempfile.TemporaryDirectory() as tmp:
        run.login_as('admin')
        page = run.page
        kinds = [('logo', 'images/theme/logo.png', (120, 120), 'PNG', '#logo', 'src'),
                 ('header', 'images/theme/header.png', (900, 120), 'PNG', None, None),
                 ('favicon', 'images/favicon.ico', (32, 32), 'ICO', 'link[rel="shortcut icon"]', 'href')]
        run.goto('/themes/logos')
        run.shot('The logo editor')
        for kind, path, size, fmt, selector, attr in kinds:
            first, second = (image(f'{tmp}/{kind}-{n}.{fmt.lower()}', colour, size, fmt)
                             for n, colour in (('a', '#c0392b'), ('b', '#2c3e50')))
            current = os.path.join(settings.MEDIA_ROOT, path)

            def linked(caption=None):
                """What a new visitor's home page links (the admin's own browser may keep a cached copy)."""
                if not selector:
                    return None, None
                admin, run.page = run.page, run.browser.new_context(viewport=run.page.viewport_size).new_page()
                try:
                    run.goto('/')
                    width = run.page.locator('#logo').evaluate('img => img.complete && img.naturalWidth')
                    if caption:
                        run.shot(caption, locator=run.page.locator('#tab_sidebar'))
                    return run.page.locator(selector).first.get_attribute(attr), width
                finally:
                    run.page.context.close()
                    run.page = admin

            def saved():
                return page.locator(f'#{kind}_select option').evaluate_all('els => els.map(e => e.value).filter(v => v)')

            def same(path_a, path_b):
                with open(path_a, 'rb') as a, open(path_b, 'rb') as b:
                    return a.read() == b.read()

            before, _ = linked()
            run.goto('/themes/logos')
            count = len(saved())
            for upload in (first, second):
                time.sleep(1.1)  # saved copies are named by the second
                page.set_input_files(f'#new_{kind}', upload)
                submit = page.locator(f'button:has-text("Upload new {kind}")')
                submit.click()
                page.wait_for_load_state()
            run.check(f'The second uploaded {kind} is now the current one', same(current, second))
            run.check(f'Both uploaded {kind}s are added to the saved {kind}s', len(saved()) == count + 2,
                      f'{count} before, {len(saved())} after')
            run.shot(f'The logo editor after uploading two {kind}s', full_page=False)
            if selector:
                after, width = linked('A new visitor\'s home page after the upload' if kind == 'logo' else None)
                run.check(f'Pages link the new {kind} straight away (a new version in its URL)', after != before,
                          f'{before} -> {after}')
                if kind == 'logo':
                    run.check('A new visitor sees the new logo', width == size[0], width)
            else:
                run.note('Fruitsalad has no header image; bigpicture and droplets use header.png as a background.')

            run.goto('/themes/logos')
            earlier = [name for name in saved()
                       if same(os.path.join(settings.MEDIA_ROOT, 'images/backups', name), first)]
            run.require(f'The first uploaded {kind} is among the saved {kind}s', earlier, saved())
            page.locator(f'#{kind}_select').evaluate('(el, v) => { el.value = v; }', earlier[0])
            page.locator(f'button:has-text("Select old {kind}")').click()
            page.wait_for_load_state()
            run.check(f'Selecting the first {kind} from the saved ones makes it current again', same(current, first))
        run.shot('The logo editor at the end', full_page=False)
        run.note('The home page is sent with max-age=180 and static pages with max-age=3600, so an admin who has '
                 'just viewed them sees the old images there until the cache expires or they shift+refresh.')


EDITOR = '/themes/customize'
COLOURS = {'textColor': '#2d3436', 'linkColor': '#c0392b', 'btnPrimaryBackground': '#8e44ad'}
OPTIONAL = 'tabcolor1_accent1_color'


def theme_params():
    from esp.themes.controllers import ThemeController
    return ThemeController().get_current_params()


def compiled_css():
    from django.conf import settings
    with open(os.path.join(settings.MEDIA_ROOT, 'styles', 'theme_compiled.css')) as f:
        return f.read().lower()


def set_colour(page, name, value):
    page.evaluate('([n, v]) => $j(`[name="${n}"]`).spectrum("set", v)', [name, value])


def editor_button(page, text):
    page.locator(f'#theme-properties button:has-text("{text}"), form button:text-is("{text}")').first.click()
    page.wait_for_load_state()


def open_section(page, title):
    button = page.locator(f'button[data-bs-toggle=collapse]:text-is("{title}")')
    if 'collapsed' in (button.get_attribute('class') or ''):
        button.click()
        page.locator(button.get_attribute('data-bs-target')).wait_for(state='visible')


def full_hex(colour):
    """#08c -> #0088cc"""
    h = colour.strip().lower().lstrip('#')
    return '#' + (''.join(c * 2 for c in h) if len(h) == 3 else h)


def rgb(hex_colour):
    h = full_hex(hex_colour).lstrip('#')
    return 'rgb({}, {}, {})'.format(*(int(h[i:i + 2], 16) for i in (0, 2, 4)))


@scenario('Theme customization (/themes/customize)', 'Button, text, and link color customization',
          'Reset colors for required variables')
def colours(run):
    with on_fruitsalad():
        run.login_as('admin')
        page = run.page
        run.goto(EDITOR)
        run.shot('The theme editor')
        defaults = {n: page.locator(f'[name="{n}"]').get_attribute('data-default') for n in COLOURS}
        for name, value in COLOURS.items():
            set_colour(page, name, value)
        open_section(page, 'Links')
        run.shot('Choosing new link colours (text and primary button colours are set the same way)',
                 locator=page.locator('#links'))
        editor_button(page, 'Apply Without Saving')
        params = theme_params()
        run.check('Applying records the three colours', all(params.get(n, '').lower() == v for n, v in COLOURS.items()),
                  params)
        extra = sorted(set(params) - set(COLOURS))
        run.check('Only the changed colours are recorded as overrides', not extra,
                  f'also recorded, though unchanged: {", ".join(extra)}')
        if extra:
            run.note('The unchanged fields come back as 6-digit hex (#333333) while the theme defaults are written '
                     'short (#333), so customize_theme counts them as changed. Recorded overrides outrank a '
                     'Bootswatch theme\'s colours if one is picked later.')
        css = compiled_css()
        run.check('The recompiled stylesheet uses them', all(v in css for v in COLOURS.values()),
                  {v: v in css for v in COLOURS.values()})

        run.goto('/learn/index.html?fresh=colours')
        seen = page.evaluate('''() => {
            const link = document.querySelector('#content a:not(.btn)'), btn = document.createElement('button');
            btn.className = 'btn btn-primary'; btn.textContent = 'Primary'; document.querySelector('#content').prepend(btn);
            return {text: getComputedStyle(document.body).color, link: link && getComputedStyle(link).color,
                    button: getComputedStyle(btn).backgroundColor};
        }''')
        run.shot('A page with the new colours (a primary button added for the picture)', full_page=False)
        run.check('Body text, links and primary buttons show the new colours',
                  seen == {'text': rgb(COLOURS['textColor']), 'link': rgb(COLOURS['linkColor']),
                           'button': rgb(COLOURS['btnPrimaryBackground'])}, seen)

        run.goto(EDITOR)
        run.check('The editor shows the applied colours',
                  all(page.locator(f'[name="{n}"]').input_value().lower() == v for n, v in COLOURS.items()))
        open_section(page, 'Links')
        page.locator('[name="linkColor"]').locator('xpath=..').locator('button.reset-color').click()
        value = page.locator('[name="linkColor"]').input_value()
        run.check('"Reset Color" puts the link colour back to its default',
                  full_hex(value) == full_hex(defaults['linkColor']), f'{value}, default {defaults["linkColor"]}')
        editor_button(page, 'Apply Without Saving')
        run.goto('/learn/index.html?fresh=reset')
        link = page.evaluate("() => getComputedStyle(document.querySelector('#content a:not(.btn)')).color")
        text = page.evaluate('() => getComputedStyle(document.body).color')
        run.check('After applying, links are back to the default colour and text keeps its new one',
                  link == rgb(defaults['linkColor']) and text == rgb(COLOURS['textColor']), f'link {link}, text {text}')

        run.goto(EDITOR)
        set_colour(page, 'textColor', '#ff0000')
        applied = theme_params()
        editor_button(page, 'Reset Without Saving')
        value = page.locator('[name="textColor"]').input_value()
        run.check('"Reset Without Saving" drops an unapplied change and leaves the applied settings',
                  full_hex(value) == COLOURS['textColor'] and theme_params() == applied, value)


@scenario('Reset and remove optional fruitsalad variables', 'Reset and remove optional fruitsalad variables > '
          "Can't add these more than once", 'Theme customization (/themes/customize) > '
          'Advanced theme customization for fruitsalad/bigpicture')
def optional_and_advanced(run):
    with on_fruitsalad():
        run.login_as('admin')
        page = run.page
        run.goto(EDITOR)
        open_section(page, 'Fruitsalad Tabs')
        names = page.locator('[id^=adv_category] input[name]').evaluate_all('els => els.map(e => e.name)')
        run.check('The fruitsalad section lists only real theme variables', 'name' not in names, names)

        select = page.locator('select.select_opt_var').first
        add = page.locator('button.add_opt_var_button').first
        select.select_option(OPTIONAL)
        add.click()
        field = page.locator(f'#id_{OPTIONAL}')
        run.check('Adding an optional variable gives it a colour field', field.count() == 1, field.count())
        hidden = select.locator(f'option[value="{OPTIONAL}"]').evaluate('o => o.style.display == "none" || o.hidden')
        run.check('It is then hidden from the list of variables to add', hidden)
        select.evaluate('(s, v) => { s.value = v; }', OPTIONAL)
        add.click()
        run.check("Adding it again doesn't make a second field", page.locator(f'#id_{OPTIONAL}').count() == 1,
                  page.locator(f'#id_{OPTIONAL}').count())
        set_colour(page, OPTIONAL, '#123456')
        page.locator('[name=rounding_radius]').fill('2px')
        set_colour(page, 'tabcolor1_base_color', '#e84393')
        run.shot('An optional tab colour added, and the rounding and a tab colour changed',
                 locator=page.locator('[id^=adv_category]').first.locator('xpath=..'))
        editor_button(page, 'Apply Without Saving')
        params = theme_params()
        run.check('Applying records the optional variable and the advanced settings',
                  params.get(OPTIONAL, '').lower() == '#123456' and params.get('rounding_radius') == '2px'
                  and params.get('tabcolor1_base_color', '').lower() == '#e84393', params)
        css = compiled_css()
        run.check('The recompiled stylesheet uses them', '#123456' in css and '#e84393' in css)

        run.goto(EDITOR)
        open_section(page, 'Fruitsalad Tabs')
        field = page.locator(f'#id_{OPTIONAL}')
        run.check('The editor shows the optional variable again after reloading', field.count() == 1)
        field.locator('xpath=..').locator('button.reset-color').click()
        value = field.input_value().lower()
        run.check('"Reset Color" on the optional variable puts back its default', value != '#123456', value)
        field.locator('xpath=..').locator('button.remove-color').click()
        run.check('"Remove Variable" removes its field', page.locator(f'#id_{OPTIONAL}').count() == 0)
        shown = page.locator(f'select.select_opt_var option[value="{OPTIONAL}"]').evaluate(
            'o => o.style.display != "none" && !o.hidden')
        run.check('and offers it again in the list to add', shown)
        if not shown:
            run.note('The option keeps its hidden attribute, which jQuery\'s .show() no longer overrides now that '
                     'Bootstrap 5 styles [hidden] with display: none !important. It comes back after a reload.')
        editor_button(page, 'Apply Without Saving')
        run.check('After applying, the optional variable is no longer set', OPTIONAL not in theme_params(),
                  theme_params())

        steps = choose_theme(run, 'bigpicture')
        run.require('The site is on bigpicture for its advanced settings', current_theme() == 'bigpicture', steps)
        run.goto(EDITOR)
        open_section(page, 'Advanced')
        adv = page.locator('[id^=adv_category] input[name]').evaluate_all('els => els.map(e => e.name)')
        run.check('Bigpicture has its own advanced settings', {'accent1', 'accent2', 'h1FontSize'} <= set(adv), adv)
        set_colour(page, 'accent1', '#16a085')
        page.locator('[name=h1FontSize]').fill('30px')
        run.shot('Bigpicture\'s advanced settings, changed',
                 locator=page.locator('[id^=adv_category]').first.locator('xpath=..'))
        editor_button(page, 'Apply Without Saving')
        params = theme_params()
        run.check('Applying records them', params.get('accent1', '').lower() == '#16a085'
                  and params.get('h1FontSize') == '30px', params)
        fresh_home(run)
        run.shot('The home page on bigpicture with the new accent', full_page=False)
