=======================================================
 Stable Release 17: headline changes to announce
=======================================================

.. contents:: :local:

About this list
===============

A working list of the largest **user-facing** changes since stable release 16, as source material for announcements to chapter admins. The full changelog is being drafted separately in `#6383 <https://github.com/learning-unlimited/ESP-Website/pull/6383>`__.

- **Scope:** everything merged to ``main`` since ``stable-release-16`` branched off (October 9, 2025), up to `#6403 <https://github.com/learning-unlimited/ESP-Website/pull/6403>`__ (December 23, 2026).
- **Left out:** the Django and Python upgrades, tests, CI, refactoring and small fixes.
- **Screenshots:** taken from a demo site running ``main`` with made-up data. Five features (7, 13, 18, 19 and 20) don't have one yet.
- **Not final:** entries marked *May change* have open pull requests that could alter them before the release.

Suggested order
===============

1. **Changes admins need to act on or plan around:** themes (1), registration layout (2), module timeline (3), lotteries (4), lunch constraints (5), and the new password rules (under `Also notable`_).
2. **New tools that save admins time:** management page (6), refunds (7), testing mode (8), batch registration (9), class flags (10), communications panel (11), filter permissions (12), schedule and catalog deadlines (13), recurring scheduling (14).
3. **Improvements for teachers and program day:** class drafts (15), teacher events (16), surveys (17), page editing (18), check-in and onsite (19), printables (20).

Headline features
=================

1. New look: Bootstrap 5 and Bootswatch themes
----------------------------------------------

Every bundled theme has moved from Bootstrap 2 to Bootstrap 5. The theme editor also has a new "Bootswatch Theme" section, where admins can pick one of 22 ready-made looks as a starting point and then change individual colors and fonts.

**Heads-up:** pages may look slightly different after the upgrade, so chapters should check their home page and any custom templates. On droplets sites with a customized page background, the main content will appear on a white panel until "Content Background" is set to match.

*May change:* `#6365 <https://github.com/learning-unlimited/ESP-Website/pull/6365>`__ (open) would add a warning about low-contrast text colors.

PRs: `#5806 <https://github.com/learning-unlimited/ESP-Website/pull/5806>`__, `#5816 <https://github.com/learning-unlimited/ESP-Website/pull/5816>`__, `#5817 <https://github.com/learning-unlimited/ESP-Website/pull/5817>`__, `#5862 <https://github.com/learning-unlimited/ESP-Website/pull/5862>`__, `#5936 <https://github.com/learning-unlimited/ESP-Website/pull/5936>`__, `#6089 <https://github.com/learning-unlimited/ESP-Website/pull/6089>`__ (droplets content background), `#6004 <https://github.com/learning-unlimited/ESP-Website/pull/6004>`__ (droplets footer), `#6210 <https://github.com/learning-unlimited/ESP-Website/pull/6210>`__ (navigation icons), `#6367 <https://github.com/learning-unlimited/ESP-Website/pull/6367>`__ (theme editor fixes)

.. figure:: ../../images/announcements/bootswatch_themes.png

   The same page with the default droplets theme, and with the Flatly, Minty and United Bootswatch themes

2. Registration checklist on every step
---------------------------------------

Students and teachers now see their registration checklist beside almost every registration step, not just on the main page. It has a progress bar and a link to the next required step, and it collapses on phones. The profile form and the teacher registration main page have also been redesigned.

**Heads-up:** the student and teacher "Progress mode" settings are replaced by a single "Show checklist" checkbox. Programs that used checkboxes or the progress bar keep the checklist on; programs that used neither keep it off.

PRs: `#4379 <https://github.com/learning-unlimited/ESP-Website/pull/4379>`__, `#5034 <https://github.com/learning-unlimited/ESP-Website/pull/5034>`__, `#6132 <https://github.com/learning-unlimited/ESP-Website/pull/6132>`__, `#6142 <https://github.com/learning-unlimited/ESP-Website/pull/6142>`__, `#6146 <https://github.com/learning-unlimited/ESP-Website/pull/6146>`__, `#6147 <https://github.com/learning-unlimited/ESP-Website/pull/6147>`__, `#6207 <https://github.com/learning-unlimited/ESP-Website/pull/6207>`__, `#6379 <https://github.com/learning-unlimited/ESP-Website/pull/6379>`__

