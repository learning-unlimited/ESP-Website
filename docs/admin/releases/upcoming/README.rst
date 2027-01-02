Refund Feature
==============

A new student refund feature provides administrators with the ability to instantly issue partial or full refunds directly through the website using the Stripe API. 

Administrators can navigate to the refunds page (linked under "Quick Links" in the management dashboard) and search for a student to view their transactions. The interface clearly displays the original transaction amount, how much has already been refunded, and the remaining amount available to refund. 

When a refund is submitted, it is processed synchronously via Stripe, and the results (success or failure) are shown on a confirmation screen. In either case, the CFO is sent an email indicating the status of the refund.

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
- **Student lottery (phase zero):** students stay on the lottery page until they are selected, even after the module closes. It is now listed in the registration checklist. Students it hasn't selected, including those who didn't enter, can no longer open the pages of the steps after it (such as the class lottery or class registration pages) by typing their addresses: they are sent back to the registration main page. Previously only the main page held them back, and the class lottery enrolled students who had reached its pages this way. Running the lottery now gives the winners ``Student/MainPage`` for the registration main page, and the option to also give them ``Student/All`` ("Also open all student registration deadlines for lottery winners") is no longer checked by default: ``Student/All`` opens every step at any time, which let winners sign up for classes first come, first served while the class lottery was still open. Winners now reach the two-phase class lottery while its own deadline (``Student/Classes/Lottery``) is open for students; programs that relied on the winners' ``Student/All`` for this should open that deadline for students or check the option.
- **Registration checklist:** it tells students when they are waiting on a lottery, lists the steps that open after each lottery, and hides the later steps (and the other registration requirements) from students who weren't selected in the student lottery.
- **Closed modules:** required modules outside their time window on the module schedule are no longer forced on students. The checklist lists modules outside their window as "(closed)", or with the date they open. Once the other required steps are done, it also names any that closed before the user did them.

.. figure:: ../../images/studentreg/lottery_steps_after_lotteries.png

   Figure 5: The student lottery page, with the steps that open after each lottery

.. figure:: ../../images/studentreg/lottery_all_set.png

   Figure 6: After submitting class preferences, while the class lottery is open

.. figure:: ../../images/studentreg/lottery_not_selected.png

   Figure 7: A student who wasn't selected in the student lottery

Regardless of that setting:

- **Confirming registration:** students can't confirm until every required step has opened, even if they have already done it, and the registration main page lists the steps still to open. Previously they only had to have done the required steps. Class lottery preferences and results count as signing up for classes, so students could confirm before class registration opened; if Student Class Registration is required, they now can't until it opens. A required step that closes on the module schedule before students do it no longer stops them from confirming. Students who have already confirmed stay confirmed. After paying by credit card, students only see the link to print their registration receipt once they can confirm, or if they already have.
- **New programs:** selecting a lottery on the new program form (``/manage/newprogram``) now also asks for that lottery's dates and for when class registration opens. The new program gets a deadline for each of these stages, and for each other registration step, instead of ``Student/All``, which opened every step (including class registration) for all of student registration. ``Student/Removal`` and the student webapp (``Student/Webapp``) are therefore not opened for these programs until you open them on the deadlines page. New programs without a lottery still get ``Student/All``. All new programs also get ``Student/MainPage`` with no end date, so students can still open the registration main page after registration closes. Existing programs are not changed: to keep theirs open, open ``Student/MainPage`` on the deadlines page.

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

The "autocorrect" checkbox on that page works again, and now requires the "enforce" checkbox. When adding a class would otherwise leave a student in violation of an enforced constraint, they are enrolled in a lunch period in a block they still have free, and a message says which one was added. If they have no free lunch block they are blocked as usual. Programs that already had "autocorrect" checked will keep it on.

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

Weighted Room Filters in the Scheduler
======================================

The Room Filters tab of the AJAX scheduler can now rank rooms by how closely they match, instead of only hiding the rooms that don't match exactly.

