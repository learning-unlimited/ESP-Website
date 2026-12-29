describe("ChangelogFetcher", function() {
    var c = new ChangelogFetcher(generateFakeMatrix(), new FakeApiClient(), 32);

    var changelog_entry = {
        id: 2,
        index: 2,
        is_scheduling: true,
        room_name: "room-2",
        timeslots: [ "3" ],
    };

    var unschedule_changelog_entry = {
        timeslots: [],
        room_name: "",
        is_scheduling: true,
        id: 1,
        index: 3,
    };

    var changelog = {
        changelog: [changelog_entry, unschedule_changelog_entry]
    };

    it("should set the last_applied_index", function(){
        expect(c.last_applied_index).toEqual(32);
    });

    describe("getChanges", function(){
        it("calls the API client", function(){
            spyOn(c.api_client, "get_change_log");
            c.getChanges();

            expect(c.api_client.get_change_log).toHaveBeenCalled();

            args = c.api_client.get_change_log.argsForCall[0];
            expect(args[0]).toEqual(c.last_applied_index);
        });
    });

    describe("pollForChanges", function(){
        it("sets an interval", function(){
            spyOn(window, "setInterval");
            c.pollForChanges(1234567);

            expect(window.setInterval).toHaveBeenCalled();
            args = window.setInterval.argsForCall[0];
            expect(args[1]).toEqual(1234567);
        });
    });

    describe("applyChangeLog", function(){
        it("schedules the classes locally", function(){
            spyOn(c.matrix.sections, "scheduleSectionLocal");
            c.applyChangeLog(changelog);
            expect(c.matrix.sections.scheduleSectionLocal).toHaveBeenCalled();

            var args = c.matrix.sections.scheduleSectionLocal.argsForCall[0];
            var s = c.matrix.sections.getById(2);
            expect(args[0]).toEqual(s);
            expect(args[1]).toEqual("room-2");
            expect(args[2]).toEqual(["3"]);
        });

        it("unschedules the classes locally", function(){
            spyOn(c.matrix.sections, "unscheduleSectionLocal");
            c.applyChangeLog(changelog);
            expect(c.matrix.sections.unscheduleSectionLocal).toHaveBeenCalled();

            var args = c.matrix.sections.unscheduleSectionLocal.argsForCall[0];
            var s1 = c.matrix.sections.getById(1);
            expect(args[0]).toEqual(s1);
        });

        it("updates the last fetched number", function(){
            c.applyChangeLog(changelog);
            expect(c.last_applied_index).toEqual(3);
        });

        describe("when the server commands a reload", function(){
            var reload_response = {
                other: [{ command: "reload", earliest_index: 99, latest_index: 105, time: 1234567890 }]
            };

            afterEach(function(){
                $j("#changelog-reload-notice").remove();
            });

            it("invokes showReloadNotification", function(){
                spyOn(c, "showReloadNotification");
                c.applyChangeLog(reload_response);
                expect(c.showReloadNotification).toHaveBeenCalled();
            });

            it("does not process changelog entries on reload", function(){
                spyOn(c.matrix.sections, "scheduleSectionLocal");
                spyOn(c.matrix.sections, "unscheduleSectionLocal");
                c.applyChangeLog(reload_response);
                expect(c.matrix.sections.scheduleSectionLocal).not.toHaveBeenCalled();
                expect(c.matrix.sections.unscheduleSectionLocal).not.toHaveBeenCalled();
            });

            it("does not throw when changelog key is missing", function(){
                expect(function(){
                    c.applyChangeLog({ other: [{ time: 1234567890 }] });
                }).not.toThrow();
            });

            it("stops polling when reload is requested", function(){
                spyOn(window, "clearInterval");
                c.pollInterval = 4242;
                c.applyChangeLog(reload_response);
                expect(window.clearInterval).toHaveBeenCalledWith(4242);
                expect(c.pollInterval).toBeNull();
            });

            it("only shows the notification banner once", function(){
                c.showReloadNotification();
                c.showReloadNotification();
                expect($j("#changelog-reload-notice").length).toEqual(1);
            });
        });
    });
});

