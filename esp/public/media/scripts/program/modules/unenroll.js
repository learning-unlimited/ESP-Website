function setup() {
    // entry point
    setup_handlers.call(this);
    fetch_status.call(this);
    setInterval(poll_status.bind(this), 15000);
}

function fetch_status() {
    $j.getJSON(program_base_url + 'unenroll_status',
               handle_status.bind(this));
}

function poll_status() {
    $j.getJSON(program_base_url + 'unenroll_status?cache_only',
               handle_status.bind(this));
}

function handle_status(data) {
    // enrollments: { enrollment id -> (user id, section id) }
    // student_timeslots: { user id -> event id of first class timeslot }
    // section_timeslots: { section id -> event id of first timeslot }
    if (data !== null) {
        this.enrollments = data.enrollments;
        this.student_timeslots = data.student_timeslots;
        this.section_timeslots = data.section_timeslots;
        this.stale = false;
    }
    else {
        // cache_only returned none
        this.stale = true;
    }
    handle_update.call(this);
}

function handle_update(event) {
    // toggle timeslots before/after the current one
    if (event !== undefined) {
        update_checkboxes.call(this, event);
    }

    // recalculate data
    var students = selected_students.call(this);
    var sections = selected_sections.call(this);
    var enrollments = selected_enrollments.call(this, students, sections);

    // populate the form field to be submitted
    var submission = $j('#program_form').prop('selected_enrollments');
    submission.value = _.keys(enrollments);

    // enable the submit button if submissions is non-empty
    $j('#program_form [type=submit]').prop('disabled', _.isEmpty(enrollments));

    // display a message
    $j('#message').html("You have selected <b>" + _.size(students) + " students</b> to be dropped from <b>" + _.size(sections) + " classes</b> (" + _.size(enrollments) + " enrollments total)");

    // show "refresh data" link if data is non-stale
    $j('#refresh').toggle(this.stale);
}

function selected_enrollments(students, sections) {
    // set of students x set of sections -> set of enrollment ids
    return _.pick(this.enrollments, function (student_section) {
        var student = student_section[0];
        var section = student_section[1];
        return _.has(students, student) && _.has(sections, section);
    });
}

function selected_students() {
    // return the set of selected students, as an object
    // { user id -> value if student is selected }
    var timeslot_selected = selected_timeslots('student_timeslots');
    return _.pick(this.student_timeslots, function (ts) {
        return timeslot_selected[ts];
    });
}

function selected_sections() {
    // return the set of selected sections, as an object
    // { section id -> value if section is selected }
    var timeslot_selected = selected_timeslots('section_timeslots');
    return _.pick(this.section_timeslots, function (ts) {
        return timeslot_selected[ts];
    });
}

function selected_timeslots(name) {
    // return the set of selected timeslots, as an object
    // { timeslot id -> whether the timeslot is selected }
    // name is either "student_timeslots" or "section_timeslots"
    var elements = $j('#program_form').prop(name);
    return _.zipObject(_.map(elements, function (el) {
        return [el.value, el.checked];
    }));
}

function setup_handlers() {
    $j('#program_form').change(handle_update.bind(this));
    $j('#program_form').submit(function () {
        if (this.stale) {
            return confirm("The data on this page is out-of-date, and it is recommended to click Refresh Data before submitting. Are you sure you want to continue anyway?");
        }
    }.bind(this));
    $j('#refresh').click(fetch_status.bind(this));
}

function update_checkboxes(event) {
    // get all checkboxes in the same group
    var group = $j('#program_form').prop(event.target.name);
    var seq = parseInt(event.target.getAttribute('data-seq'), 10);
    _.each(group, function (other) {
        var other_seq = parseInt(other.getAttribute('data-seq'), 10);
        // if checked, check all earlier timeslots as well
        // if not checked, uncheck all later timeslots
        if (event.target.checked && other_seq <= seq ||
           !event.target.checked && other_seq >= seq) {
            other.checked = event.target.checked;
        }
    });
}

function parse_positive_int(raw) {
    if (typeof raw !== 'string') {
        raw = String(raw || '');
    }
    raw = raw.trim();
    if (!/^\d+$/.test(raw)) {
        return null;
    }
    var value = parseInt(raw, 10);
    return value >= 1 ? value : null;
}

function format_remaining(ms) {
    var totalSeconds = Math.max(0, Math.ceil(ms / 1000));
    var mins = Math.floor(totalSeconds / 60);
    var secs = totalSeconds % 60;
    return mins + ':' + (secs < 10 ? '0' : '') + secs;
}

