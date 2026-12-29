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
                c.showReloadNotification();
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
            change.index = i + 1;
        });
        fetcher.applyChangeLog({ changelog: changes });
    };

    beforeEach(function() {
        spyOn($j, "getJSON");
        section = { id: 1, moderators: [] };
        moderator = { id: 9 };
        sections = {
            selectedSection: section,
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
