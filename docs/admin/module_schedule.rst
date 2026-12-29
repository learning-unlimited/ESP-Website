==========================================
Program Module Schedule & Permission Dates
==========================================

.. contents:: :local:

Overview
========
The Program Module Management System allows administrators to configure registration schedules and operational time windows for Students, Teachers, and Volunteers. In ESP, module availability and registration timing are controlled via:

1. **Program Permissions**: Permission records associated with start and end dates (``start_date`` and ``end_date``) assigned to Django auth Groups (``Student``, ``Teacher``, ``Volunteer``).
2. **Program Module Objects** (``ProgramModuleObj``): Subclasses of ``ExpirableModel`` that store module-specific sequence numbers (``seq``), requirement settings (``required``, ``required_label``), and active time boundaries (``start_date`` and ``end_date``).

When a new program is created, initial role permissions are generated from the program setup form dates. ``ProgramModuleObj`` records are created lazily by ``Program.getModules()``/``getFromProgModule()``, and their ``start_date``/``end_date`` default to ``NULL`` unless explicitly set (e.g., via the module schedule API).

Model Architecture: ExpirableModel Subclass
===========================================
``ProgramModuleObj`` subclasses ``ExpirableModel``, providing every module record with native, time-aware windowing:

* ``start_date``: Nullable ``DateTimeField``. Indicates when the module opens for users.
* ``end_date``: Nullable ``DateTimeField``. Indicates when the module closes.
* ``NULL`` handling: A ``NULL`` timestamp is interpreted as "no expiry" (always open from that boundary).
* ``is_valid(when=None)``: Helper method that evaluates whether a module object is active at a given timestamp.
* ``is_open(user=None)``, ``has_ended(user=None)`` and ``opens_at(user=None)``: the module's window for a user. By default these follow ``start_date`` and ``end_date``; ``StudentRegTwoPhase`` also follows its ``Student/Classes/Lottery`` deadlines (see below).

ProgramModuleObj Model Fields
------------------------------
The complete set of fields on a ``ProgramModuleObj`` record:

+--------------------+------------------------------+----------------------------------------------------------+
| Field              | Type                         | Description                                              |
+====================+==============================+==========================================================+
| ``program``        | ForeignKey (Program)         | The program this module object belongs to.               |
+--------------------+------------------------------+----------------------------------------------------------+
| ``module``         | ForeignKey (ProgramModule)   | The module definition (handler, module_type, seq).       |
+--------------------+------------------------------+----------------------------------------------------------+
| ``seq``            | IntegerField                 | Display order (ascending). Drag-to-reorder in timeline.  |
+--------------------+------------------------------+----------------------------------------------------------+
| ``required``       | BooleanField                 | If True, users are forced through this step first.       |
+--------------------+------------------------------+----------------------------------------------------------+
| ``required_label`` | CharField (80)               | Optional text to clarify requirement (e.g. "For minors") |
+--------------------+------------------------------+----------------------------------------------------------+
| ``link_title``     | CharField (64)               | Override for module's display link title. Leave blank    |
|                    |                              | to use the module's default.                             |
+--------------------+------------------------------+----------------------------------------------------------+
| ``start_date``     | DateTimeField (nullable)     | When module opens. NULL = no start constraint.           |
+--------------------+------------------------------+----------------------------------------------------------+
| ``end_date``       | DateTimeField (nullable)     | When module closes. NULL = no end constraint.            |
+--------------------+------------------------------+----------------------------------------------------------+

Backward Compatibility & Migration Strategy
-------------------------------------------
Subclassing ``ExpirableModel`` maintains complete backward compatibility across existing program installations:

* Non-destructive database migration adds nullable ``start_date`` and ``end_date`` columns.
* Pre-existing ``ProgramModuleObj`` records retain ``NULL`` values, interpreting them as indefinitely open with zero disruption to active programs.