.. figure:: ../../images/teacherreg/checklist_beside_content.png

   The checklist beside a teacher registration step

.. figure:: ../../images/teacherreg/checklist_collapsed_phone.png

   The checklist on a phone

3. Module management timeline
-----------------------------

The module management page is now a timeline. Admins can add modules, drag them into order, and click one to set its title, when it opens and closes, and whether it is required. The registration checklist shows students and teachers when a step opens or that it has closed.

**Heads-up:** setting a module's dates also sets the matching deadline, if it has one. This doesn't override a broader deadline: if "All teacher deadlines" is open, for example, teachers can still reach a module by its link before it opens.

PRs: `#5810 <https://github.com/learning-unlimited/ESP-Website/pull/5810>`__, `#5834 <https://github.com/learning-unlimited/ESP-Website/pull/5834>`__, `#5841 <https://github.com/learning-unlimited/ESP-Website/pull/5841>`__, `#5842 <https://github.com/learning-unlimited/ESP-Website/pull/5842>`__, `#5856 <https://github.com/learning-unlimited/ESP-Website/pull/5856>`__, `#5859 <https://github.com/learning-unlimited/ESP-Website/pull/5859>`__, `#5881 <https://github.com/learning-unlimited/ESP-Website/pull/5881>`__, `#5895 <https://github.com/learning-unlimited/ESP-Website/pull/5895>`__, `#5939 <https://github.com/learning-unlimited/ESP-Website/pull/5939>`__ (dates on the new program form), `#4160 <https://github.com/learning-unlimited/ESP-Website/pull/4160>`__, `#4059 <https://github.com/learning-unlimited/ESP-Website/pull/4059>`__, `#6378 <https://github.com/learning-unlimited/ESP-Website/pull/6378>`__

.. figure:: ../../images/announcements/module_timeline.png

   Teacher modules on the timeline

4. Clearer lotteries
--------------------

- With "Force show required modules" on, students are held at the class lottery until it closes, and at the student lottery (phase zero) until they are selected. The checklist tells them what they are waiting for and which steps come next.
- In two-phase registration, students now submit their preferences with a button, see a confirmation page, and get an email summary.
- The class lottery assigns lunch periods itself, so there is no separate script to run afterward, and it reports enrollment statistics.
- The new ``twophase_min_classes`` tag sets how many classes a student must star before submitting.
- The student lottery modules are now called "Program Lottery", though some student-facing text still says "student lottery".

**Heads-up:** the class lottery module no longer needs to be disabled once the lottery is over. Its close date does that.

*May change:* `#6370 <https://github.com/learning-unlimited/ESP-Website/pull/6370>`__, `#6371 <https://github.com/learning-unlimited/ESP-Website/pull/6371>`__ and `#6372 <https://github.com/learning-unlimited/ESP-Website/pull/6372>`__ (all open) change what students can do before and after the student lottery.

PRs: `#6160 <https://github.com/learning-unlimited/ESP-Website/pull/6160>`__, `#6373 <https://github.com/learning-unlimited/ESP-Website/pull/6373>`__, `#4447 <https://github.com/learning-unlimited/ESP-Website/pull/4447>`__, `#6184 <https://github.com/learning-unlimited/ESP-Website/pull/6184>`__, `#4376 <https://github.com/learning-unlimited/ESP-Website/pull/4376>`__, `#5632 <https://github.com/learning-unlimited/ESP-Website/pull/5632>`__, `#3999 <https://github.com/learning-unlimited/ESP-Website/pull/3999>`__

.. figure:: ../../images/studentreg/lottery_steps_after_lotteries.png

   The student lottery page, with the steps that open after each lottery

.. figure:: ../../images/studentreg/lottery_all_set.png

   After submitting class preferences, while the class lottery is still open

