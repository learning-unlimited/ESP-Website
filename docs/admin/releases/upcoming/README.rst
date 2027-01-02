============================================
 ESP Website Stable Release 17 release notes
============================================

.. contents:: :local:

Refund Feature
==============

A new student refund feature provides administrators with the ability to instantly issue partial or full refunds directly through the website using the Stripe API. 

Administrators can navigate to the refunds page (linked under "Quick Links" in the management dashboard) and search for a student to view their transactions. The interface clearly displays the original transaction amount, how much has already been refunded, and the remaining amount available to refund. 

When a refund is submitted, it is processed synchronously via Stripe, and the results (success or failure) are shown on a confirmation screen. In either case, the CFO is sent an email indicating the status of the refund.

Refunds issued through the refund page are recorded in the program's accounting and count toward the student's balance. They are listed with a student's other transactions on the accounting page (along with a "Total Refunded" line in the summary), and the amount refunded is shown in the cost breakdown on the credit card payment page.

Class Registration Drafts
=========================

Teachers can now save an incomplete class registration form as a draft and come back to it later. The class registration form gains a "Save as a Draft" button, which stores whatever has been filled in so far without running any of the usual validation, and a "Discard Draft" button for throwing that work away.

A draft is held as a class with the new "draft" status. Drafts are invisible to students, are not counted as submitted classes for admin teacher lists or teacher registration progress, and do not take part in teacher conflict or time-commitment calculations. Each teacher gets one draft per registration flow (regular classes and open classes are tracked separately); submitting the form promotes that draft into a normal unreviewed class.

New Customization Tags
======================

Several previously hard-coded behaviors are now configurable by tag. Each tag
defaults to the existing behavior.

- ``student_profile_show_guardian_info`` (global, student registration): set to ``False`` to drop the parent/guardian contact section from the student profile form.
- ``onsite_show_paid_field`` (global, onsite): set to ``False`` to hide the "Paid" checkbox on the onsite registration form.
- ``volunteer_label_comments`` (per-program, volunteer): overrides the label of the volunteer form's comments field (the ``volunteer_help_text_comments`` tag already exists).
- ``volunteer_help_text_requests`` (per-program, volunteer): overrides the help text of the volunteer form's timeslots field.
- ``volunteer_help_text_confirm`` (per-program, volunteer): overrides the help text of the volunteer form's confirmation checkbox.
- ``bigboard_graph_drop_beg``, ``bigboard_graph_drop_end``, and ``bigboard_graph_min_points`` (per-program, general management): control where the big board's registration graph starts, where it stops, and how many data points a series needs before it is plotted at all.

- ``creditcard_required_for_extracosts`` (per-program, student registration): makes the credit card module a required step for students who select extra cost items (``*`` for any item, or a comma-separated list of item names) and still owe at least $0.50.
- ``onsite_classchange_grid_refresh`` (global, onsite): how often, in seconds, the onsite class changes grid refreshes (now every 30 seconds by default, instead of every 5 minutes).
- ``separate_catalog_pages`` (per-program, student registration): splits the course catalog into one page per class category; the main catalog page then lists the categories.
- ``twophase_min_classes`` (per-program, student registration): the minimum number of classes students must star before they can submit their two-phase registration preferences.
- ``multiweek_schedule`` (per-program, general management): see Recurring Class Scheduling below.

Teacher Schedule Deadline
=========================

A new ``Teacher/Classes/Schedule`` deadline controls whether teachers and moderators can see the room and time assigned to their sections on the teacher class registration page. While the deadline is closed, those assignments (along with the "Detailed Status" time blocks and the attendance links that go with them) are replaced with a note that the schedule is not yet available; everything else on the page is unchanged.

The deadline is created default-open for new programs, and is backfilled default-open for existing programs, so nothing changes until an administrator closes it. Close it while scheduling is in progress to keep teachers from seeing assignments that may still change, and re-open it when the schedule is final. Note that ``Teacher/All`` and ``Teacher/Classes/All`` imply this permission, so they must not be open at the same time for it to have any effect.

Declining Financial Aid
=======================

The financial aid application now has an "I don't need financial aid" button at the top. Students who click it complete the financial aid step without submitting an application, and no financial aid email is sent for them. This means the Financial Aid Application module can now be made a required step without every student having to apply. Students who change their mind can still apply later.

Registration Layout
===================

The student and teacher registration main pages and the pages of their registration steps (for students: profile, custom form, acknowledgement, extra costs, lunch selection, applications, medical forms, donations, payment, surveys and the two-phase lottery page; for teachers: profile, biography, availability, acknowledgement, moderator signup, teacher events, custom forms and quizzes, and surveys) have a new layout. When the checklist is enabled, it (along with any other registration requirements) is shown in a column beside the page content when the theme's content area is wide enough, or above the content otherwise (for example on phones and in the fruitsalad theme), so students and teachers can see their progress from any step. In the bigpicture theme, the list is instead shown in the theme's left sidebar, below the navigation links; this can be turned off with the new "Registration checklist in sidebar" theme setting, in which case the list is shown above the page content. The checklist starts with a progress bar counting the required steps and other registration requirements that are done, and a link to the next one. While "Force show required modules" is on and a student or teacher still has required modules to finish, the steps in the checklist are not links, so the required modules are completed in order rather than skipped. Wherever the checklist is shown above the page content, the list of steps starts collapsed behind a "Show all steps" button, so the page content stays near the top. The steps are listed in the order students and teachers go through them: while "Force show required modules" is on, the required steps come first, then the optional ones; otherwise all steps are listed in their module order. Finished steps are no longer moved to the top. Registration no longer has the old image-based progress bar. The student and teacher "Progress mode" settings are replaced by a "Show checklist" checkbox in the student and teacher registration settings; programs that had progress mode 1 (checkboxes) or 2 (progress bar) have it checked, and programs that had 0 have it unchecked.

Apart from the changes under Lotteries and Module Schedules below, nothing about how the modules work has changed.

.. figure:: ../../images/teacherreg/checklist_beside_content.png

   Figure 1: Checklist beside the page content (droplets theme)

.. figure:: ../../images/teacherreg/checklist_bigpicture_sidebar.png

   Figure 2: Checklist in the bigpicture theme's sidebar

.. figure:: ../../images/teacherreg/checklist_collapsed_phone.png

   Figure 3: Checklist collapsed above the page content on a phone

.. figure:: ../../images/studentreg/checklist_student_mainpage.png

   Figure 4: Checklist on the student registration main page (droplets theme)

Lotteries and Module Schedules
==============================

While "Force show required modules" is on:

- **Class lottery (two-phase registration):** students are held at the class lottery from before the module opens (seeing when it opens) until it closes on the module schedule, including after they submit their preferences, so the module no longer needs to be disabled once the class lottery is over. Its open and close times also set the ``Student/Classes/Lottery`` deadline, and closing that deadline on the deadlines page also ends the class lottery. The "Send Me a Confirmation Email" button is now "Submit my preferences".
- **Student lottery (phase zero):** students stay on the lottery page until they are selected, even after the module closes. Students who weren't selected, or didn't enter, can no longer get around this by going straight to the address of a later step (such as the class lottery or class registration). The lottery is now listed in the registration checklist.
- **Registration checklist:** it tells students when they are waiting on a lottery, lists the steps that open after each lottery (without showing them as done while a student is still held at the class lottery), and hides the later steps (and the other registration requirements) from students who weren't selected in the student lottery.
- **Closed modules:** required modules outside their time window on the module schedule are no longer forced on students.

