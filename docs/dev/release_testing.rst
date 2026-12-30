Release testing: URL inventory, browser crawl and checklist screenshots
=======================================================================

Before a release, three tools help make sure every page gets looked at:

- ``manage.py url_inventory`` lists every page on the site, who should be able
  to see it, and whether the crawl can visit it safely. Its CSV works as a
  manual testing checklist.
- ``deploy/release_testing/crawl.py`` visits every safe page in that list as each
  role (anonymous, student, teacher, volunteer, onsite, admin) in a real browser.
  It reports server errors, pages a role should or shouldn't have reached,
  JavaScript errors, broken assets, and a screenshot of each page.
- ``deploy/release_testing/screens.py`` works through the manual release
  checklist in a browser, item by item, and saves screenshots and database
  checks for each one, so reviewers look at screenshots instead of setting up
  each case by hand. See `Checklist screenshots`_.

The crawl complements ``testAllViews`` (``esp/program/modules/tests/testallviews.py``),
which checks every program module view as an admin through Django's test
client. The crawl adds the other roles, the non-module pages and QSD pages,
JavaScript and asset errors, and can run against a copy of real chapter data.

.. warning::

   Only crawl a **disposable copy** of a site, never a live one. The crawl
   sends only GET requests and skips views that look like they change data,
   but both checks are heuristics. ``crawl_sessions`` writes to the database
   and its output file holds working login tokens.

What the inventory contains
---------------------------

One row per URL (or URL pattern), from three sources:

- the Django URLconf, including the Django admin site;
- every ``@main_call`` / ``@aux_call`` view of every program module, with a real
  URL for each program passed with ``--program`` (default: the newest program);
- QSD pages stored in the database.

Useful columns:

``expected_roles``
    Roles the view's access decorators let through (``needs_admin``,
    ``needs_student_in_grade``, ``login_required`` and so on). Blank when access
    is decided by custom code such as ``user_passes_test``.
``crawlable`` / ``skip_reason``
    Whether the crawl visits the URL, and why not. Rows are skipped when the URL
    needs arguments (e.g. a class ID), the view only accepts POST, the view's
    name suggests it changes data (``delete``, ``signout``, ``checkin``...), or
    ``writes_on_get`` is set. A ``skip_reason`` of "no access decorator found"
    on a crawlable row means the view may still check access in its body. Pages
    under ``/manage/`` are expected to be for admins only even without one.
``writes_on_get``
    Calls in the view that look like database writes (``.save()``,
    ``.delete()``, ``.get_or_create()``...) and aren't behind a POST check.
    This reads only the view's own code, not the functions it calls. If a
    flagged write is harmless, add the view to ``GET_WRITES_REVIEWED`` in
    ``esp/utils/url_inventory.py`` with the reason, so the crawl visits it.
``kind``
    ``endpoint`` for AJAX/JSON views, which usually need query parameters.
``source``
    File and line of the view.

Every row with ``crawlable = no`` needs a manual check if it matters for the
release. Filter the CSV on that column to build the manual checklist.

Running a crawl
---------------

Run each command from the top of the repository.

1. Restore a copy of a chapter's database (or seed a dev database with
   ``esp/manage.py seed_dummy_data``) and run the release's migrations on it.
   Start the site. On a fresh dev site, load a theme first (e.g. from
   ``/themes/``) or every page will report a missing ``theme_compiled.css``.

2. Write the inventory. ``SplashDev/2026`` here and in step 3 is a seeded
   program; with a chapter's database, use the URL of one of its programs::

     esp/manage.py url_inventory --program SplashDev/2026 --out-dir /tmp/crawl

3. Create login sessions, one user per role::

     esp/manage.py crawl_sessions --program SplashDev/2026 --out /tmp/crawl/sessions.json

   For each role it picks an active user, preferring one involved in the
   program (a teacher of one of its classes, an enrolled student...) and never
   an admin, of the whole site or of one program, for the non-admin roles. The
   onsite user has a current onsite permission (for all programs, if you leave
   out ``--program``). Choose users yourself with
   ``--user teacher=jdoe``. ``--create-missing`` creates ``crawl_<role>`` users
   for roles with no suitable user; a seeded database has no onsite user, so
   add it there or the crawl skips that role. Sessions last 4 hours
   (``--hours``).