5. Lunch constraints that warn instead of block
-----------------------------------------------

Lunch constraints can now either warn students that their schedule is missing a lunch period or block changes that would break the rule. A student whose schedule already breaks the rule is never stuck. The "autocorrect" option, which adds a free lunch period automatically, works again.

**Heads-up:** existing programs keep blocking students. New programs only warn unless "Enforce" is checked.

PR: `#6051 <https://github.com/learning-unlimited/ESP-Website/pull/6051>`__

.. figure:: ../../images/announcements/lunch_constraints.png

   The new "Enforce" option on the Lunch Constraints page

6. Redesigned program management page
-------------------------------------

The main management page now opens with setup steps (as a timeline or a checklist) and a banner showing how many are left. Tools are grouped into collapsible sections, and a search box finds pages by name or keyword. Banners on program pages list any tag settings that differ from the defaults.

PRs: `#4503 <https://github.com/learning-unlimited/ESP-Website/pull/4503>`__, `#4255 <https://github.com/learning-unlimited/ESP-Website/pull/4255>`__, `#5830 <https://github.com/learning-unlimited/ESP-Website/pull/5830>`__, `#6063 <https://github.com/learning-unlimited/ESP-Website/pull/6063>`__, `#4670 <https://github.com/learning-unlimited/ESP-Website/pull/4670>`__ and `#5377 <https://github.com/learning-unlimited/ESP-Website/pull/5377>`__ (tag banners), `#5422 <https://github.com/learning-unlimited/ESP-Website/pull/5422>`__ (tag search)

.. figure:: ../../images/announcements/management_page.png

   Setup steps and tool search on the management page

7. Refunds from the website
---------------------------

Admins of programs that take Stripe payments can now issue full or partial refunds themselves: search for a student, see what they paid and what has been refunded, and submit. Refunds are recorded in the program's accounting, and LU's CFO is emailed each time. The accounting pages also gain a revenue summary and donation and admission totals.

**Heads-up:** the page only shows transactions from the last 180 days. Older refunds still go through cfo@learningu.org.

PRs: `#4221 <https://github.com/learning-unlimited/ESP-Website/pull/4221>`__, `#4568 <https://github.com/learning-unlimited/ESP-Website/pull/4568>`__, `#4945 <https://github.com/learning-unlimited/ESP-Website/pull/4945>`__, `#5036 <https://github.com/learning-unlimited/ESP-Website/pull/5036>`__, `#5568 <https://github.com/learning-unlimited/ESP-Website/pull/5568>`__

Screenshot needed: the results table only appears with real Stripe data.

8. Admin Testing Mode
---------------------

Each program can have a test student and a test teacher account. Admins can switch into either one to go through registration exactly as a real user would, then wipe everything the account did. A related page can wipe one user's registration data for a program.

**Heads-up:** this is an optional module, so it must be added to the program first. Test accounts appear in communications panel lists and most printables until they are reset.

PRs: `#4422 <https://github.com/learning-unlimited/ESP-Website/pull/4422>`__, `#4116 <https://github.com/learning-unlimited/ESP-Website/pull/4116>`__

.. figure:: ../../images/announcements/testing_mode.png

   Going through student registration in testing mode

9. Batch class registration
---------------------------

Admins can enroll a whole group of students in one class section: choose the students with the usual user search, pick the section, and review the result for each student. Schedule conflicts and full sections are reported, and the size limit can be overridden.

**Heads-up:** this is an optional module, so it must be added to the program first.

PR: `#4202 <https://github.com/learning-unlimited/ESP-Website/pull/4202>`__

.. figure:: ../../images/announcements/batch_registration.png

   Choosing the section for a group of students

10. More useful class flags
---------------------------

- Flag types can be shown to teachers, with an optional email when one is added.
- Flags can be marked as resolved instead of deleted.
- "Add Flag to All" flags every class matching a search, and can also create a rule that flags matching classes whenever they are saved.