describe("ChangelogFetcher's effect on what is selected", function() {
    var fetcher, matrix, sections, moderators, section, moderator;

    var scheduling = function(id, room, timeslots) {
        return { id: id, is_scheduling: true, is_moderator: false, room_name: room, timeslots: timeslots };
    };
    var moderating = function(id, assigned) {
        return { id: id, is_scheduling: false, is_moderator: true, moderator: 9, assigned: assigned };
    };
    var apply = function(changes) {
        $j.each(changes, function(i, change) {
            change.index = fetcher.last_applied_index + i + 1;
        });
        fetcher.applyChangeLog({ changelog: changes });
    };

    beforeEach(function() {
        section = { id: 1, moderators: [] };
        moderator = { id: 9 };
        sections = {
            selectedSection: section,
            savedAssignments: {},
            getById: function(id) { return id === 1 ? section : { id: id, moderators: [] }; },
        };
        $j.each(["scheduleSectionLocal", "unscheduleSectionLocal", "unselectSection", "setComment"], function(i, name) {
            sections[name] = jasmine.createSpy(name);
        });
        moderators = {
            getById: function() { return moderator; },
            selectModerator: jasmine.createSpy("selectModerator"),
            assignModeratorLocal: jasmine.createSpy("assignModeratorLocal"),
            unassignModeratorLocal: jasmine.createSpy("unassignModeratorLocal"),
        };
        matrix = {
            sections: sections,
            moderatorDirectory: moderators,
            hasCell: function() { return true; },
            hideAvailability: jasmine.createSpy("hideAvailability"),
            showAvailability: jasmine.createSpy("showAvailability"),
        };
        fetcher = new ChangelogFetcher(matrix, {});
    });

    it("only applies a section's last scheduling change", function() {
        apply([scheduling(1, "5", [3]), scheduling(2, "6", [3]), scheduling(1, "", []), scheduling(1, "7", [11])]);
        expect(sections.scheduleSectionLocal.argsForCall.map(function(args) {
            return [args[0].id, args[1], args[2]];
        })).toEqual([[2, 6, [3]], [1, 7, [11]]]);
        expect(sections.unscheduleSectionLocal).not.toHaveBeenCalled();
        expect(fetcher.last_applied_index).toEqual(4);
    });

    it("applies a section's scheduling, moderator and comment changes separately", function() {
        apply([scheduling(1, "5", [3]), moderating(1, true), { id: 1, comment: "a", locked: false }]);
        expect(sections.scheduleSectionLocal).toHaveBeenCalled();
        expect(moderators.assignModeratorLocal).toHaveBeenCalledWith(section, moderator);
        expect(sections.setComment).toHaveBeenCalledWith(section, "a", false, true);
    });

    it("leaves the selection alone when a moderator change has already been made", function() {
        section.moderators = [9];
        apply([moderating(1, false), moderating(1, true)]);
        expect(sections.unselectSection).not.toHaveBeenCalled();
        expect(moderators.selectModerator).not.toHaveBeenCalled();
        expect(moderators.assignModeratorLocal).not.toHaveBeenCalled();
        expect(moderators.unassignModeratorLocal).not.toHaveBeenCalled();
    });

    it("updates the selection's availability if anything changed", function() {
        apply([]);
        expect(matrix.showAvailability).not.toHaveBeenCalled();
        apply([scheduling(2, "5", [3])]);
        expect(matrix.hideAvailability).toHaveBeenCalled();
        expect(matrix.showAvailability).toHaveBeenCalled();
    });

    it("only unselects the section whose moderators changed", function() {
        apply([moderating(2, true)]);
        expect(sections.unselectSection).not.toHaveBeenCalled();
        apply([moderating(1, true)]);
        expect(sections.unselectSection).toHaveBeenCalled();
    });
});