4. Install Playwright (only needed for the crawl, not the site)::

     pip install -r deploy/release_testing/requirements.txt
     playwright install chromium

5. Crawl::

     python deploy/release_testing/crawl.py \
         --inventory /tmp/crawl/inventory.json \
         --sessions /tmp/crawl/sessions.json \
         --base-url http://localhost:8000 \
         --out /tmp/crawl/results

   A site that isn't on ``localhost`` also needs ``--target-is-disposable``.
   ``--area learn --area teach`` or ``--url-regex`` narrow the crawl, and
   ``--limit 20`` makes a quick trial run. ``--help`` lists the rest.

   On a seeded dev database with ``manage.py runserver``, 525 URLs as six
   roles (about 3,150 visits) took about 16 minutes at ``--concurrency 6``.
   A copy of a large chapter will have more QSD pages and take longer.

   Each visit is saved to ``progress.jsonl`` in the output directory as it
   finishes. If the crawl is interrupted, run the same command with
   ``--resume`` to skip the visits already done.

6. Open ``/tmp/crawl/results/report.html``. Then revoke the sessions::

     esp/manage.py crawl_sessions --revoke /tmp/crawl/sessions.json

Comparing two versions
~~~~~~~~~~~~~~~~~~~~~~

Crawl the current release and the release candidate on copies of the same
database, then pass the first run's ``results.json`` to the second with
``--compare``. The report then lists every page whose outcome, status code or
verdict changed, plus pages that appeared or disappeared, and ``changes.csv``
holds the same list. Use the inventory from the newer code for both runs.

Reading the report
------------------

Each (URL, role) visit gets one verdict, most serious first:

``server-error``
    HTTP 5xx, or the page didn't load. A page that keeps navigating after it
    loads (a redirect loop) also ends up here, with the URLs it visited.
``unexpected-allow``
    The role got the page, but its access decorators say it shouldn't have.
    Check these first: they can be security problems.
``not-found``
    HTTP 404 for a role that should see the page.
``unexpected-deny``
    A role that should see the page was refused or sent to log in. Often a
    deadline or setting of the program rather than a bug, and expected for
    views with no access decorator that check access in their body.
``endpoint-error``
    An AJAX/JSON endpoint returned 5xx to a GET without its parameters. It
    should answer 400 instead, but this is lower priority than a broken page.
``js-error`` / ``asset-error``
    The page loaded but logged JavaScript errors, or a script, stylesheet,
    image or font failed to load.
``closed``
    A deadline, grade or capacity page. Check the program's setup.
``needs-input``
    HTTP 400 or 405, or ESP's "Your request could not be processed" page
    (``ESPError(log=False)``, which is sent as HTTP 500): the view wants
    parameters such as a class ID, or a POST. Low priority, but each one
    should get a manual check with real input.
``ok`` / ``info``
    Loaded as expected (``info``: access is custom, so nothing to compare).

The crawl recognises ESP's "access denied" and "deadline closed" pages by
their text. A chapter's template overrides can change that text, in which case
those pages show up as ``ok`` or ``unexpected-allow``.

The crawl exits with status 1 when there are ``server-error`` or
``unexpected-allow`` results, so it can run in CI.

Limitations
-----------

- Only GET requests with no parameters: no forms are submitted, and views
  that need an ID in the URL are listed but not visited.
- Expected roles come from decorators, not from running the access checks.
- Screenshots are for skimming; they are not compared between runs.

The crawler's own tests run without Django::

  python -m pytest deploy/release_testing

Checklist screenshots
---------------------

``deploy/release_testing/checklist.txt`` is the manual release checklist. Each
scenario in ``deploy/release_testing/scenarios/`` covers one or more of its
lines: it sets up what the item needs (a new program, a timeslot to import...),
goes through it in the browser as the right user, screenshots the key steps,
and checks the database (for example, that an imported classroom exists). The
report lists every checklist line with its screenshots and checks, and marks
as "By hand" the lines no scenario covers yet and the ones with a step that
still needs a person. Lines that only group the ones under them aren't counted.