PRs: `#4214 <https://github.com/learning-unlimited/ESP-Website/pull/4214>`__, `#4575 <https://github.com/learning-unlimited/ESP-Website/pull/4575>`__, `#4975 <https://github.com/learning-unlimited/ESP-Website/pull/4975>`__, `#6281 <https://github.com/learning-unlimited/ESP-Website/pull/6281>`__

.. figure:: ../../images/announcements/flag_all.png

   Flagging every class that matches a search

11. Safer mass emails
---------------------

- The preview page can send a test copy to yourself.
- Admins are warned before emailing 2,000 or more people, emailing parents or emergency contacts, using a list with no grade filter, or linking to a different program.
- People on several class or section lists no longer get duplicate emails.
- New lists cover students with, for example, incomplete or unconfirmed registrations.
- Emails can fill in the program's dates and teacher registration deadline.

PRs: `#4372 <https://github.com/learning-unlimited/ESP-Website/pull/4372>`__, `#4311 <https://github.com/learning-unlimited/ESP-Website/pull/4311>`__, `#4254 <https://github.com/learning-unlimited/ESP-Website/pull/4254>`__, `#4722 <https://github.com/learning-unlimited/ESP-Website/pull/4722>`__, `#4090 <https://github.com/learning-unlimited/ESP-Website/pull/4090>`__, `#6275 <https://github.com/learning-unlimited/ESP-Website/pull/6275>`__, `#3982 <https://github.com/learning-unlimited/ESP-Website/pull/3982>`__

.. figure:: ../../images/announcements/comm_preview.png

   Sending a test email from the preview page

12. Permissions for groups of users
-----------------------------------

Admins can now open a deadline early (or keep it open longer) for any group they can search for, such as all 7th graders or one school, instead of adding people one at a time. Users who match later are included automatically.

PRs: `#4335 <https://github.com/learning-unlimited/ESP-Website/pull/4335>`__, `#6386 <https://github.com/learning-unlimited/ESP-Website/pull/6386>`__

.. figure:: ../../images/announcements/filter_permission.png

   Choosing who gets a filter permission

13. Deadlines that hide schedules and the catalog
-------------------------------------------------

- Close the new ``Teacher/Classes/Schedule`` deadline to hide rooms and times from teachers until the schedule is final.
- Closing the ``Student/Catalog`` deadline now hides the course catalog, including the PDF, from students and visitors.
- Separately, the ``separate_catalog_pages`` tag splits a long catalog into one page per category.

**Heads-up:** the schedule deadline has no effect while ``Teacher/All`` or ``Teacher/Classes/All`` is open.

PRs: `#4671 <https://github.com/learning-unlimited/ESP-Website/pull/4671>`__, `#4791 <https://github.com/learning-unlimited/ESP-Website/pull/4791>`__, `#4441 <https://github.com/learning-unlimited/ESP-Website/pull/4441>`__

No screenshot: the change is what teachers and students don't see.

14. Recurring class scheduling
------------------------------

For multi-week programs, the AJAX scheduler's new "Recurring scheduling mode" schedules one section at several separate times in the same room. The ``multiweek_schedule`` tag lists each meeting on its own row in printed schedules. The scheduler also gains pop-up messages and color legends for its checks.

**Known problem:** on ``main`` as of December 24, 2026, meetings can't be added to a section that was already scheduled when the page loaded. The scheduler says the slots "must be in the same room" even when they are. Unscheduling the section first avoids it. Fix this before announcing.

PRs: `#5865 <https://github.com/learning-unlimited/ESP-Website/pull/5865>`__, `#5902 <https://github.com/learning-unlimited/ESP-Website/pull/5902>`__ (pop-up messages), `#6171 <https://github.com/learning-unlimited/ESP-Website/pull/6171>`__ (legends)

.. figure:: ../../images/announcements/recurring_scheduling.png

   Choosing three weekly meetings (outlined in blue) for one section

15. Class registration drafts
-----------------------------

Teachers can save an unfinished class as a draft and come back to it. Drafts are hidden from students and don't count as submitted classes. Each teacher can have one draft for regular classes and one for open classes (walk-ins).