- Each room filter (minimum and maximum capacity, resource, and name) has a weight, which defaults to 1. A higher weight makes that filter count for more, and a weight of 0 ignores it.
- Each room gets a match score: 1 minus the weighted average of its squared distances from the active filters. A capacity filter's distance grows with how far the room is from the requested size. A resource or name filter counts as either a match or a miss.
- Rooms are listed best match first. Rooms that fully match are highlighted in green, and the rest show their match percentage next to the room name and in the room's tooltip.
- A new "Match Threshold" slider hides rooms that score below the chosen percentage. It defaults to 100%, so the filters work exactly as before until you move the slider down to see near matches.
- A new "Free at Timeslots" filter, which also has a weight, scores rooms by whether they are free in every timeslot you choose by clicking the timeslot headers in the grid. Chosen headers are outlined, and the Room Filters tab lists them with a Clear button. A room counts as free in a timeslot if it is available then and holds no class other than the selected one. A room that is free in only some of the chosen timeslots gets partial credit, so it can still appear once you lower the match threshold. The filter updates as classes are scheduled, including by other users.
- A new "Room fits the selected class" filter, which also has a weight, scores rooms by whether the selected class has at least one valid placement there (i.e., a green square). The room the class is already scheduled in always counts as a fit. This filter has no effect when no class is selected. It is off by default, since hiding rooms also hides classes you may want to Ctrl/Cmd+click to swap with.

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

Admin Toolbar Position
======================

In every theme except "droplets" (where it is a menu in the navbar), and on sites with no theme selected, the Admin Toolbar is now closed until you need it, instead of covering part of the page. On tablets and computers it is a tab on the left edge of the window: click the tab to slide the toolbar in, and click it again (or press Esc) to close it. If you leave it open, it stays open on the next page. On phones it is a bar above the page. The toolbar's links are now dark grey, so they are easy to read whatever the theme's link colour, and the circles theme's toolbar now includes the extra links set in the theme settings.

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

Droplets Content Background
===========================

The "Scaffolding" section of the theme editor (``/themes/customize``) now has a "Content Background (main content)" colour for the droplets theme, separate from its page "Background". When the two colours differ, the main content area is drawn as a panel in the content colour. With a Bootswatch theme, the content background stays the Bootswatch theme's background until it is changed.

Droplets sites that had already changed the page Background will show their main content on a white panel the next time the theme is compiled. To keep the old look, set Content Background to the same colour as Background.

Bulk and Automatic Class Flagging
=================================

The class search page has a new "Add Flag to All" button. Its popup lets you add a flag to all of the classes currently matching your search, create an auto-flag rule that adds the flag to any class matching your search whenever it is saved in the future, or both. Classes that already have the flag are skipped, and a message after saving reports how many classes were flagged. If the flag type is set to email teachers and an email can't be sent, a warning lists those classes so you can let their teachers know yourself.

Bug Fixes
=========