describe("Staying in sync with other admins", function() {
    var fetcher, matrix, sections, moderators, api, cells, log;

    var schedule = function(id, room, timeslots) {
        log.push({ index: log.length + 1, id: id, is_scheduling: true, room_name: room, timeslots: timeslots });
    };
    var moderate = function(id, assigned) {
        log.push({ index: log.length + 1, id: id, is_moderator: true, moderator: 9, assigned: assigned });
    };
    var cell = function(room, timeslot) {
        return matrix.getCell(room, timeslot).section;
    };

    beforeEach(function() {
        spyOn($j.fn, "trigger");
        log = [];
        cells = {};
        api = {
            get_change_log: function(index, callback) {
                callback({ changelog: log.filter(function(change) { return change.index > index; }) });
            },
        };
        $j.each(["schedule_section", "unschedule_section", "swap_sections", "assign_moderator"], function(i, name) {
            api[name] = jasmine.createSpy(name);
        });
        var data = {};
        var assignments = {};
        $j.each([1, 2, 3], function(i, id) {
            data[id] = { id: id, teachers: [], moderators: [] };
            assignments[id] = { id: id, room_id: id, timeslots: [1] };
        });
        matrix = {
            timeslots: {
                get_by_id: function(id) { return { id: id, order: id }; },
                get_by_order: function(order) { return { id: order, order: order }; },
                get_timeslots_to_schedule_section: function(section, timeslot) { return [timeslot]; },
            },
            messagePanel: { addMessage: function() {} },
            sectionInfoPanel: { override: false, hide: function() {} },
            validateAssignment: function() { return { valid: true }; },
            hasCell: function(room) { return room < 10; },
            getCell: function(room, timeslot) {
                var key = room + "," + timeslot;
                cells[key] = cells[key] || {
                    section: null,
                    addSection: function(section) { this.section = section; },
                    removeSection: function() { this.section = null; },
                };
                return cells[key];
            },
            updateCells: function() {},
            unhighlightTimeslots: function() {},
            hideAvailability: function() {},
            showAvailability: function() {},
        };
        sections = matrix.sections = new Sections(data, {}, {}, {}, {}, assignments, api);
        sections.bindMatrix(matrix);
        moderators = matrix.moderatorDirectory = new ModeratorDirectory($j("<div/>"), {
            9: { id: 9, sections: [], first_name: "A", last_name: "B" },
        });
        moderators.bindMatrix(matrix);
        $j.each(data, function(id, section) {
            matrix.getCell(section.id, 1).section = section;
        });
        fetcher = new ChangelogFetcher(matrix, api);
        matrix.scheduler = { changelogFetcher: fetcher };
        fetcher.getChanges();
    });

    afterEach(function() {
        $j("#changelog-reload-notice").remove();
    });

    it("keeps another admin's move when this browser's move is rejected", function() {
        sections.scheduleSection(sections.getById(1), 4, 1);
        schedule(1, "5", [1]);
        api.schedule_section.mostRecentCall.args[5]("rejected");
        expect(sections.scheduleAssignments[1].room_id).toEqual(5);
        expect(cell(5, 1)).toBe(sections.getById(1));
        expect(cell(1, 1)).toBe(null);
    });

    it("keeps a new move made while a rejected one is being undone", function() {
        var respond;
        spyOn(api, "get_change_log").andCallFake(function(index, callback) {
            respond = callback;
        });
        sections.scheduleSection(sections.getById(1), 4, 1);
        api.schedule_section.mostRecentCall.args[5]("rejected");
        sections.scheduleSection(sections.getById(1), 5, 1);
        respond({ changelog: [] });
        expect(sections.scheduleAssignments[1].room_id).toEqual(5);
        api.schedule_section.mostRecentCall.args[5]("rejected");
        respond({ changelog: [] });
        expect(sections.scheduleAssignments[1].room_id).toEqual(1);
    });

    it("keeps a new move that was already sent when the previous one is rejected", function() {
        sections.scheduleSection(sections.getById(1), 4, 1);
        sections.scheduleSection(sections.getById(1), 5, 1);
        api.schedule_section.calls[0].args[5]("rejected");
        expect(sections.scheduleAssignments[1].room_id).toEqual(5);
        api.schedule_section.calls[1].args[5]("rejected");
        expect(sections.scheduleAssignments[1].room_id).toEqual(1);
    });

    it("puts the sections back when a swap is rejected", function() {
        sections.swapSections(sections.getById(1), sections.getById(2));
        expect(cell(1, 1)).toBe(sections.getById(2));
        api.swap_sections.mostRecentCall.args[4]("rejected");
        expect(cell(1, 1)).toBe(sections.getById(1));
        expect(cell(2, 1)).toBe(sections.getById(2));
    });

    it("ignores a response that arrives after a more recent one", function() {
        var callbacks = [];
        spyOn(api, "get_change_log").andCallFake(function(index, callback) {
            var changes = log.slice();
            callbacks.push(function() { callback({ changelog: changes }); });
        });
        schedule(1, "4", [1]);
        fetcher.getChanges();
        schedule(1, "5", [1]);
        fetcher.getChanges();
        callbacks[1]();
        callbacks[0]();
        expect(sections.scheduleAssignments[1].room_id).toEqual(5);
        expect(fetcher.last_applied_index).toEqual(2);
    });

    it("shows a section again once another one leaves its cell", function() {
        sections.scheduleSectionLocal(sections.getById(1), 2, [1]);
        sections.scheduleSectionLocal(sections.getById(1), 4, [1]);
        expect(cell(2, 1)).toBe(sections.getById(2));
    });

    it("updates the selected section's availability after putting another one back", function() {
        sections.scheduleSection(sections.getById(1), 4, 1);
        spyOn(matrix, "showAvailability").andCallFake(function() {
            expect(sections.scheduleAssignments[1].room_id).toEqual(1);
        });
        api.schedule_section.mostRecentCall.args[5]("rejected");
        expect(matrix.showAvailability).toHaveBeenCalled();
    });

    it("applies a moderator change once it's confirmed, even if another moderator is selected", function() {
        moderators.selectedModerator = moderators.getById(9);
        moderators.assignModerator(sections.getById(1));
        moderators.selectedModerator = { id: 8 };
        moderate(1, true);
        api.assign_moderator.mostRecentCall.args[3]();
        expect(sections.getById(1).moderators).toEqual([9]);
        expect(moderators.selectedModerator.id).toEqual(8);
    });

    it("keeps another admin's later moderator change", function() {
        moderators.selectedModerator = moderators.getById(9);
        moderators.assignModerator(sections.getById(1));
        moderate(1, true);
        moderate(1, false);
        fetcher.getChanges();
        api.assign_moderator.mostRecentCall.args[3]();
        expect(sections.getById(1).moderators).toEqual([]);
    });

    it("skips a change it can't show, and asks for a reload", function() {
        schedule(99, "5", [1]);
        schedule(1, "6", [1]);
        fetcher.getChanges();
        expect(sections.scheduleAssignments[1].room_id).toEqual(6);
        expect($j("#changelog-reload-notice").length).toEqual(1);
    });

    it("asks for a reload if a section is moved to a new room", function() {
        schedule(1, "10", [1]);
        fetcher.getChanges();
        expect($j("#changelog-reload-notice").length).toEqual(1);
    });

    it("doesn't ask for a reload if a section was deleted", function() {
        fetcher = new ChangelogFetcher(matrix, api);
        schedule(99, "5", [1]);
        fetcher.getChanges();
        schedule(99, "", []);
        fetcher.getChanges();
        expect(fetcher.last_applied_index).toEqual(2);
        expect($j("#changelog-reload-notice").length).toEqual(0);
    });
});