Module Type Reference
---------------------
Every ``ProgramModule`` has a ``module_type`` field that determines the URL prefix and registration phase it belongs to:

+----------------+-----------------------------------------------+-----------------------------+
| ``module_type``| URL Prefix                                    | Registration Role           |
+================+===============================================+=============================+
| ``learn``      | ``/learn/<program>/<instance>/*``             | Student registration        |
+----------------+-----------------------------------------------+-----------------------------+
| ``teach``      | ``/teach/<program>/<instance>/*``             | Teacher registration        |
+----------------+-----------------------------------------------+-----------------------------+
| ``volunteer``  | ``/volunteer/<program>/<instance>/*``         | Volunteer registration      |
+----------------+-----------------------------------------------+-----------------------------+
| ``manage``     | ``/manage/<program>/<instance>/*``            | Admin/management pages      |
+----------------+-----------------------------------------------+-----------------------------+
| ``onsite``     | ``/onsite/<program>/<instance>/*``            | Day-of onsite operations    |
+----------------+-----------------------------------------------+-----------------------------+

Time-Filtering in Program.getModules()
---------------------------------------
To maintain high performance without returning stale registration views:

1. ``Program.getModules()`` retrieves the program's module objects list from the Memcached layer.
2. For non-admin users, the ``is_open(user)`` filter is evaluated dynamically in the request path after cache retrieval.
3. Cache invalidation on ``save()`` guarantees instant propagation of schedule edits while avoiding database query overhead during active registration.

Initial Permission and Date Generation
======================================
When creating a program via the new program form (or invoking ``prepare_program()`` directly in code), the system populates initial student/teacher permission records based on the program form dates.

Program Form Date Fields
------------------------
The new program setup form collects four primary date boundaries:

* ``student_reg_start``: Opening timestamp for student registration.
* ``student_reg_end``: Closing timestamp for student registration.
* ``teacher_reg_start``: Opening timestamp for teacher registration.
* ``teacher_reg_end``: Closing timestamp for teacher registration.

Selecting a lottery question on the form also asks for that lottery's dates, and for when class registration opens:

* ``student_lottery_start``, ``student_lottery_end``: When students can enter the lottery to the program.
* ``class_lottery_start``, ``class_lottery_end``: When students can enter the lottery for classes.
* ``class_reg_start``: When students can start signing up for classes directly. This closes at ``student_reg_end``.

The stages must be in this order, can't overlap, and must fall within student registration. Leave some time between
them to run each lottery.

These dates are only asked for when creating a program. If you add a lottery to an existing program:

1. Set the dates of each stage on the module management page, which also sets its deadline.
2. Give the other steps their own deadlines too (see `Student Permissions with Lotteries`_).
3. Close ``Student/All`` on the deadlines page. While it is open, students can use every stage outside its dates.

For the full steps, see `Setting up student registration <program_modules.rst#setting-up-student-registration>`_.

Default Core Permissions
------------------------
By default, ``prepare_program()`` generates base role permissions for students and teachers:

* ``Student/All``: Dated with ``student_reg_start`` and ``student_reg_end``. Not created with lottery dates (see below).
* ``Student/MainPage``: Starts on ``student_reg_start`` and never ends, so students can still open the registration
  main page after registration closes.
* ``Student/Profile``: Starts on ``student_reg_start``.
* ``Teacher/All``: Dated with ``teacher_reg_start`` and ``teacher_reg_end``.
* ``Teacher/Classes/View``, ``Teacher/MainPage``, ``Teacher/Profile``: Start on ``teacher_reg_start``.
* ``Teacher/Classes/Schedule``: Starts on ``teacher_reg_start`` and never ends. Controls whether teachers and
  moderators see the room and time assigned to their sections on the teacher class registration page. Close it
  while scheduling is in progress to hide assignments that are not final yet, then re-open it once the schedule
  is settled. Note that ``Teacher/All`` and ``Teacher/Classes/All`` imply it, so those must not be open at the
  same time for the deadline to take effect.

Student Permissions with Lotteries
----------------------------------
``Student/All`` opens every step at once, so when lottery dates are given each stage gets its own permission instead:

* ``Student/PhaseZero``: Dated with ``student_lottery_start`` and ``student_lottery_end``.
* ``Student/Classes/Lottery``: Dated with ``class_lottery_start`` and ``class_lottery_end``.
* ``Student/Classes``: Dated with ``class_reg_start`` and ``student_reg_end``.
* The other steps (``Student/Acknowledgement``, ``Student/FormstackMedliab``, ``Student/Applications``,
  ``Student/Classes/Lunch``, ``Student/Confirm``, ``Student/Cancel``, ``Student/Finaid``, ``Student/ExtraCosts`` and
  ``Student/Payment``): Dated with ``student_reg_start`` and ``student_reg_end``.

``Student/Removal`` and ``Student/Webapp`` are not created, so open them on the deadlines page if you need them.
Neither is ``Student/Catalog``: the catalog is open unless that deadline exists and is closed.

Code that calls ``prepare_program()`` without ``class_reg_start`` gets ``Student/All``, whichever modules it selects.

Module-Associated Permission Generation
---------------------------------------

Module-specific permission dates are also generated during ``prepare_program()``. The module handler's ``permission_types``/``get_permission_types()`` are inspected and matching program-level ``Permission`` records for the inferred role group are created. These ``Permission`` records synchronized whenever ``ProgramModuleObj.sync_permissions()`` is invoked (for example, after updating a module's ``start_date``/``end_date`` through the module schedule update API).

Module Object Date Inheritance (ProgramModuleObj)
=================================================
When ``Program.getModules()`` is invoked, the system initializes ``ProgramModuleObj`` instances for each enabled module in the program.

How Dates Are Inherited
-----------------------
During creation of a new ``ProgramModuleObj`` in ``getFromProgModule()``:

1. If cloning from a previous program instance, sequence numbers, requirement flags, and dates are copied from the previous ``ProgramModuleObj``.
2. For fresh program modules, initial dates are populated from matching program ``Permission`` records:

   * The module handler's permission types are determined.
   * The module type (``learn``, ``teach``, ``volunteer``) maps to the corresponding user role group (``Student``, ``Teacher``, ``Volunteer``).
   * The system queries matching ``Permission`` records for the program filtering on:

     * ``program=prog``
     * ``permission_type__in=perm_types``
     * ``user__isnull=True``
     * ``user_filter__isnull=True``
     * Matching Django auth ``Group`` (``role``)

   * If a matching permission record is found, ``BaseModule.start_date`` and ``BaseModule.end_date`` are set to ``perm.start_date`` and ``perm.end_date``.

Module Schedule APIs & Admin Interactions
=========================================
The module schedule functionality is currently exposed via JSON endpoints under ``/manage/<program_type>/<program_term>/module_schedule/`` (see the "Module Schedule API Reference" section below). These endpoints support listing modules, updating ``start_date``/``end_date``/metadata, previewing active modules at a given time, detecting conflicts, and bulk reordering.

Bidirectional Permission Sync (sync_permissions)
================================================
When a ``ProgramModuleObj``'s ``start_date`` or ``end_date`` is updated via the module schedule update API, the ``sync_permissions()`` method is invoked to propagate date changes back to the backend ``Permission`` table. (Edits made directly in the Django admin do not currently call ``sync_permissions()`` automatically.)

1. Retrieves ``permission_types`` from the module handler.
2. Determines the correct Django auth ``Group`` (``Student``, ``Teacher``, ``Volunteer``) by inspecting the ``permission_type`` prefix or falling back to ``module_type``.
3. If a matching ``Permission`` record exists for the program+role+type, it is updated via ``perms.update(start_date=..., end_date=...)``. If none exists, a new ``Permission`` record is created.
4. Logs a warning if the role cannot be determined or the Group does not exist, then continues (non-fatal).

This ensures the module schedule and the permission deadline system remain **fully in sync** regardless of which interface the administrator uses.

Permission Types per Module Handler
------------------------------------
Key handler classes and their ``permission_types``:

+-------------------------------------------+------------------------------------+
| Handler Class                             | permission_types                   |
+===========================================+====================================+
| ``StudentClassRegModule``                 | ``Student/Classes``                |
+-------------------------------------------+------------------------------------+
| ``TeacherClassRegModule``                 | ``Teacher/Classes/All``            |
+-------------------------------------------+------------------------------------+
| ``RegProfileModule``                      | ``Student/Profile``,               |
|                                           | ``Teacher/Profile``                |
+-------------------------------------------+------------------------------------+
| ``AvailabilityModule``                    | ``Teacher/Availability``           |
+-------------------------------------------+------------------------------------+
| ``StudentRegPhaseZero``                   | ``Student/PhaseZero``              |
+-------------------------------------------+------------------------------------+
| ``StudentRegTwoPhase``                    | ``Student/Classes/Lottery``        |
+-------------------------------------------+------------------------------------+
| ``StudentExtraCosts``                     | ``Student/ExtraCosts``             |
+-------------------------------------------+------------------------------------+
| ``StudentAcknowledgementModule``          | ``Student/Acknowledgement``        |
+-------------------------------------------+------------------------------------+
| ``TeacherAcknowledgementModule``          | ``Teacher/Acknowledgement``        |
+-------------------------------------------+------------------------------------+
| ``VolunteerSignup``                       | ``Volunteer/Signup``               |
+-------------------------------------------+------------------------------------+
| ``StudentRegConfirm``                     | ``Student/Confirm``                |
+-------------------------------------------+------------------------------------+
| ``StudentLunchSelection``                 | ``Student/Classes/Lunch``          |
+-------------------------------------------+------------------------------------+
| ``StudentSurveyModule``                   | ``Student/Survey``                 |
+-------------------------------------------+------------------------------------+
| ``TeacherSurveyModule``                   | ``Teacher/Survey``                 |
+-------------------------------------------+------------------------------------+

Module Questions Integration
============================
The timeline's side panel reuses the module group structure from the Module Questions interface:

* Enabling a module group in the timeline automatically instantiates the corresponding ``ProgramModuleObj`` records with ``start_date = now()`` and syncs with the questions interface.
* Disabling a module group prompts for student activity confirmation before issuing a deletion request.

Accessibility & Keyboard Navigation (WCAG 2.1 AA)
=================================================
The module schedule interface meets full WCAG 2.1 AA accessibility standards:

* **ARIA Roles**: Handles use ``role="slider"`` with ``aria-valuemin``, ``aria-valuemax``, and ``aria-valuenow``. Module rows use ``role="group"``.
* **Keyboard Navigation**:

  * ``Tab`` / ``Shift+Tab`` moves focus across timeline controls.
  * ``Arrow Left`` / ``Arrow Right`` adjusts dates by 1 hour (or 1 day with ``Shift``).
  * ``Alt+Up`` / ``Alt+Down`` reorders row sequence positions.

* **Live Announcements**: An ``aria-live="polite"`` region announces updated dates during drag and keyboard nudging.

Conflict Detection & Special Guards
====================================

Special-Case Handler Guards
---------------------------
Certain modules require continuous availability or locked sequencing:

* ``always_enabled = True``: Handler class property indicating the module remains active regardless of timestamp.
* ``seq_locked = True``: Handler class property preventing reordering of the module sequence position.

Required Modules and Lottery Gates
----------------------------------
While "Force show required modules" is on, students are sent through the program's required modules in order (``findModule``). A required module outside its time window isn't forced; the registration checklist still lists it, marked "(closed)" or with its opening date. Two handlers are gates, set by their ``gate_lifts`` class property:

* ``StudentRegTwoPhase`` (``'closed'``): holds students from before the module opens until its window ends (or its ``Student/Classes/Lottery`` deadline closes), even once they have submitted their preferences. Its ``Student/Classes/Lottery`` deadlines also count, including one student's own extension: while none is open for a student, the module counts as closed for them (or not yet open, if one is still to come). Once the class lottery has ended, it is no longer a step students must complete to confirm their registration. Broader permissions such as ``Student/All`` don't keep it open.
* ``StudentRegPhaseZero`` (``'completed'``): holds students until they are selected in the student lottery, even after its window ends. Until then, the pages of the student modules after it (``seq``) send them back to the registration main page (``ProgramModuleObj.student_lottery_ahead``, checked by ``selected_in_student_lottery``, which ``needs_student_in_grade`` and the donation page use), so they can't reach them by their addresses either. Onsite staff (or administrators) of the program registering a student pass.

Until a gate opens, students held at it see a page saying when it opens, alongside the registration checklist.

``ProgramModuleObj.gate_status(user)`` reports where a user stands with a module, for both ``findModule`` and the checklist.

The student checklist also marks a step inside its time window as "(closed)", or with its opening date, when the deadline that its page checks with ``meets_deadline`` isn't open for the student (``ProgramModuleObj.main_view_deadline_state``). If the step is required, it still has to be done before the student can confirm, so it still counts in the progress bar.

Students also can't confirm while a required step is still to open for them (``ProgramModuleObj.still_to_open``), even if it's done: when its time window hasn't started, or its own deadline is still to open and hasn't been open for them before. The registration main page lists these steps under the "Confirm" button.

Schedule Conflict Detection Engine
-----------------------------------
Phase-based registration programs use mutual exclusion rules (e.g. lottery signup and FCFS registration cannot run concurrently):

* Handlers declare conflicting modules via a ``conflicts_with`` class attribute.
* The ``/manage/<program_type>/<program_term>/module_schedule/conflicts/`` endpoint scans module time windows and reports overlaps for handlers that declare conflicts via the ``conflicts_with`` class attribute.

Module Schedule API Reference
=============================
The module management interface interacts with the backend via REST/AJAX endpoints:

* ``GET /manage/<program_type>/<program_term>/module_schedule/``: Returns JSON payload of program module objects grouped by ``module_type``.
* ``POST /manage/<program_type>/<program_term>/module_schedule/update/``: Updates ``start_date``, ``end_date``, ``seq``, and other editable fields for a module object.
* ``POST /manage/<program_type>/<program_term>/module_schedule/reorder/``: Bulk updates ``seq`` for multiple module objects.
* ``GET /manage/<program_type>/<program_term>/module_schedule/conflicts/``: Returns scheduling conflicts and overlapping time windows as JSON.
* ``GET /manage/<program_type>/<program_term>/module_schedule/preview/?at=<timestamp>``: Previews modules active at a given time.

Testing Guidelines & Verification
=================================
Unit tests for the module schedule endpoints and conflict detection reside in ``esp/esp/program/modules/tests/``:

* ``test_module_schedule_api.py``: Validates auth, listing modules, updating dates/metadata, and preview behavior.
* ``test_module_schedule_conflicts_api.py``: Validates conflict detection based on ``conflicts_with`` and time-window overlap.
* **Auth Group Setup**: Fresh test databases must invoke ``user_role_setup()`` to seed role groups before committing program permissions.

Developer Reference & File Locations
====================================

* **Program Setup Utility**: ``esp/esp/program/setup.py`` (``prepare_program``, ``commit_program``)
* **Module Base & Factory**: ``esp/esp/program/modules/base.py`` (``getFromProgModule``, ``ProgramModuleObj``)
* **Unit Test Suite**: ``esp/esp/program/tests.py`` (``NewProgramModulePermissionsTest``, ``NewProgramLotteryDatesTest``)