.. figure:: ../../images/studentreg/lottery_steps_after_lotteries.png

   Figure 5: The student lottery page, with the steps that open after each lottery

.. figure:: ../../images/studentreg/lottery_all_set.png

   Figure 6: After submitting class preferences, while the class lottery is open

.. figure:: ../../images/studentreg/lottery_not_selected.png

   Figure 7: A student who wasn't selected in the student lottery

Whether or not that setting is on:

- **Student lottery winners:** running the student lottery now opens the registration main page to the winners, and each later step opens to them on its own deadline. The option to open every step to the winners at once (the ``Student/All`` deadline) is no longer checked by default, because it let them sign up for classes while the class lottery was still open. If your program relied on it, check the option, or open the deadlines of the later steps for students (such as ``Student/Classes/Lottery`` for the class lottery).
- **Class lottery after a student lottery:** the class lottery now leaves out students who weren't selected in the student lottery or didn't enter it. Previously it gave classes to anyone who had starred or ranked classes.
- **Closed steps:** in the student registration checklist, a step that isn't open, because of either the module schedule or its deadline, is now shown as "(closed)" or with the date it opens. It used to be a link to a page saying that registration was closed.
- **Confirming registration:** students can now confirm only once every required step has opened and they have done it. The registration main page lists the steps that are still to open. For example, if Student Class Registration is required, students can't confirm before class registration opens, even if the class lottery has already given them classes. A required step that has closed on the module schedule no longer stops students from confirming.
- **New programs with a lottery:** the new program form now asks for the dates of each lottery you select and when class registration opens, and sets a separate deadline for each step. Previously all of the steps opened at once. The student webapp and removing classes after registration closes aren't opened for these programs, so open ``Student/Webapp`` and ``Student/Removal`` on the deadlines page if you need them.
- **After registration closes:** in new programs, students can still open the registration main page to see their schedule. To allow this in an existing program, open ``Student/MainPage`` for students on the deadlines page.

The documentation now has step-by-step instructions for `setting up student registration <../../program_modules.rst#setting-up-student-registration>`_, with or without lotteries.

The student lottery (phase zero) modules have been renamed to "Program Lottery Registration" and "Manage Program Lottery", and the headings of the student lottery pages (including the page shown when the lottery has closed) now say "Program Lottery". Other text on those pages, the confirmation email and the registration checklist still call it the student lottery.

Scheduling Check Legends
========================

The "Checks" tab of the AJAX scheduler now shows a legend below the list of scheduling checks that describes the selected check and explains what each cell color means (including the category colors for "Color by Class Category" and the orange corners on classes flagged as having special scheduling needs). Hovering over a check's name also shows its description.

Lunch Constraints: Warn or Enforce
==================================

Schedule constraints (e.g., lunch constraints generated from the "Lunch Constraints" management page) can now either warn students or block them when they try to add a class that **newly** violates a constraint. Previously existing overrides (e.g., an enrollment by an admin) no longer block a student from making new changes.

The "Lunch Constraints" page has a new "enforce" checkbox:

- **Unchecked (warn).** Students see a note at the top of their schedule listing what it is missing (e.g., "You need to choose a lunch period on Saturday"), on the main student registration page and in the onsite webapp. The note updates as soon as they add or remove a class. Nothing is ever blocked.
- **Checked (enforce).** The same note appears, and in addition a student is refused any schedule change that would *newly* break a constraint (e.g., dropping their only lunch period while they still have classes before and after it). A student whose schedule already violates a constraint is never blocked, so they can always work their way back to a valid schedule instead of being stuck.

Old programs will continue to enforce existing constraints. New programs will default to warnings unless configured otherwise.

The onsite class changes grid now reports the same notifications but can be overridden using the "Override size limits and schedule constraints" checkbox.

The "autocorrect" checkbox on that page works again, and can now only be used together with "enforce". When adding a class would otherwise break a lunch constraint, the student is enrolled in a lunch period in a block they still have free, and a message tells them which one was added. If they have no free lunch block, they are blocked as usual. Programs that already had "autocorrect" checked will keep it on, so their students may start being given lunch periods again.

In terms of blocking, adding a class is refused only when it would use up their last opportunity to comply (e.g., filling their final free lunch block) and giving up a class is refused only when it breaks a requirement they were already meeting.

Form Field Selectors
====================

The tag settings that choose which questions to drop from the profile forms and
the teacher class registration form (``teacher_profile_hide_fields``,
``student_profile_hide_fields``, ``volunteer_profile_hide_fields``,
``educator_profile_hide_fields``, ``guardian_profile_hide_fields`` and
``teacherreg_hide_fields``) are now two-column selectors: fields start in an
"Available" column and the ones you move into the "Chosen" column are the ones
hidden from the form. The settings themselves are unchanged, so any values you
have set already carry over and keep working.

Profile Page Sections
=====================

Each section of the profile editor (contact information, role-specific
information, parent/guardian contact and emergency contact) is now shown in its
own card, so the parts of the form are easier to tell apart. The cards use the
site theme's colors.

For student and teacher profiles, the fields now use the site theme's input
styling, related fields (first and last name, city/state/ZIP, home and cell
phone) sit side by side on wider screens and stack on phones, every address
field has its own label, and fields with errors are highlighted.

Navigation Icons
================

The "bigpicture" and "droplets" themes now show navigation link icons from
Bootstrap Icons instead of Glyphicons. When you upgrade, ``manage.py update``
converts each saved icon to its closest Bootstrap Icon (for example "home"
becomes "house" and "cog" becomes "gear"). A few Glyphicons have no close match
(such as the chess pieces); those links show no icon until you choose a new one.
On the theme setup page, the icon picker now lists Bootstrap Icons with a
preview, and labels any unmatched icon "(not a Bootstrap Icons name)" so it is
easy to find and replace.

Collapsible Management Sections
===============================

The collapsible sections on the program settings, tag settings, deadlines,
module management, resources, survey management, onsite attendance, lottery
management, class categories and flags, and redirects pages now use the site's
theme's accordion styling.

Site Media Manager
==================

A new Site Media Manager page (``/manage/site_media/``) lets admins upload,
rename and delete site-wide files that aren't tied to a program, such as team
photos, campus maps and policy documents. Each file is listed by a title you
choose.

The admin toolbar's "Manage media files" link now opens this page instead of the
file browser. The file browser (``/admin/filebrowser/browse/``) still manages all
of the site's media files, including folders such as ``images``, and is linked
from the Site Media Manager page.

Bootstrap 5 and Bootswatch Themes
=================================

The site's styling has been upgraded from Bootstrap 2 to Bootstrap 5, in all of the bundled themes and across the site's pages, and icons now use Bootstrap Icons. Some pages may look slightly different after the upgrade; please let us know if anything looks broken.

The theme editor (``/themes/customize``) has a new "Bootswatch Theme" section where you can pick a `Bootswatch <https://bootswatch.com/>`_ theme as the base look for your site. When a Bootswatch theme is selected, the colour and font fields show that theme's defaults, and you can still change any of them to customize it further.

Themes on Phones and Tablets
============================