PR: `#5267 <https://github.com/learning-unlimited/ESP-Website/pull/5267>`__

.. figure:: ../../images/announcements/class_draft.png

   A draft in a teacher's class list

16. Calendar for teacher events
-------------------------------

Teachers sign up for interviews and trainings on a weekly calendar instead of from dropdown menus. Admins can also create their own types of teacher events, but those don't appear on the calendar yet.

*May change:* `#6380 <https://github.com/learning-unlimited/ESP-Website/pull/6380>`__ (open) reworks this calendar and fixes sign-ups being lost.

PRs: `#5253 <https://github.com/learning-unlimited/ESP-Website/pull/5253>`__, `#4291 <https://github.com/learning-unlimited/ESP-Website/pull/4291>`__

.. figure:: ../../images/announcements/teacher_events.png

   Interview and training times on the calendar

17. Better surveys
------------------

- Survey questions can be downloaded as a CSV file and imported from one, with a template and a preview.
- Teachers can see feedback for every class they have taught, across all programs, on one page.
- The results and "Top-Rated Classes" pages have been redesigned, and averages are no longer rounded down.

PRs: `#5149 <https://github.com/learning-unlimited/ESP-Website/pull/5149>`__, `#6403 <https://github.com/learning-unlimited/ESP-Website/pull/6403>`__, `#4406 <https://github.com/learning-unlimited/ESP-Website/pull/4406>`__, `#4216 <https://github.com/learning-unlimited/ESP-Website/pull/4216>`__, `#3948 <https://github.com/learning-unlimited/ESP-Website/pull/3948>`__

.. figure:: ../../images/announcements/survey_csv.png

   Importing survey questions from a CSV file

18. Easier page editing
-----------------------

- Images can be dragged, pasted or uploaded straight into the page editor (up to 25 MB each).
- Editable pages and text blocks have a history, and earlier versions can be restored.
- A new Site Media Manager handles files that don't belong to a program, such as campus maps.
- Teachers can edit their class pages in place.

PRs: `#4249 <https://github.com/learning-unlimited/ESP-Website/pull/4249>`__, `#4358 <https://github.com/learning-unlimited/ESP-Website/pull/4358>`__, `#4525 <https://github.com/learning-unlimited/ESP-Website/pull/4525>`__, `#6349 <https://github.com/learning-unlimited/ESP-Website/pull/6349>`__, `#6170 <https://github.com/learning-unlimited/ESP-Website/pull/6170>`__

Screenshot needed: the version history of a page with several edits would show this best.

19. Smoother check-in and program day
-------------------------------------

- Rapid check-in finds students by first name and can be narrowed by grade and last name.
- Barcode check-in can record forms and payment, like regular check-in.
- Accidentally marking a student as attending a class can be undone.
- Teachers who checked in the day before are labeled on the teacher check-in page.
- The class changes grid refreshes every 30 seconds instead of every 5 minutes and can open a student's schedule as a PDF.
- The student webapp has a class search.

PRs: `#4256 <https://github.com/learning-unlimited/ESP-Website/pull/4256>`__, `#3952 <https://github.com/learning-unlimited/ESP-Website/pull/3952>`__, `#4914 <https://github.com/learning-unlimited/ESP-Website/pull/4914>`__, `#4867 <https://github.com/learning-unlimited/ESP-Website/pull/4867>`__, `#5953 <https://github.com/learning-unlimited/ESP-Website/pull/5953>`__, `#5256 <https://github.com/learning-unlimited/ESP-Website/pull/5256>`__, `#4524 <https://github.com/learning-unlimited/ESP-Website/pull/4524>`__, `#4688 <https://github.com/learning-unlimited/ESP-Website/pull/4688>`__, `#4729 <https://github.com/learning-unlimited/ESP-Website/pull/4729>`__, `#5946 <https://github.com/learning-unlimited/ESP-Website/pull/5946>`__

Screenshot needed: these are best shown on a site with a program under way.

20. Easier printing
-------------------