- Once a program has run its student lottery (phase zero), the class lottery ("Generate Student Schedules") now leaves out students the student lottery didn't select, or who didn't enter. Previously it assigned classes to everyone who had starred or ranked classes, including those students.
- When Mailman is enabled, saving class lottery schedules now puts the students of every section of a class on that class's mailing list. Previously a class with more than one section ended up listing only its last section's students.
- On the volunteer sign-up page, two shifts that start at the same time now each sign volunteers up for their own shift. Previously both grid cells pointed at the same shift, so picking either one signed the volunteer up for only one of them. When timeslots are grouped (``availability_group_timeslots``), a volunteer shift whose request was deleted no longer appears on the grid or breaks the page.
- Sites with no theme selected now show administrators the Admin Toolbar (user search and admin links), as themed sites do.
- The teacher custom form, teacher quiz and student custom form module pages now check required fields and field formats in the browser before submitting, as standalone custom forms do. The date check on all custom forms now also accepts the format the site re-displays saved dates in (such as "2026-11-14"). Phone numbers are no longer checked in the browser, which rejected international numbers the site accepts; the server still checks them.
- The "First Step" and "Prev Step" buttons on custom forms no longer require the current page to be filled in correctly, so users can go back without completing it first.
- Custom form questions linked to contact info (name, email, phone, address or text message request) now show and save the user's own contact info.
- Pressing Enter on a later page of a custom form (standalone, or a teacher or student registration step) now goes to the next page instead of back a page.
- Teachers can no longer load or modify a custom form they did not create through the form builder's metadata and modify endpoints (we will be adding more direction for teachers to make and use their own custom forms in the future).
- Logged-in users who can't use the custom form builder (such as students and volunteers) now see an "Access Denied" page on the ``/customforms/`` pages. Previously they were sent to the login page, which sent them straight back, in an endless redirect loop.
- Director email addresses and outgoing "From" addresses now accept ``learningu.org`` at any subdomain depth. The rule previously allowed at most one subdomain label, so an address like ``info@a.b.learningu.org`` was rejected even though the director email help text has always described any valid subdomain as acceptable. This applies to the program creation and program settings forms, the ``director_email`` model validator, and the "From" address checks used by the comm panel and automated mail.
- On the student profile, the "Use my parents as my emergency contact" button is now shown only when the parent/guardian section is on the page, and it copies only the parent/guardian and home address fields that are shown. Previously, with the parent/guardian section turned off (``student_profile_show_guardian_info``) or some of its fields hidden (``student_profile_hide_fields``), clicking the button cleared the matching emergency contact fields.
- The PDF course catalog (``/learn/<program>/catalog_pdf``) now works for students and logged-out visitors while the catalog is open. It previously sent everyone except administrators to the login page or an "access denied" page, because it was generated through the admin-only course catalog printable.
- The ``catalog_sort_fields`` tag no longer breaks the catalog when it names a field that doesn't exist (such as ``timeblock`` or a typo): the web catalog falls back to sorting classes by ID, and the PDF course catalog to sorting them by category. ``timeblock`` now means ``earliest_start`` everywhere, and the tag setting rejects fields that don't exist.
- Sorting the PDF course catalog by ``earliest_start`` after another field now orders classes by their sections' start times.
- The catalog's category headings now follow a first field of ``category`` (by category ID) or a descending category field (such as ``-category__symbol``), instead of crashing on ``category`` and leaving out the headings for a descending field.
- Changing a student's grade, and approving or rejecting a grade change request, on the admin user view page now requires a POST request.
- Teachers can now edit their class website pages inline. Inline editing controls and the "Edit this page" button were previously only shown to administrators, even though teachers of a class have permission to edit its pages. Logged-in non-admins now see the editing controls for any page or inline text block they have permission to edit, and nothing else.
- Several AJAX endpoints (QSD preview, the AJAX scheduler's change log, and class details on teacher check-in) and the theme overwrite confirmation page now answer a request with missing or invalid input with an error response or a redirect, instead of crashing. The unused ``set_donation_amount`` JSON endpoint, which changed a student's donation even on a plain page visit, has been removed.
- The teacher's application review pages no longer crash when the student ID is missing or not a number, or when "next" is used on a class with no students. They show an error page or the class roster instead.
- Survey answers saved before the switch to Python 3 now show correctly. Text answers no longer start with a stray ":", and answers to checkbox questions where more than one box was checked now show the boxes that were checked, instead of unreadable text.
- Creating a survey question type in the admin panel now fails with a validation error if there is no matching question template, instead of creating a question type that crashes any survey that uses it.
- The class management pages (manage class, add section, class availability, and approve, reject or propose class) now show a "No class was specified" error when opened without a class ID, instead of crashing.
- Charts (such as on the big board, onsite attendance, statistics, accounting and map pages) now load Highcharts' accessibility module, which adds keyboard navigation and screen reader descriptions and removes a Highcharts warning from the browser console.
- Opening a later step of a multi-step admin tool directly (for example from a bookmark or the browser's back button) now takes you back to the tool's first step instead of showing an error. This covers batch class registration, filter permissions, group texts, user groups, user records, mass deactivation and the communications panel. Errors from incomplete or out-of-date submissions of these tools, and from links to missing printable jobs, are no longer reported to the web team as server errors.
- The onsite scrolling class list now crosses out classes that fill up (or are cancelled) while it scrolls, checking at the configured refresh interval, instead of showing them as open until the end of the scroll cycle.
- Creating a program from a template program (``/manage/newprogram``) once again copies the template's module order and required settings, class registration settings, student class registration settings and program tags.
- The catalog's difficulty filter now lists the difficulty ratings when the ``teacherreg_difficulty_choices`` tag isn't set, instead of "This Shouldn't Appear!" placeholders. The tag now has a default, the four ratings ``*`` to ``****`` that the class creation form already offered, so the catalog's filter and class listings show each rating's description, such as "** – Should not be too difficult for most students.". On the class creation form, teachers see these descriptions without the stars in front.
- The ``teacherreg_difficulty_choices`` tag setting now only accepts a list of [rating, description] pairs, each with a different rating. If the tag already holds a value that isn't, the class creation form, class search and catalog use the default ratings instead of showing an error or no ratings.
- Applying colours in the theme editor (``/themes/customize``) no longer saves unchanged colours as overrides. The colour pickers turn short defaults such as ``#333`` into ``#333333``, which counted as a change.
- The "Headings" colour in the theme editor (``/themes/customize``) now takes effect when no Bootswatch theme is selected. Headings previously took the text colour instead.
- In the droplets theme, saving the theme editor (``/themes/customize``) no longer turns the navigation bar's group name black. "Group Name Color" now defaults to ``#999``, same as the default link colour. Sites whose group name already turned black can set it back with "Reset Color" (or pick a colour) and save.
- Contact links and navigation tabs in theme setup (``/themes/setup``) keep text with an apostrophe (for example "Parents' night") when the page is reopened, instead of cutting it off at the apostrophe.
- After morphing into a user, the welcome box on the page you land on names the user you morphed into, instead of still naming you until you opened another page. Switching back works the same way.
- Error messages on custom forms filled in during registration (for example "Enter a valid phone number") are white on their red box again, instead of red text on red.
- The financial aid approval page now checks the dollar amount and percent discount before approving anyone. An invalid, blank or out-of-range value (such as a negative amount or a discount over 100%) previously crashed the page or was saved as is; now no requests are approved and the page explains what to fix. Either value can now be left blank as long as the other is nonzero.
- The charts on the multi-program statistics page (``/manage/statistics/``) now show a point for each program, so visualizing statistics for a single program now works.
- The "commonly used searches" for teachers and volunteers on the communications panel and list generator no longer include grade filters.
- The "Not a Teacher!" page now puts a space between the organization name and "teacher" (for example "Splash teacher", not "Splashteacher").
- On the lunch period page during student registration, a lunch choice that can't be saved now shows its reason with that day's choices, instead of in a list of messages for every day above the form.
- On the custom form builder, "Create from previous form" keeps the form being built if the copy fails, and shows an error message. A copy now also clears "Anonymous Form" when the copied form isn't anonymous.
- On the nametag options page, a title edited under "Other" is kept when switching to "Blank".
- In the AJAX scheduler, pressing Delete while typing in a text box (such as a class filter) no longer unschedules the selected class, and typing "/" there no longer jumps to the class search box. Pressing Delete with no class selected no longer causes a JavaScript error.
- In the AJAX scheduler, the selected class (or moderator) now stays selected when the scheduler fetches recent changes, unless another user changed it. Your own recent changes, such as moving a class twice within a few seconds or assigning a moderator, used to clear the selection, as did any comment or moderator change by another user. The highlighted available timeslots are updated at the same time. Selecting another moderator straight after assigning one no longer shows the wrong moderator on the class.
- The AJAX scheduler stays in sync better when several users schedule at once. If one of your changes is rejected, the class goes back to where the server has it, including any move another user just made, instead of where it was before. Classes no longer disappear from the grid, and moderators another user just removed no longer reappear, when changes cross. If another user schedules a class that was added after you opened the scheduler, you're asked to reload; before, every later change was silently ignored. The scheduler also no longer gets stuck loading when a class that was scheduled in the last 12 hours has been deleted.
- On the statistics page (``/manage/statistics``), the "Enrollment and Attendance by # of Timeblocks" chart for the class hours query is drawn again, with each series' average in the legend. It had been blank since the site's charting library was updated to Highcharts 12. A series with no data, such as attendance before the program, is now listed without an average instead of "NaN".
- On the big board, Shift-dragging a "popular classes" chart pans it again, up to the top of the tallest stacked column. Panning had stopped working, with a JavaScript error on every mouse move, since the site's charting library was updated to Highcharts 12.
- In two-phase student registration, ranking a class that has more than one section starting in the same timeblock now saves the choice on one of those sections.
- On sites with the contact form turned on (``contact_form_enabled``), messages are now sent whatever the visitor's email domain. Previously, unless the visitor's address was at the site's own domain or ``learningu.org``, they got an error page and the message was lost. Messages now come from the site's ``info@`` address instead of the visitor's. Replies still go to the visitor unless they chose to be anonymous, and the message now includes their email address.
- ``/myesp/onsite/``, which takes onsite users to their program's onsite page, now works for users with onsite access to particular programs, such as the ``onsite`` user, which gets access to each new program. It used to tell them that they weren't a valid onsite user unless they had access to all programs.
- While the class lottery holds a student, the registration checklist no longer shows the steps after it (such as "Sign up for Classes") as done, or counts them in its progress bar. Submitting class lottery preferences counted as signing up for classes, so students waiting on the class lottery saw a tick there and "4 of 4 registration requirements done".
- The student registration checklist now shows steps whose deadline isn't open (such as "Financial Aid Application" or "Credit Card Payment") as "(closed)", or with the date they open. They used to stay links, which led to a page saying that student registration was closed.
- A lunch period no longer counts as signing up for a class. Students with only a lunch period saw a tick beside "Sign up for Classes", and could confirm their registration without any classes even if that step was required.
- Students who have confirmed their registration can still view their receipt if they later have a required step left to do, such as after dropping all of their classes.
- When class registration has an opening date that is still to come, the schedule on the student registration main page now shows that date. It used to say "Student registration is no longer open", for instance to students looking at their class lottery results.
- The default text above that schedule, which links to the catalog and tells students to click "Confirm", is now left out until that date, and after the "Sign up for Classes" module's end date. Text you have written there still shows.
- When registration is closed, the note above that schedule now names the button that shows students their receipt or confirms their registration, and only if the button is on the page. It used to call it "Save".
- Saving the class lottery's results again now also updates pages for students who lost a class and got nothing in its place. They could still be shown as enrolled in it.
- Students who entered the student lottery alone are no longer told that "your group was not selected". That page also no longer causes a JavaScript error when students can't change groups.
- On the class lottery's starring and ranking pages, the save button no longer covers the heading.
- Student application questions for the whole program (rather than for a class) now have to be answered before "Extra Application Info" counts as done, and students' answers to them are saved. The step was marked done without them, and the answers were lost.
- Submitting a copy of the student application page that was opened before a question was added to it (for instance, by signing up for a class with its own question in another tab) no longer erases the student's saved answer to that question.
- On the top classes page of survey management, "Filter" now stays on the survey you chose. In a program with more than one student survey, it used to go back to the list of surveys and drop the new minimums. A minimum of 0 ratings no longer crashes the page.
- The survey results pages (review, PDF and spreadsheet dump) now ignore a malformed teacher, class or section ID in the URL instead of crashing.
- Teachers reviewing survey results can no longer view the results for another teacher's classes by changing the teacher, class or section ID in the URL.
- The comm panel now warns you when embedded (pasted) images are removed from an email.
- On the admissions dashboard, teachers can now only see and update approved applications for their own classes. Program administrators can also no longer open or update another program's applications there. Saving also now finishes properly, and shows an error if some changes weren't saved.
- On the Manage Volunteers page, program administrators can no longer view or change another program's volunteer shifts by editing or saving a shift with its ID. Saving a shift that no longer exists, or opening the edit form without a shift, now shows a "page not found" error instead of a server error.
- On the survey management pages, program administrators can no longer view, edit, move or delete another program's surveys and questions, add questions to another program's survey, or view its individual survey responses. Importing a survey from another program still works. Saving a survey or question that no longer exists now shows an error instead of creating a new one.
- Survey results charts now show answer labels that contain parentheses, backslashes, apostrophes, quotation marks, "&" or "+" correctly.
- On the Teacher Training and Interviews management page, program administrators can no longer view, edit, move or delete another program's events, or this program's class time blocks and other events that aren't teacher training or interviews, by posting their ID. Deleting another program's interview or training session no longer removes its teacher sign-ups, and deleting a class time block no longer removes its classrooms.
- Saving lottery schedules on the Lottery Frontend page now refuses schedules that name class sections outside the program or students outside its lottery, so a program administrator can no longer change enrollments or class mailing lists in another program with a hand-made request. When a save is refused, the page now says so instead of reporting that the schedules were saved.
- On the application review page for a class, program administrators can no longer accept students into, or reject students from, another program's classes by changing the class ID in the Accept or Reject link.
- On the teacher's application review roster for a class, a student with more than one registration for the class (for example Applied and Enrolled) is now listed once, and "next" after reviewing them no longer opens the same student again.
- On the deadlines page, program administrators can no longer open, close, delete or change the dates of another program's deadlines and permissions, or of site-wide permissions, by changing the permission ID in a link or form.

Developer Notes
===============

- Upgraded Django from 4.2.30 to 5.2.14 (LTS).
- Updated dependencies for Django 5.2 compatibility: ``django-debug-toolbar`` 5.1.0 → 5.2.0.
- ``manage.py update`` now also flushes the cache before recompiling the theme. Data migrations save through historical models, which don't invalidate cached Tags, so the recompile could otherwise write pre-migration values back.
- When no theme is loaded, ``theme_compiled.css`` now holds stock Bootstrap 5 instead of being missing. ``manage.py recompile_theme`` compiles it with the new ``compile_default_css()``; ``manage.py update`` runs that command, the Docker entrypoint runs the new ``manage.py ensure_theme_css`` (which creates the file only for a site with no theme, and logs a warning instead of reloading a selected theme whose stylesheet is missing), and ``ThemeController.clear_theme()`` now writes the file instead of deleting it. Sites with no theme that are not run with Docker must run ``manage.py update`` (or ``manage.py recompile_theme``) once after upgrading; until then their pages are unstyled. ``recompile_theme`` and ``ensure_theme_css`` (and so ``manage.py update`` and the Docker entrypoint) and the theme pages skip sites with ``LOCAL_THEME = True``, which manage their own stylesheet; only a direct call to ``clear_theme()`` would still overwrite their ``theme_compiled.css``. Such a site that has no theme, uses the default templates and has no ``theme_compiled.css`` can create the file by running ``from esp.themes.controllers import ThemeController; ThemeController().compile_default_css()`` in ``manage.py shell``. That command overwrites an existing ``theme_compiled.css``, so do not run it on a site that maintains its own.
- Removed the leftover Bootstrap 2 files from ``esp/public/media/theme_editor/`` (``bootstrap_initial.css``, the BS2 ``js/`` plugins and tests, glyphicon sprites in ``img/``, and the BS2 ``Makefile``, ``README.md``, ``LICENSE`` and ``.travis.yml``).
- Student and teacher registration main and step templates extend ``program/modules/module_base.html`` (content goes in the ``module_content`` block; the main pages also use ``module_header``), which holds the shared registration layout. The checklist context for the main pages and module pages comes from ``esp.program.modules.checklist.get_checklist_context``, and templates get it from the ``registration_checklist`` template tag. Themes can show the checklist in their own sidebar by adding a ``sidebar_extra`` block to their ``main.html`` and a ``checklist_in_sidebar`` field to their theme settings form, as bigpicture does. The ``progress_mode`` fields of ``StudentClassRegModuleInfo`` and ``ClassRegModuleInfo`` are replaced by a ``show_checklist`` boolean (migration ``0058_show_checklist`` converts existing values), and the unused ``program/modules/progressbar.html``, ``progressbar.css`` and ``images/progress/`` GIFs are removed.