Most of the themes now fit properly on phones and tablets:

- **Circles and floaty:** every page now fits the screen. These themes used to have a fixed width, so you had to scroll sideways to see the whole page. On phones, the sidebar of the circles theme is tucked under a bar that opens when you tap it. In the floaty theme, tapping a tab now shows its links, which used to need a mouse.
- **Bigpicture:** on phones, the login bar is now above the header instead of floating over the logo, and the header takes up less space.
- **Barebones:** on phones, the page's content now comes before the sidebar.
- **Droplets:** text boxes, menus and buttons now fit the screen, and buttons are wider on phones so that they are easier to tap.

Many pages also fit on phones better in every theme, including the class registration form, teacher biography, profile, catalog, class documents, section attendance, custom forms, volunteer sign-up and class archives. The fruitsalad theme still has a fixed width.

Droplets Content Background
===========================

The "Scaffolding" section of the theme editor (``/themes/customize``) now has a "Content Background (main content)" colour for the droplets theme, separate from its page "Background". When the two colours differ, the main content area is drawn as a panel in the content colour. With a Bootswatch theme, the content background stays the Bootswatch theme's background until it is changed.

Droplets sites that had already changed the page Background will show their main content on a white panel the next time the theme is compiled. To keep the old look, set Content Background to the same colour as Background.

Program Management Page
=======================

The program management page has been redesigned:

- The program setup steps are shown as a timeline (or, with a toggle, as a checklist), with a banner at the top summarizing how many setup tasks are still pending.
- The management tools are grouped into collapsible sections (Program Management and Settings, Class Management and Scheduling, Registration, Participants and Communication, Financial and Accounting, Printables, and Additional Modules). Many tools that used to be under "Additional Modules" (such as the big board, class search, group texts and financial aid approval) are now in the main sections. Hovering over most tools' buttons shows a description.
- A new search box ("Search modules, pages...") finds the program's main admin pages and tools by name or keyword and links straight to them. Tools it doesn't find can still be found under "Additional Modules".
- On program pages, admins now see dismissible banners listing the program and global tag settings that affect the current page and have been changed from their defaults, with a link to the tag settings.

Module Management Timeline
==========================

The module management page has been redesigned as a timeline. Student and teacher modules are shown as rows on a timeline, and clicking a module lets you set its title (the text shown in the registration checklist), its "active window" (when it opens and closes), whether it is required, and a requirement label. Modules with no dates are "Always On".

- Outside its active window, a module is still listed in the registration checklist, marked as closed or with the date it opens.
- Setting or changing a module's dates automatically opens the module's matching deadline, if it has one, and sets it to the same dates, so students and teachers can't open the module outside its scheduled window (administrators always can). Modules without a deadline, such as the teacher biography and the student and teacher custom form modules, can still be opened from a direct link outside their window. When a new program is created, these deadlines and module schedules start from the dates entered on the new program form.
- Modules can be reordered by dragging them. Modules that must stay in a particular place, such as the profile, are locked in place with a lock icon.
- The "+ Add Module" button turns on the features your program needs; newly enabled modules appear without reloading the page, and removing a module asks for confirmation first.

Class Flags
===========

Class flags have several new options:

- **Teacher-visible flags.** On the class categories and flags page, each flag type has new "show to teacher" and "notify teacher by email" options. Flags of a visible type appear on the teacher's class status page and in the class's details in their class list, and if email notification is on, the class's teachers are emailed when such a flag is added.
- **Resolving flags.** Flags can now be marked as resolved instead of being deleted. Resolved flags stay on the class (with who resolved them and when) but are shown dimmed to admins, are left out of flag counts and the AJAX scheduler, and can be included or excluded in class searches. Resolved flags can be unresolved later. (Teachers still see resolved flags of a visible type.)
- **Adding flags in bulk.** After running a class search, the new "Add Flag to All" button opens a popup. It lets you add a flag to all of the classes currently matching your search, create an auto-flag rule that adds the flag to any class matching your search whenever it is saved in the future, or both. Classes that already have the flag are skipped, and a message after saving reports how many classes were flagged. If the flag type is set to email teachers and an email can't be sent while adding the flag to the classes currently matching your search, a warning lists those classes so you can let their teachers know yourself. When an auto-flag rule flags a class on a later save, a failed email is only recorded in the server log. Existing auto-flag rules can be viewed or deleted in the Django admin.

Batch Class Registration
========================

A new "Batch Class Registration" management module lets admins enroll a group of students in a class section at once. Admins choose students with the same search tool used by the communications panel, pick a section of an approved class from a searchable table showing times, rooms and enrollment, and register them. Students who are already in that section are skipped, schedule conflicts and full sections are reported (capacity can be overridden), and a results page shows the outcome for each student.

Filter Permissions
==================

Deadlines and permissions can now be granted to a group of users defined by a user filter (for example, all 7th graders, or students from a particular school) instead of one user at a time. Use the new "Create Filter Permission" button on the deadlines page to choose the users with the usual user search, then pick the permission to give them and, optionally, when it opens and closes (repeat for each permission you want to grant). Because the group is a filter, the permission automatically applies to users who match it later. Filter permissions are listed with the program's other permissions on the deadlines page.

Admin Testing Mode
==================