- Schedules for more than one student are created as PDFs in the background, so large batches no longer time out.
- Students can opt out of a printed schedule. They are left out of batch printing and shown their check-in barcode instead.
- Teacher schedules and nametags can be sorted by first class, and teacher lists have a compact check-in view.
- Nametags use the site's logo.

PRs: `#4673 <https://github.com/learning-unlimited/ESP-Website/pull/4673>`__, `#4612 <https://github.com/learning-unlimited/ESP-Website/pull/4612>`__, `#4663 <https://github.com/learning-unlimited/ESP-Website/pull/4663>`__, `#4357 <https://github.com/learning-unlimited/ESP-Website/pull/4357>`__, `#5101 <https://github.com/learning-unlimited/ESP-Website/pull/5101>`__

Screenshot needed: a finished batch of schedules would show this best.

Also notable
============

Smaller changes that could be grouped into one or two announcements:

- **Password rules:** new passwords need at least 8 characters and can't be common, all numbers, or too similar to the user's details. Account activation links now expire after 3 days. (`#5783 <https://github.com/learning-unlimited/ESP-Website/pull/5783>`__, `#6169 <https://github.com/learning-unlimited/ESP-Website/pull/6169>`__, `#4747 <https://github.com/learning-unlimited/ESP-Website/pull/4747>`__)
- **Student schedules:** students are offered a swap when a class conflicts with one they have, and can drop a whole day at once. (`#4620 <https://github.com/learning-unlimited/ESP-Website/pull/4620>`__, `#4395 <https://github.com/learning-unlimited/ESP-Website/pull/4395>`__)
- **Financial aid:** students can say "I don't need financial aid" to finish that step, and students with approved aid can cancel their registration. (`#6161 <https://github.com/learning-unlimited/ESP-Website/pull/6161>`__, `#4194 <https://github.com/learning-unlimited/ESP-Website/pull/4194>`__)
- **Extra costs:** an item can let students choose more than one option. (`#4797 <https://github.com/learning-unlimited/ESP-Website/pull/4797>`__)
- **Documentation on the site:** admins can read the guides and release notes at ``/manage/docs``. (`#4487 <https://github.com/learning-unlimited/ESP-Website/pull/4487>`__)
- **Statistics:** the statistics page is much faster, and many of its results were corrected. (`#4624 <https://github.com/learning-unlimited/ESP-Website/pull/4624>`__, `#4625 <https://github.com/learning-unlimited/ESP-Website/pull/4625>`__, `#6064 <https://github.com/learning-unlimited/ESP-Website/pull/6064>`__, `#6332 <https://github.com/learning-unlimited/ESP-Website/pull/6332>`__)
- **Class management:** a simple class search form, a filter on the class list, and drag-and-drop catalog order. (`#5262 <https://github.com/learning-unlimited/ESP-Website/pull/5262>`__, `#5984 <https://github.com/learning-unlimited/ESP-Website/pull/5984>`__, `#6120 <https://github.com/learning-unlimited/ESP-Website/pull/6120>`__)
- **Accessibility and phones:** keyboard focus outlines, skip links, better image descriptions, and themes that fit phones. (`#4471 <https://github.com/learning-unlimited/ESP-Website/pull/4471>`__, `#4593 <https://github.com/learning-unlimited/ESP-Website/pull/4593>`__, `#4584 <https://github.com/learning-unlimited/ESP-Website/pull/4584>`__, `#4427 <https://github.com/learning-unlimited/ESP-Website/pull/4427>`__, `#6148 <https://github.com/learning-unlimited/ESP-Website/pull/6148>`__, `#6149 <https://github.com/learning-unlimited/ESP-Website/pull/6149>`__, `#6150 <https://github.com/learning-unlimited/ESP-Website/pull/6150>`__)
- **Link previews:** links shared on Facebook, Slack and similar sites show the site's name and logo. (`#4932 <https://github.com/learning-unlimited/ESP-Website/pull/4932>`__)
- **Hiding form questions:** choose which profile and class questions to hide from a list instead of typing their names. (`#6166 <https://github.com/learning-unlimited/ESP-Website/pull/6166>`__)