function get_autopilot_csrf_token() {
    var token = $j('#auto-unenroll-controls input[name=csrfmiddlewaretoken]').val();
    if (!token && typeof csrf_token === 'function') {
        token = csrf_token();
    }
    return token || '';
}

function setup_autopilot(ctx) {
    if ($j('#auto-unenroll-controls').length === 0) {
        return;
    }
    var state = {
        running: false,
        inFlight: false,
        tickTimer: null,
        countdownTimer: null,
        endTime: null,
        totalRegs: 0,
        totalStudents: 0
    };

    function showError(msg) {
        if (msg) {
            $j('#autopilot-error').text(msg).show();
        } else {
            $j('#autopilot-error').hide().text('');
        }
    }

    function setStateLabel(label) {
        $j('#autopilot-state').text(label);
    }

    function stopAutopilot(label, errMsg) {
        state.running = false;
        if (state.tickTimer !== null) {
            clearInterval(state.tickTimer);
            state.tickTimer = null;
        }
        if (state.countdownTimer !== null) {
            clearInterval(state.countdownTimer);
            state.countdownTimer = null;
        }
        state.endTime = null;
        $j('#autopilot-start').prop('disabled', false);
        $j('#autopilot-stop').prop('disabled', true);
        $j('#autopilot-interval, #autopilot-duration').prop('disabled', false);
        $j('#autopilot-remaining').text('--');
        setStateLabel(label || 'Stopped');
        if (errMsg) {
            showError(errMsg);
        }
    }

    function updateCountdown() {
        if (!state.running || state.endTime === null) {
            return;
        }
        var remaining = state.endTime - Date.now();
        if (remaining <= 0) {
            stopAutopilot('Completed');
            return;
        }
        $j('#autopilot-remaining').text(format_remaining(remaining));
    }

    function runTick() {
        if (!state.running || state.inFlight) {
            return;
        }
        if (state.endTime !== null && Date.now() >= state.endTime) {
            stopAutopilot('Completed');
            return;
        }
        state.inFlight = true;
        var token = get_autopilot_csrf_token();
        $j.ajax({
            url: program_base_url + 'auto_unenroll',
            method: 'POST',
            dataType: 'json',
            headers: token ? { 'X-CSRFToken': token } : {},
            data: token ? { csrfmiddlewaretoken: token } : {}
        }).done(function (data) {
            if (!data || data.status !== 'ok') {
                stopAutopilot('Error', 'Auto-unenroll returned an unexpected response.');
                return;
            }
            var regs = parseInt(data.unenrolled_registrations, 10) || 0;
            var students = parseInt(data.unenrolled_students, 10) || 0;
            state.totalRegs += regs;
            state.totalStudents += students;
            $j('#autopilot-last-run').text(new Date(data.timestamp).toLocaleTimeString());
            $j('#autopilot-count').text(
                state.totalRegs + ' registrations (' + state.totalStudents + ' students)');
            fetch_status.call(ctx);
        }).fail(function () {
            stopAutopilot('Error', 'Auto-unenroll request failed. Autopilot has been stopped.');
        }).always(function () {
            state.inFlight = false;
        });
    }

    $j('#autopilot-start').click(function () {
        var intervalMin = parse_positive_int($j('#autopilot-interval').val());
        var durationMin = parse_positive_int($j('#autopilot-duration').val());
        if (intervalMin === null || durationMin === null) {
            showError('Interval and duration must be positive whole numbers (minutes).');
            return;
        }
        showError('');
        state.running = true;
        state.totalRegs = 0;
        state.totalStudents = 0;
        state.endTime = Date.now() + durationMin * 60 * 1000;
        $j('#autopilot-count').text('0 registrations (0 students)');
        $j('#autopilot-start').prop('disabled', true);
        $j('#autopilot-stop').prop('disabled', false);
        $j('#autopilot-interval, #autopilot-duration').prop('disabled', true);
        setStateLabel('Running');
        updateCountdown();
        state.countdownTimer = setInterval(updateCountdown, 1000);
        state.tickTimer = setInterval(runTick, intervalMin * 60 * 1000);
        runTick();
    });

    $j('#autopilot-stop').click(function () {
        stopAutopilot('Stopped');
    });
}

$j(document).ready(function () {
    var ctx = {};
    setup.call(ctx);
    setup_autopilot(ctx);
});