A new Admin Testing Mode module gives each program a test student account and a test teacher account, so admins can try out student and teacher registration with exactly the permissions a real student or teacher has (which morphing doesn't guarantee). From the module's page, admins can start testing as either account (a banner shows that you are in testing mode, with a link back to your own account) and reset the accounts to wipe everything they registered. The test accounts have no email address, but they are still included in communications panel lists and most printables, so reset them when you are done testing.

A related page (``/manage/<program>/wipe_test_data/``, linked from the Testing Mode page as "Wipe User Data") lets admins preview and then delete all of one user's registration data for a program.

Recurring Class Scheduling
==========================

The AJAX scheduler has a new "Recurring scheduling mode" (in a section's info panel) for scheduling one section at several separate times, such as a class that meets on Monday and Wednesday or every week of a multi-week program. Turn on the mode, click each time the section should meet (all meetings must be in the same room), and then click "Save recurring timeslots". Student schedules and teacher class lists show each meeting separately, and the new ``multiweek_schedule`` tag lists each meeting date on its own row on printable student and teacher schedules.

Teacher Events
==============

Teachers now sign up for teacher training, interviews and other teacher events on a weekly calendar, instead of with dropdown menus. Clicking an event opens a pop-up with its details and a button to sign up or cancel, which saves right away. A "Your sign-ups" list above the calendar shows what the teacher is signed up for.

- Teachers now get a confirmation email whenever they sign up for or cancel an event.
- Teachers can have one upcoming sign-up of each type, so signing up for another event of the same type replaces the earlier one.
- Sign-ups for events that have already started can't be changed. Previously, changing an interview could remove a teacher's sign-up for a training they had already attended, which made the step incomplete again.
- Directors are now emailed about an interview only when a teacher signs up for it, instead of every time the teacher saves the page.

.. figure:: ../../images/teacherreg/teacher_events_signup.png
   :width: 60 %

   Figure 8: The teacher event sign-up page

.. figure:: ../../images/teacherreg/teacher_events_popup.png
   :width: 40 %

   Figure 9: The pop-up for an interview slot

Admins can also create other types of teacher events, in addition to interviews and trainings. Any event type marked as a teacher event type in the admin panel (``/admin/cal/eventtype/``) can be added on the teacher events management page, and appears on the sign-up calendar. If the type's name includes "interview", only one teacher can sign up for each time slot.

Teacher Registration Main Page
==============================

The teacher registration main page has a new look. The links to add or import a class are now large buttons, each registered class can be expanded for details and shows a color-coded status label, and the Handouts box is now shown above the "Classes Already Registered" list. The class import page (``/copyclasses``) has a matching look.

Survey Feedback for Teachers
============================

Teachers can now see the student survey feedback for every class they have taught, across all programs, on a single page (``/myesp/survey_responses``), linked from their account page. The page starts with a summary table of each class with the average score on the survey's first per-class rating question, followed by each class's full responses. Admins can use the same page to look up any teacher's feedback.

Admin Toolbar
=============

The Admin Toolbar no longer covers part of the page. In every theme except droplets (where it is still a menu in the navigation bar), it now stays closed until you need it:

- On computers and tablets, it is a tab on the left edge of the window. Click the tab to slide the toolbar open, and click it again (or press Esc) to close it. If you leave it open, it stays open on the next page.
- On phones, it is a bar at the top of the page.

Sites with no theme selected now have the toolbar too.

Email to Site Addresses
=======================

Forwarding of email sent to addresses at your site (such as class lists, email redirects and users' ``username@`` addresses) works again, and has been improved:

- Only email from someone with an account on the site is forwarded. If your chapter sends email from a shared mailbox (such as a chapter Gmail account), that email address needs its own administrator account on the site.
- Anyone with an account can write to a teacher's or administrator's site address. Teachers and administrators can now also write to a student's site address.
- Forwarded email now comes from the sender's site address. This keeps their personal email address private and makes the email less likely to be marked as spam.
- Replies to email sent to a class list or redirect now go to the whole list, instead of only to the sender.
- If an email can't be delivered, such as when the address doesn't exist, the sender gets an "undeliverable" reply (at most one a day).

Website Documentation
=====================

The website's admin documentation and release notes can now be read on the site itself at ``/manage/docs``, without going to GitHub. The documentation is linked from the admin menu, and the program management page's help icon links to the documentation for program modules.

Changelog
=========

Themes
~~~~~~
- Added the ability to add your own links to the admin toolbar from the theme setup page (``/themes/setup``); the default links are always shown
- Links to the site shared on platforms like Facebook, Slack and LinkedIn now show a preview with the site's name and theme logo
- Sites now provide modern favicon sizes for browser tabs and phone home screens, generated automatically when a new favicon is uploaded or selected
- The favicon list on the logo selection page is now sorted with the most recent favicon first
- Buttons on many management pages now use the site theme's button styling
- Theme editor improvements

  - In the bigpicture theme, the heading sizes and the homepage banner's padding and text size can now be changed
  - The droplets theme now has separate footer background, text and link colours
  - Fixed the layout of the theme editor for the circles theme

- Fixed an error when selecting, setting up or updating a theme while the site's theme images folder contains a subfolder
- Fixed the navigation structure and contact links on the theme setup page (``/themes/setup``) not saving when setting up a theme for the first time, and they now keep text with an apostrophe (for example "Parents' night")
- In the droplets theme, the shortcuts box on the missing teachers page is no longer hidden behind the navigation bar
- Fixed text overflowing the "Email Status" button on the "Manage a Program" page (``/manage/programs/``)
- In the fruitsalad theme, navigation tabs now show the right colour for the current page, and the default green has been darkened so white navigation text is easier to read
- Login box fixes

  - The button on the login page now says "Login" instead of "- Login -"
  - The login box no longer briefly flickers between its logged-in and logged-out versions when a page loads
  - The welcome message no longer says "undefined" for users without a first name
  - The login box now asks for a username and password before submitting, instead of submitting an empty form
  - The login and account creation pages no longer show a second login box in the sidebar or navigation bar

- Navigation bar entries with no text no longer show up as empty bullet points

Scheduling
~~~~~~~~~~
- Error and success messages now appear as pop-up notifications instead of in a text log
- Added a "Moderator movement dependency loops" check to the Scheduling Diagnostics page that lists chains of moderators who need to switch rooms between consecutive blocks
- Teacher conflict checks now catch a teacher booked in an open class (walk-in) block that overlaps one of their other classes
- Moved the "Clear Change Log" button into the side panel, and it is also shown on the loading screen if the scheduler gets stuck loading
- Fixed scheduled classes sometimes disappearing from the scheduler even though they were saved
- Fixed hover information getting stuck on the screen
- In the AJAX scheduler, pressing Delete while typing in a text box (such as a class filter) no longer unschedules the selected class, and typing "/" there no longer jumps to the class search box
- The AJAX scheduler stays in sync better, especially when several admins use it at once

  - The class or moderator you have selected stays selected when recent changes are loaded, unless another admin changed it
  - If one of your changes is rejected, the class goes back to where it really is, including any move another admin has just made
  - If another admin schedules a class that was added after you opened the scheduler, you are now asked to reload the page, instead of missing every later change without any warning
  - The scheduler no longer gets stuck loading after a recently scheduled class is deleted

- Fixed the automatic scheduling assistant sometimes failing to save a schedule or swap classes
- Fixed several cases where out-of-date information (such as moderator assignments) was shown until the cache was cleared
- In the AJAX scheduler, scheduling, moderator, comment and swap actions now only affect the current program's sections, and a malformed request is refused with an error message instead of crashing or partly applying a swap. The "Set Comment" dialog now warns when a comment is over its 256-character limit

Program Management
~~~~~~~~~~~~~~~~~~
- Any class category can now be marked as the lunch category with a new "Is lunch" setting, so it no longer has to be named "Lunch" (existing duplicate lunch categories are merged into one)
- Timeslots can now be marked as compulsory on the resources page, instead of only in the admin panel
- The manage class page now lists the status of each section and, for cancelled sections, the reason given
- The class search page now has a simple search form (title, teacher username, category, status and grade range) above the existing advanced search
- Added a search box to the "Manage Classes" list that filters classes as you type
- Classes can now be dragged into order on the catalog order page
- Added help text to the program module settings in the admin panel (such as the module's titles, order and whether it is required)
- The new program and program settings forms now reject invalid values

  - Negative grades, program sizes and other numeric settings, and a minimum grade above the maximum grade
  - Program names containing ``<`` or ``>``, and program types or terms that would make the program's name or URL too long
  - End dates on or before the start date (also for deadlines and user permissions on the deadlines page)

- Creating a program from a template program (``/manage/newprogram``) now copies the template's module order and required settings, class registration settings, student class registration settings and program tags
- The new program form no longer asks about the program lottery module twice
- Fixed cancelling a single section of a class sometimes cancelling other sections that weren't selected
- Removing a lunch block on the Lunch Constraints page, or reducing a class's number of sections, now warns when a section can't be removed because students are enrolled in it
- Resource fixes

  - Floating resources (such as projectors) that are still checked out to an earlier class are no longer listed as available, and they no longer drop out of the list after being edited
  - Adding a timeslot with the same type, start and end time as an existing one now shows an error instead of creating a duplicate
  - Importing classrooms or equipment from a previous program no longer creates furnishing and equipment types for items that weren't selected

- Fixed the "Open" button on the deadlines page for expired deadlines that have no start date
- Opening a deadline for a particular group of users on the deadlines page no longer opens that step to everyone who is logged in
- On the deadlines page, an administrator of one program can no longer open, close, change or delete another program's deadlines and permissions, or ones that apply to the whole site
- On the Teacher Training and Interviews page, an administrator of one program can no longer view, edit, move or delete another program's events
- Fixed an error when deleting a class, and the "Cancel" button on the delete section page now returns to the class management page
- On the new class flag form, pressing Tab from the comment box now moves to the Save button

Admin Tools
~~~~~~~~~~~
- Editable pages and text blocks now have a "History" button ("Version History" on the full edit page) that lists earlier versions and lets you view and restore them
- The rich-text editor now lets admins upload images (by dragging them in, choosing a file, or pasting them), instead of storing pasted images inside the text, and these images now show up in recipients' email clients
- Editing a page that still shows its built-in default text (such as the contact or FAQ page) now starts from that default text
- Teachers can now edit their class website pages inline (inline editing controls were previously only shown to administrators)
- Opening the edit page of a website page you don't have permission to edit now takes you back to the page with a message, instead of an "Access Denied" error
- User view page improvements

  - Admins can edit a user's name and email address in place
  - Classes from programs other than the selected one are hidden behind a toggle, and classes a student has starred in two-phase registration are listed
  - Volunteers' program information is based on the programs they volunteered for

- Added a search box to the tag settings pages; more settings with a fixed set of options are now chosen from a list, long text and JSON settings use larger text boxes, more settings are checked when saved, and the fruitsalad sounds setting is hidden unless the fruitsalad theme is in use
- Template override improvements: a new "Load default template" button, and the comparison with the original template now highlights only the lines that changed
- After granting administrator privileges (``/myesp/makeadmin``), admins now stay on the same page with a confirmation message
- Reordered the "Manage a Program" page (``/manage/programs``) so the list of programs is at the top
- Clicking a column heading of a sortable table now re-sorts the table if its data has changed
- Removed the redundant "Morph into User" program module (admins can still morph from a user's page) and the mailing labels module, which had reappeared
- After morphing into a user, the welcome box on the page you land on names the user you morphed into
- The merge accounts page now refuses to merge an account into itself
- Admin panel fixes

  - Fields that break the site when changed on an existing record (such as a program's URL or a class category's symbol) can now only be set when the record is created
  - Programs can be deleted without first deleting their resources by hand
  - Message requests can be edited without errors about required fields
  - An editable page's author is now set automatically to the person saving it, and the "default" navigation bar category can no longer be deleted
  - Creating a survey question type now fails with a validation error if there is no matching question template
  - Very long tag values no longer break the layout of the tag pages
  - The admin panel no longer offers an "add student application" page, which always failed (applications are created during student registration)

- Deleting a program, user or other record that custom form responses link to no longer fails after a custom form has been changed
- The inline page editor no longer breaks on pages containing certain HTML comments, and the alignment buttons in rich-text editors now align only the selected paragraph

Statistics and Big Board
~~~~~~~~~~~~~~~~~~~~~~~~
- The statistics page (``/manage/statistics/``) is much faster, and many of its queries were fixed

  - "Search All Programs" no longer matches zero users, program type filters no longer match similarly named programs, and the registration type filters work
  - The school filter has a search box for adding schools from the school database
  - The multi-program charts show a point for each program, and the "Enrollment and Attendance by # of Timeblocks" chart is drawn again
  - "How Students Heard About You" answers that differ only in punctuation are grouped together, and zip code statistics no longer include teachers, volunteers or invalid zip codes
  - Fixed crashes on invalid queries, on school list filters, for students with no grade or zip code, and on sites with no programs yet

- Fixed charts across the site (big board, statistics, onsite attendance, map and lottery pages), which stopped loading when Highcharts stopped allowing sites to load it directly; charts also now load Highcharts' accessibility module
- The big board fits on tablets and phones, its server load gauges are shown again, and Shift-dragging a "popular classes" chart pans it again
- The big board (now "priority selections entered") and the class list on the program's main management page now count all of students' priority choices, not just first choices
- The "class-hours approved" and "class-student-hours approved" totals on the teacher big board no longer count sections that aren't approved
- The program dashboard no longer shows "Students who are accepted to at least one class" when the program isn't using student applications

Student Registration
~~~~~~~~~~~~~~~~~~~~
- Students can now drop all of their classes on a given day at once with a "Cancel all for this day" button
- When a student adds a class that conflicts with one already on their schedule, they are now asked whether to replace the conflicting class
- When adding a class from the catalog fails (for example, because the class is full), students now see a message explaining why
- Students can now check "I do not need a paper schedule printed for me"; they are left out of batch-printed schedules and shown their check-in barcode instead
- The error page students see when they aren't in a program's grade range now names the program session and its allowed grades and points them to current programs
- Changing a student's grade now takes effect immediately for grade checks in registration
- A lunch period no longer counts as signing up for a class. Students with only a lunch period saw "Sign up for Classes" as done, and could confirm their registration without any classes
- Students who have confirmed their registration can still view their receipt if they later have a required step left to do, such as after dropping all of their classes
- Before class registration opens, the schedule on the registration main page now says when it opens, instead of saying that registration is no longer open and telling students to click "Confirm"
- Submitting the student application page no longer erases the answer to a question that was added after the page was opened
- The lunch period page now shows each day's saved lunch choice correctly, and a choice that can't be saved shows its reason with that day's choices
- Extra costs and payment fixes

  - Extra cost items with options can now let students choose more than one option
  - Custom amounts are now checked, so negative, non-numeric and other invalid amounts are rejected
  - Clearing a quantity no longer shows the total as "$NaN"

- Students approved for financial aid can now cancel their registration, and cancelling registration (with ``cancel_button_dereg``) now only removes students from classes in that program
- The Formstack medical form step now tells students when they have already completed the form
- Fixed rare cases where several students registering at the same moment could overfill a class
- Fixed an error when students subscribe to the waitlist for a program, and users without a recorded grade no longer see an empty class list
- On the student profile, the "Use my parents as my emergency contact" button no longer clears emergency contact fields when the matching parent fields are hidden (``student_profile_hide_fields``)

Lotteries and Two-Phase Registration
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
- In two-phase registration, students now submit their preferences with a button that shows a confirmation page and emails them a summary of their starred and ranked classes
- The class lottery now enrolls students in a lunch period after assigning their classes, so a separate script no longer needs to be run afterward
- Running the class lottery now also shows class enrollment statistics, and its "overall utility" statistic now takes class length into account
- Fixed crashes in the class lottery when no students had made priority choices or too few students had a nonzero weight for a section, and in the class change lottery when a section was over capacity
- Two-phase registration fixes

  - Ranking a class that has more than one section starting in the same timeblock now saves the choice
  - Rankings for classes or sections that haven't been approved are no longer saved
  - The save button on the starring and ranking pages no longer covers the heading
  - If the JSON Data module is disabled, the lottery pages explain how to fix it instead of loading forever

- Program lottery fixes: the "% Accepted" statistics no longer show 0, moving a student to a different lottery group now says "moved", saving a lottery record without a program shows an error, and students who entered alone are no longer told that "your group was not selected"
- Class lottery saving fixes

  - Saving new class lottery results now also updates the schedules of students who lost a class
  - Schedules that include another program's classes, or students who aren't in the lottery, are refused, and the page now says why when schedules can't be saved
  - On sites that use Mailman, a class's mailing list now includes the students from all of its sections, instead of only the last one

Teacher Registration
~~~~~~~~~~~~~~~~~~~~
- Teachers now review student applications separately for each of their classes
- Added a default "Teach" page (``/teach/index.html``) with editable text and a "Register to Teach!" button
- Teachers can remove their photo from the biography page, and teachers who leave the optional short biography blank are no longer stuck on that step
- The teacher document upload page now lists documents the teacher uploaded for their other classes, with a "Copy to this class" button
- Class registration form improvements

  - The number of sections a teacher can choose is limited to how many fit in the program's time blocks
  - The form explains why the duration field is missing when the program has no class timeslots
  - A class size not in the usual list now shows correctly in the dropdown

- When a coteacher can't be added because of their availability, the error message now explains why
- Signing up for teacher events in one program no longer clears the teacher's sign-ups in other programs
- Fixed errors on the teacher registration main page for moderators and on the class copy page
- Fixed teacher availability sometimes being out of date after a teacher was added to or removed from a class
- On the teacher application questions page, submitting questions for only some classes no longer creates blank questions for the others
- Uploaded files now get lowercase file extensions (such as ``.jpg`` instead of ``.JPG``), fixing errors in the admin file browser; existing files are renamed during the upgrade
- The "Classes Already Registered" section of teacher registration now says "No classes have been registered yet." when there are none
- Fixed the application review pages for teachers and admins, which crashed in some cases, and students with more than one registration for a class (such as applied and enrolled) are no longer listed twice
- The "Not a Teacher!" page now puts a space between the organization name and "teacher"
- Fixed the missing bottom border on the application question creation page
- On the admissions dashboard, teachers can now only see and update approved applications for their own classes, and program administrators can no longer open or update another program's applications there. Saving also now finishes properly, and shows an error if some changes weren't saved. The dashboard also loads faster
- On the application review page for a class, an administrator of one program can no longer accept or reject students for another program's classes

Volunteers
~~~~~~~~~~
- The volunteer sign-up page now looks clearly different from teacher registration
- Signing up for, changing or cancelling volunteer shifts in one program no longer deletes the volunteer's shifts in other programs
- On the Manage Volunteers page, an administrator of one program can no longer view or change another program's volunteer shifts
- Deleting a volunteer shift now asks for confirmation first
- Signing up to volunteer without an account no longer creates an invalid username when the name contains special characters
- The ``/volunteer/`` link now goes to the volunteer page
- On the volunteer sign-up page, two shifts that start at the same time now each sign volunteers up for their own shift. Previously both grid cells pointed at the same shift, so picking either one signed the volunteer up for only one of them. When timeslots are grouped (``availability_group_timeslots``), a volunteer shift whose request was deleted no longer appears on the grid or breaks the page

Catalog
~~~~~~~
- Closing the ``Student/Catalog`` deadline now hides the course catalog (including the PDF catalog) from students and visitors, and the PDF course catalog now works for students and logged-out visitors while the catalog is open
- Catalog sorting fixes

  - The ``catalog_sort_fields`` tag no longer breaks the catalog when it names a field that doesn't exist; ``timeblock`` now means ``earliest_start`` everywhere
  - Classes are now reliably ordered by the start time of their earliest section, including in the PDF catalog
  - Category headings now follow a first field of ``category`` or a descending category field

- Difficulty ratings fixes

  - The difficulty filter now lists the difficulty ratings when ``teacherreg_difficulty_choices`` isn't set, and the tag now has a default (``*`` to ``****``) with descriptions
  - The ``teacherreg_difficulty_choices`` tag now only accepts a list of [rating, description] pairs

- The PDF course catalog no longer fails when a class description puts a LaTeX logo command such as ``\LaTeX`` inside ``$$...$$``, and keeps accented letters and other non-English characters
- Fixed an error when a class has no maximum class size or its room has no capacity

Custom Forms
~~~~~~~~~~~~
- Custom form validation fixes

  - The teacher custom form, teacher quiz and student custom form module pages now check required fields and formats in the browser before submitting, as standalone custom forms do; phone numbers are no longer checked in the browser
  - The "First Step" and "Prev Step" buttons no longer require the current page to be filled in correctly
  - Pressing Enter on a later page now goes to the next page instead of back a page
  - Error messages on custom forms filled in during registration are now readable
  - Custom forms can no longer be saved without a title

- Questions linked to contact information now show and save the user's own contact information instead of a parent's or emergency contact's, and linked questions can be added to an existing form without breaking its saved responses
- Custom form access fixes

  - Teachers can no longer load, modify, or view the responses of custom forms they did not create
  - Logged-in users who can't use the custom form builder now see an "Access Denied" page instead of an endless redirect loop

- Custom form builder fixes

  - "Create from previous form" keeps the form being built if the copy fails
  - Saving no longer hangs when the database is busy or leaves a partly created form behind
  - The permissions "Filter" dropdown is hidden again when the program is set back to None
  - Fixed the alignment of the minimum and maximum fields

- The custom forms page no longer crashes when a form is linked to a deleted program, and responses to anonymous forms can now be viewed and exported
- Spreadsheet exports of custom form responses and survey results are now .xlsx files instead of .xls files

Surveys
~~~~~~~
- Survey questions can now be imported in bulk from a CSV file on the survey management page
- Redesigned the "Top-Rated Classes" results page and the survey response pages; surveys without an "overall rating" question can now use a "Favorite Class" question instead, which gives a "Most Common Favorite Classes" list
- Survey results now show correct averages (previously rounded down) and a true standard deviation, and histograms are sharper and sort numeric answers in order
- Survey results charts now show answer labels that contain parentheses, backslashes, apostrophes, quotation marks, "&" or "+" correctly
- Survey questions are now checked more carefully when building a survey
- On the survey management page, buttons that need surveys are greyed out when the program has none
- On the "Top-Rated Classes" page, the "Filter" button now stays on the survey you chose, and a minimum of 0 ratings no longer crashes the page
- Survey answers saved before the switch to Python 3 now show correctly: text answers no longer start with a stray ":", and answers to checkbox questions where more than one box was checked now show the boxes that were checked, instead of unreadable text
- The survey results pages (review, PDF and spreadsheet dump) now ignore a malformed teacher, class or section ID in the URL instead of crashing
- Teachers reviewing survey results can no longer view the results for another teacher's classes by changing the teacher, class or section ID in the URL
- On the survey management pages, program administrators can no longer view, edit, move or delete another program's surveys and questions, add questions to another program's survey, or view its individual survey responses. Importing a survey from another program still works. Saving a survey or question that no longer exists now shows an error instead of creating a new one

Accounting and Payments
~~~~~~~~~~~~~~~~~~~~~~~
- The accounting pages now show totals and charts of donations and program admission payments, and, for programs that take Stripe payments, a revenue summary with payment totals, refunds and fees
- Added a "Hide incomplete requests" checkbox to the financial aid approval page, which now also checks the amount and discount before approving anyone
- The Stripe credit card payment and confirmation pages now tell students that the charge will appear on their credit card statement as "SPLASH LEARNING UNLIMT", to help avoid disputed charges (the confirmation page used to say the charge might show up under the site's name or "Learning Unlimited")
- Credit card fixes

  - Payments no longer fail when the organization's name contains characters Stripe doesn't allow on statements, or for students with percentage-based financial aid
  - Fixed Cybersource payments failing to record when a student had selected more than one of the same item
  - The Stripe module shows that it isn't set up, instead of an error, when its keys haven't been entered, and the payment error page is shown if payment details don't arrive
  - Fixed rare cases where two requests at the same moment could add the same charge to a student's account twice or grant financial aid twice

- The credit card (Stripe) and donation modules no longer break if the ``stripe_settings`` or ``donation_settings`` tag holds an invalid value
- On the line items management page, an administrator of one program can no longer view, edit, delete or move another program's line items
- Importing line items from a past program now copies their options too (previously only the line items were copied)

Onsite
~~~~~~
- Check-in improvements

  - Rapid check-in finds students by first name, can be narrowed by grade and last name range, and has a more visible button for barcode check-in
  - Barcode check-in has the same options as regular check-in (attending, forms, paid in full)
  - On the teacher check-in page, teachers who checked in on the previous program day are marked with a "prev-day" badge, and viewing another day now shows that day's status
  - Fixed an error when entering a username on the teacher check-in page, and "Undo Last Checkin"/"Undo Last Checkout" on student check-in when there is nothing to undo

- On the class attendance page, an "Undo" button now appears after marking a student as attending, and the table can no longer be re-sorted while attendance is still saving
- Class changes grid improvements

  - It refreshes every 30 seconds instead of every 5 minutes (see ``onsite_classchange_grid_refresh``)
  - A new "Download schedule PDF" button opens the selected student's schedule as a PDF

- The "Onsite Scheduling for Students" page now has a search-as-you-type box for finding a student
- Onsite webapp improvements: a class search box, a navigation bar that fits better on phones, and maps that no longer need a Google Cloud API key from each chapter (the ``google_cloud_api_key`` tag has been removed; the map is shown when ``program_center`` is set and the server has a Google Maps key)
- Scrolling and open class list fixes

  - The scrolling class list now crosses out classes that fill up while it scrolls, and reloads only at the end of a scroll cycle instead of partway through the list
  - Classes are shown as full only when they reach their real capacity, ignoring the capacity multiplier and offset
  - Invalid refresh times or scroll speeds no longer break the scrolling class list; the defaults are used instead
  - The public open classes page (``/learn/<program>/openclasses``) now uses the site layout and lets visitors pick a timeslot

- Schedule printing improvements: a "Start fresh" option, a fixed automatic printer page, and ``poll_schedules.sh`` now takes the program as an argument
- Accounts made with the bulk account creation tool now get a basic profile (student accounts default to grade 9), so they show up in onsite searches by grade and class lists
- Fixed a crash when registering a new student onsite
- The ``/myesp/onsite/`` page now works for onsite users who only have access to particular programs, such as the ``onsite`` user. It used to say that they weren't a valid onsite user
- The unenroll students page no longer pre-selects past timeslots, and the mass checkout confirmation reports the right number of students
- Timeslot labels now show AM or PM on the start time as well as the end time
- The missing teachers page of teacher check-in no longer crashes when its link names a date or time slot that isn't part of the program: an unknown date shows all days with a warning, and an unknown time slot gives a "not found" page

Printables
~~~~~~~~~~
- Student schedule PDFs for more than one student are now generated in the background, with a status page that updates until the file is ready, instead of often timing out
- The teacher lists printable has a new compact "Check-in" output for a printed backup of teacher check-in
- Teacher and moderator schedules and nametags can now be sorted by the time of each person's first class
- Nametags now show the site's theme logo, and nametag options are easier to fill in
- The printables options page uses the program's moderator title instead of "Moderator"
- The student schedules printable pre-selects "Students" in the user selector
- Fixed stray "b'...'" characters in the PDF catalog, student schedules and other printables, the column widths of the "Open Rooms by Time" printable, and student schedules for classes without teachers
- Nametags and the other printables that open as their own page (rosters, schedules, class and student lists and so on) now declare UTF-8, so accented characters show correctly when the page is saved and opened later

Communications Panel and Email
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
- The communications panel now warns before you send to 2,000 or more recipients, to a list without a grade filter, or to parent or emergency contacts, and the preview page can send a test copy to yourself and warns about links to a different program's pages
- The communications panel now warns you when embedded (pasted) images are removed from an email
- Added ``{{ program.date }}``, ``{{ program.date_range }}`` and ``{{ program.teacher_reg_deadline }}`` template variables, so templates can be reused across programs
- Added new student lists for outreach, such as students who started their profile but haven't confirmed registration, students with unfinished financial aid applications, and waitlisted students
- Username searches now match the whole username (with a new "Regex?" box for regular expressions)
- The "commonly used searches" now only list user types your site uses, and the teacher and volunteer searches no longer include grade filters
- Choosing CSV output in the user list generator now downloads a file
- Combination list fixes: combining an "All ..." list with "or" now includes everyone in either list, and several conditions on the same kind of record now find the right users
- In the list generator, the second and third class application answers now show the right responses
- Group texts no longer stop partway through when a recipient has no contact info
- The email preview now reliably grows to fit the email, up to a maximum height
- Director email addresses and outgoing "From" addresses now accept ``learningu.org`` at any subdomain depth
- On sites with the contact form turned on (``contact_form_enabled``), messages are now sent whatever the visitor's email address is. Previously, most visitors got an error page and their message was lost
- Email fixes

  - Emails to users whose usernames contain spaces or special characters no longer fail, and their unsubscribe links work
  - Students on a class mailing list more than once get only one copy, students who drop all their classes are removed from the program list, and class emails reach a teacher's new address right away
  - Email delivery failure notifications now go to the right senders
  - Fixed garbled text in class change emails and the sender address of grade change request emails
  - New sites automatically get the email lists needed for class and user email addresses, and Mailman updates no longer cause errors
  - Email redirects now reject invalid destination addresses
  - Fixed an error on the email status page (``/manage/emails``) for emails with no recipients

- Fixed the formatting of the "From" field label on the communications panel

Accounts and Profiles
~~~~~~~~~~~~~~~~~~~~~
- Password changes

  - Password reset emails link straight to a page for choosing a new password, users are logged in once they've set it, and the link stops working after use
  - New passwords must be at least 8 characters, not all numbers, not a common password and not too similar to the username (existing passwords still work)
  - The change password page rejects a new password that is the same as the current one, and the reset form no longer shows a contradictory error
  - The admin login page now shows a "Forgotten your password or username?" link

- Account creation now checks the email address, username and password as they are typed
- Activation links now expire after three days, and resending an activation email works regardless of capitalization; the duplicate account check also ignores capitalization
- The list of programs shown after logging in now includes programs where only the student lottery, student applications or teacher availability is open
- Visiting ``/myesp/`` now redirects to the "Manage Your Account" page
- Profile form fixes

  - Students can no longer use the parent/guardian or emergency contact email as their own
  - Errors are no longer listed twice, and "How did you hear of this program?" is marked optional
  - A blank grade or very long name now shows a form error instead of an error page
  - Parent accounts are no longer told to register for a program, and users with non-standard account types can edit their profile

- The privacy policy link on the "Manage Your Account" page now looks like a link
- The year choices for the date of birth on the student profile (and the graduation year on the UChicago profile form) now move on at New Year, instead of keeping the previous year's range until the site is restarted

Accessibility
~~~~~~~~~~~~~
- Improved accessibility across the site: pages declare their language, images have descriptions, form fields have labels, status messages are announced, every theme has a "Skip to main content" link, and keyboard focus is clearly visible
- Many pop-up dialogs, such as the class cancellation and schedule removal confirmations, now use the site's theme styling
- Scrolling with the mouse wheel no longer changes a selected number field

Error Handling
~~~~~~~~~~~~~~
- Error pages (such as access denied and server errors) have a new design with a specific message, suggested next steps and a "Report this error" link
- Many pages now show a "not found" page or an error message, instead of crashing, when given missing or invalid input

  - Class, section, user and other IDs across student, teacher, onsite and management pages, including the class management pages
  - User searches in the communications panel, list generator and other tools
  - Opening a later step of a multi-step admin tool directly now goes back to its first step
  - Printables and onsite tools
  - Line items, timeslots and resources that were already deleted
  - Several AJAX endpoints and the theme overwrite confirmation page
  - The unenroll students page, volunteer shift import, the random class page and the archive pages

- Fixed several forms that skipped their confirmation prompts, and submit buttons no longer stay greyed out after going back to a page
- The contact form's submit button changes colour when clicked
- Removed the old miniblog (announcements) feature

Development changes
===================

- Upgraded Python (3.7 -> 3.12)
- Upgraded Django (1.11.29 -> 5.2.20 LTS), in steps through 2.2, 3.2 and 4.2
- Upgraded Bootstrap (2 -> 5); themes are now compiled from SCSS and the legacy LESS theme pipeline has been removed
- Replaced the Vagrant development setup with Docker
- Switched the test runner to pytest (with pytest-django and pytest-xdist) and fixed the Selenium tests
- Upgraded Django packages: django-debug-toolbar (1.11.1 -> 5.2.0), django-extensions (1.8.1 -> 4.1), django-filebrowser-no-grappelli (3.8.0 -> 4.0.2), django-form-utils (1.0.3 -> 1.1.0, LU fork), django-formtools (2.1 -> 2.7), django-localflavor (1.1 -> 3.1), django-recaptcha (2.0.6 -> 3.0.0), django-reversion (1.10.0 -> 5.0.2), django-sendgrid-v5 (0.9.0 -> 1.2.4), django-vanilla-views (1.0.4 -> 3.0.0), django-admin-tools (v0.9.4+esp.1) and django-argcache (v0.5.2)
- Upgraded bleach (6.0.0 -> 6.4.0), docutils (0.12 -> 0.23.1), flake8 (3.9.2 -> 7.1.1), ipython (7.34.0 -> 8.12.3), Markdown (2.3.1 -> 3.8.1), numpy (1.16.6 -> 1.26.4), pillow (8.3.2 -> 13.0.0), psycopg2 (2.8.6 -> 2.9.9), pycurl (7.19.5.1 -> 7.45.4), py3dns (3.2.1 -> 4.0.2), Pygments (2.10.0 -> 2.20.0), pytz (2015.4 -> 2023.3), selenium (2.44.0 -> 4.x), setuptools (57.5.0 -> 84.1.0), stripe (2.60.0 -> 7.5.0) and werkzeug (3.1.9, now pinned)
- Upgraded Knockout.js (2.3.0 -> 3.5.1) and Select2 (3.4.3 -> 4.1.0), and the theme editor's Node packages
- Added django-phonenumber-field (phone numbers), Faker (seed data), openpyxl (replaces xlwt), pymemcache (replaces pylibmc), pytest, pytest-cov, pytest-django and pytest-xdist
- Removed raven (Sentry), pyinotify, pylibmc, xlwt, the miniblog app and the unused bundled YUI and jsTree libraries
- Renamed the ``default_images`` and ``default_styles`` media folders to ``images`` and ``styles``
- The onsite webapp maps now use a ``GOOGLE_MAPS_EMBED_KEY`` setting in ``local_settings.py``
- Rewrote the incoming mail script (``esp/mailgates/mailgate.py``) for Python 3. It forwards mail through the new ``MAILGATE_EMAIL_BACKEND`` setting, which must be an SMTP backend; sites that send through SendGrid also need to set its SMTP settings in ``local_settings.py`` (see ``docs/dev/email.rst``)
- The admin toolbar is now in a shared template, ``elements/admin_toolbar.html``. Sites with template overrides of ``main.html``, ``sidebar/admin.html`` (barebones and bigpicture) or ``users/loginbox_content.html`` (circles) should compare them with the new versions, or the toolbar could be missing or shown twice
- ``manage.py update`` now also flushes the cache before recompiling the theme. Data migrations save through historical models, which don't invalidate cached Tags, so the recompile could otherwise write pre-migration values back.
- When no theme is loaded, ``theme_compiled.css`` now holds stock Bootstrap 5 instead of being missing. ``manage.py recompile_theme`` compiles it with the new ``compile_default_css()``; ``manage.py update`` runs that command, the Docker entrypoint runs the new ``manage.py ensure_theme_css`` (which creates the file only for a site with no theme, and logs a warning instead of reloading a selected theme whose stylesheet is missing), and ``ThemeController.clear_theme()`` now writes the file instead of deleting it. Sites with no theme that are not run with Docker must run ``manage.py update`` (or ``manage.py recompile_theme``) once after upgrading; until then their pages are unstyled. ``recompile_theme`` and ``ensure_theme_css`` (and so ``manage.py update`` and the Docker entrypoint) and the theme pages skip sites with ``LOCAL_THEME = True``, which manage their own stylesheet; only a direct call to ``clear_theme()`` would still overwrite their ``theme_compiled.css``. Such a site that has no theme, uses the default templates and has no ``theme_compiled.css`` can create the file by running ``from esp.themes.controllers import ThemeController; ThemeController().compile_default_css()`` in ``manage.py shell``. That command overwrites an existing ``theme_compiled.css``, so do not run it on a site that maintains its own.
- Removed the leftover Bootstrap 2 files from ``esp/public/media/theme_editor/`` (``bootstrap_initial.css``, the BS2 ``js/`` plugins and tests, glyphicon sprites in ``img/``, and the BS2 ``Makefile``, ``README.md``, ``LICENSE`` and ``.travis.yml``).
- Student and teacher registration main and step templates extend ``program/modules/module_base.html`` (content goes in the ``module_content`` block; the main pages also use ``module_header``), which holds the shared registration layout. The checklist context for the main pages and module pages comes from ``esp.program.modules.checklist.get_checklist_context``, and templates get it from the ``registration_checklist`` template tag. Themes can show the checklist in their own sidebar by adding a ``sidebar_extra`` block to their ``main.html`` and a ``checklist_in_sidebar`` field to their theme settings form, as bigpicture does. The ``progress_mode`` fields of ``StudentClassRegModuleInfo`` and ``ClassRegModuleInfo`` are replaced by a ``show_checklist`` boolean (migration ``0058_show_checklist`` converts existing values), and the unused ``program/modules/progressbar.html``, ``progressbar.css`` and ``images/progress/`` GIFs are removed.