Scenarios cover most of the checklist, from accounts and program setup through
teacher and student registration (both lotteries included) to onsite pages,
printables, surveys, custom forms and themes.

.. warning::

   Scenarios create accounts, change settings, send email and delete
   programs. Run them only on a disposable copy seeded with
   ``seed_dummy_data``, never on a site with real users' data. ``screens.py``
   refuses hosts other than ``localhost``, and sites whose email isn't saved to
   files unless given ``--allow-real-email``.

Run each command from the top of the repository.

1. Make a new, separate database to seed (the scenarios find classes by codes
   such as X1, which come out differently after ``seed_dummy_data --flush``, so
   ``screens.py`` stops if the codes aren't the expected ones), and save its outgoing email to files by
   adding this to ``esp/esp/local_settings.py``::

     # Release screenshot runs: save outgoing email to files instead of sending it
     if os.environ.get('ESP_EMAIL_FILE_PATH'):
         EMAIL_BACKEND = 'django.core.mail.backends.filebased.EmailBackend'
         EMAIL_FILE_PATH = os.environ['ESP_EMAIL_FILE_PATH']

2. Set the same variables for the server and for ``screens.py``, so both use
   that database. Give it its own memcached too: cached tags from another
   database otherwise leak into its pages::

     export DATABASE_NAME=esp_screens MEMCACHED_LOCATION=127.0.0.1:11212 \
            ESP_EMAIL_FILE_PATH=/tmp/esp-screens-mail
     memcached -d -p 11212
     esp/manage.py migrate && esp/manage.py seed_dummy_data
     esp/manage.py runserver 127.0.0.1:8001

3. In another shell with the same variables and the site's Python
   environment (with Playwright installed, as for the crawl, and
   ``poppler-utils`` for the PDF schedules)::

     python deploy/release_testing/screens.py \
         --base-url http://127.0.0.1:8001 --out /tmp/screens

   ``--only accounts`` runs one module, and ``--only program_setup.deadlines``
   one scenario, plus any scenario that makes data it needs; ``--list`` lists
   the runs. Results of partial runs are merged
   into the existing report, which keeps every warning about a failed clean-up
   until the next full run. Pages each theme draws differently (login and
   account pages, surveys, custom forms and one printable so far) run once on each theme in ``--themes`` (default
   ``bigpicture,droplets,fruitsalad``), shown in the report with a tab per
   theme; everything else runs on ``--theme``
   (default ``fruitsalad``), which the site is left on afterwards. Loading a
   theme replaces the site's current one, so this too needs a disposable copy.
   The program setup scenarios build on each other (they all use the program
   that ``program_creation`` makes), so run that module as a whole; the
   resource type and floating resource they add to Splash Dev, and the
   settings they change on it so its copy can be recognised, are put back once
   all the runs are done, and the tags of the program they delete are removed. The program management scenarios change the seeded
   Splash Dev program (moving, cancelling and re-approving classes, sending
   email to its teachers) and put most of it back afterwards, emptying the
   cache and the Ajax scheduler's change log as they do; the class they cancel
   stays cancelled. The survey scenarios add "Release check" surveys to Splash
   Dev and Spark Dev and fill them in as teacher1, student1 and student5;
   these, and the record of having filled them in, are removed once all the
   runs are done.
   The custom form scenarios do the same with two "Release check" forms
   linked to Splash Dev's teacher and student custom form modules, which are
   turned on only while a scenario needs them; the records that the forms were
   filled in are removed too, and teacher1's major and daytime phone, which the
   teacher form changes, are put back. The theme scenarios
   switch themes, change the theme settings, upload logos and recompile the
   stylesheet; each one copies the theme tags and the theme files under
   ``MEDIA_ROOT`` first and puts them back when it ends. The onsite
   scenarios check students and teachers in and out, change enrollments,
   check out a test projector and add a template override; the records,
   registrations and other rows they add are deleted when each one ends.
   While they run, Splash Dev briefly gets accounts and line items (the seed
   has none, and "Paid?" needs them), one section's timeslots move to today
   so the teacher check-in buttons work, and another's moves to the current
   time so its attendance page shows who is there now; all are undone
   afterwards.
   The teacher registration scenarios mostly register a throwaway teacher
   (``relteach``), who is deleted with their classes and records when each
   one ends; the quiz form, meetings, resource type and the ``Teacher/Webapp``
   deadline they add are removed too. The moderator scenarios turn the
   moderator module on, sign teacher5 up as a moderator and assign them to
   sections, then take all of that back off, along with the slot of
   teacher5's availability they remove and X2's schedule, which they clear.
   The student registration scenarios register a throwaway student
   (``relstudent``), who is deleted with their registrations and records
   when each one ends. While they need them, Splash Dev gets the lottery,
   lunch, extra costs, credit card and financial aid modules, accounts and
   line items, a sibling discount, fake Stripe keys (no card can be charged
   with them), lunch periods and constraints, and a ``Student/Finaid``
   deadline with the class registration deadlines closed; all of this, and
   the class settings and lottery ``priority_limit`` they change, is put back
   afterwards. The end-to-end lottery scenario (``lottery_flow``) takes three
   throwaway students through a student lottery, a two-phase class lottery
   and first-come, first-served registration on Splash Dev: the admin turns
   the lotteries on and sets their windows on the module management page,
   closes ``Student/All`` and runs both lotteries, and time passes by moving
   the program's module windows and deadlines earlier. Splash Dev's modules,
   windows, deadlines, tags and seeded enrollments (which the class lottery
   replaces) are put back afterwards. The volunteer scenarios add their own shifts to Splash Dev
   (the seeded ones use class timeslots, which the signup grid leaves out) and
   sign up a visitor, then delete the shifts, offers and the account the
   signup made. The QSD scenarios make a ``/releasecheck.html`` page and the
   static file scenario uploads a small image to ``MEDIA_ROOT/uploaded``;
   both are deleted when the scenario ends. The new-feature scenarios
   approve, reject, cancel and delete a throwaway class taught by teacher1,
   which is deleted if it is still there; the contact form scenario sets the
   ``contact_form_enabled`` tag and moves the seeded contact page aside, then
   puts both back. It also sends two messages with the form if the site has no
   reCAPTCHA keys: the form then uses Google's test keys, which let scripts
   through but need the browser and the site to reach google.com.

4. Open ``/tmp/screens/report.html``. Each scenario is marked *Failed* (a
   check failed or the scenario stopped with an error, shown with its
   traceback) or *Review* (all checks passed; the screenshots still need a
   look). The screenshots, not the checks, are the test: the checks only catch
   what the scenario thought to look for. The report opens on an overview of
   the failed lines, the steps still to do by hand and a map of the checklist; the list on the left shows one
   checklist section at a time, the counts at the top filter lines by status,
   and the search box searches every section. Click a line to see its
   screenshots and checks (failed lines start open). A link such as
   ``report.html#L35`` opens that checklist line. If removing the test data
   fails, the report and ``screens.py``'s output say so, and it exits with
   status 1.

A scenario is a function in a module listed in ``scenarios/__init__.py``,
registered with ``@scenario('checklist line', ...)``. Name a line by its text,
or by ``parent > child`` when the text alone is ambiguous. Add ``themed=True``
for pages whose look depends on the theme. The function gets a
``Run`` (see ``screens.py``) with ``login_as``, ``goto``, ``shot``, ``check``,
``manual`` (a step a person still has to do), ``note``, ``emails`` and
``show_pdf`` (which can POST a form, for printables that pick users that
way). Themed runs on the other themes come after everything else, except
scenarios that need their data when ``--themes`` leaves out ``--theme``, so data
several scenarios share is removed by a function marked ``@cleanup``, which
runs once all the runs are done. If a scenario uses data another one makes, add
``needs=['the_other_function']`` so that ``--only`` runs both.
