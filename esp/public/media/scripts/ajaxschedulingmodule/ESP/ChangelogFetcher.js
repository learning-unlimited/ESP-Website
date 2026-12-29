/**
 * Interacts with the server's changelog to keep the scheduler in-sync with other browsers.
 *
 * @param matrix: The matrix to apply the changes to
 * @param api_client: An API client which can interact with the server
 *
 */
function ChangelogFetcher(matrix, api_client){
    this.api_client = api_client;
    this.matrix = matrix;

    // The index of the last change in the changelog that was applied
    this.last_applied_index = 0;
    // The first fetch replays changes from before the page was loaded
    this.caught_up = false;

    /**
     * Poll for changes every interval milliseconds.
     *
     * @param interval: The time in milliseconds between polling the server
     */
    this.pollForChanges = function(interval){
        this.stopPolling();
        // run getChanges() immediately, then set up the recurring call
        this.getChanges();
        this.pollInterval = window.setInterval(function() {
            this.getChanges();
        }.bind(this), interval);
    };

    /**
     * Stop polling for changes
     */
    this.stopPolling = function(){
        if (this.pollInterval) {
            window.clearInterval(this.pollInterval);
            this.pollInterval = null;
        }
    };

    /**
     * Fetch the changelog from the server
     *
     * @param callback: A function to run once the changes are applied, or if fetching them fails
     */
    this.getChanges = function(callback = function() {}){
        this.api_client.get_change_log(
            this.last_applied_index,
            function(data) {
                this.applyChangeLog(data);
                callback();
            }.bind(this),
            function(msg) {
                console.log(msg);
                callback();
            }
        );
    };

    /**
     * Whether a change is about a section, moderator, room or timeslot that isn't on this page,
     * because it was added after the page was loaded or has been removed since the change.
     *
     * @param change: an entry of the changelog
     */
    this.isUnknown = function(change){
        if (!this.matrix.sections.getById(change.id)) {
            return true;
        }
        if (change.is_scheduling) {
            return change.timeslots.some(function(timeslot){
                return !this.matrix.hasCell(parseInt(change.room_name,10), timeslot);
            }.bind(this));
        }
        // There's no moderator directory if the program doesn't use moderators
        var moderators = this.matrix.moderatorDirectory;
        return change.is_moderator && !(moderators && moderators.getById(change.moderator));
    };

    /**
     * Apply the changes locally
     *
     * @param data: the data to apply to the matrix
     */
    this.applyChangeLog = function(data){
        // Check if server is commanding a reload (changelog was pruned)
        if (data.other) {
            for (var i = 0; i < data.other.length; i++) {
                if (data.other[i].command === "reload") {
                    $j("#loadingOverlay").remove();
                    this.stopPolling();
                    this.showReloadNotification();
                    return;
                }
            }
        }

        // Another fetch may have applied some of these already, if its response arrived first
        var changelog = (data.changelog || []).filter(function(change){
            return change.index > this.last_applied_index;
        }.bind(this));
        if (changelog.length > 0) {
            this.matrix.hideAvailability();
            // The log includes this browser's own changes, so only apply the last of each kind for a section:
            // replaying the earlier ones would undo and redo it
            var kind = function(change){
                return [change.id, !!change.is_scheduling, !!change.is_moderator, change.moderator].join();
            };
            var last = {};
            $j.each(changelog, function(i, change){
                last[kind(change)] = i;
            });
            $j.each(changelog, function(i, change){
                if (last[kind(change)] !== i) {
                    return;
                }
                this.last_applied_index = change.index;
                if (this.isUnknown(change)) {
                    // Reloading only helps if it was added since the page was loaded
                    if (this.caught_up && (change.is_scheduling ? change.timeslots.length > 0 : change.assigned)) {
                        this.showReloadNotification();
                    }
                    return;
                }
                var section = this.matrix.sections.getById(change.id);
                if (change.is_scheduling) {
                    this.matrix.sections.savedAssignments[section.id] = {
                        room_id: change.timeslots.length == 0 ? null : parseInt(change.room_name,10),
                        timeslots: change.timeslots,
                    };
                    if (change.timeslots.length == 0){
                        this.matrix.sections.unscheduleSectionLocal(section);
                    } else {
                        this.matrix.sections.scheduleSectionLocal(section, parseInt(change.room_name,10), change.timeslots);
                    }
                } else if (change.is_moderator) {
                    var moderator = this.matrix.moderatorDirectory.getById(change.moderator);
                    if (section.moderators.includes(moderator.id) !== change.assigned) {
                        if (this.matrix.sections.selectedSection === section) {
                            this.matrix.sections.unselectSection();
                        }
                        if (change.assigned) {
                            this.matrix.moderatorDirectory.assignModeratorLocal(section, moderator);
                        } else {
                            this.matrix.moderatorDirectory.unassignModeratorLocal(section, moderator);
                        }
                    }
                } else {
                    this.matrix.sections.setComment(section, change.comment, change.locked, true);
                }
            }.bind(this));
            this.matrix.showAvailability();
        }
        this.caught_up = true;

        $j("#loadingOverlay").remove();
    };

    /**
     * Show a notification banner when the schedule data is out of sync.
     * Lets the user decide when to reload.
     */
    this.showReloadNotification = function(){
        if ($j("#changelog-reload-notice").length > 0) {
            return;
        }

        var reloadLink = $j("<a>", {
            "class": "reload-link",
            href: "#",
            text: "Reload now"
        }).on("click", function(event) {
            event.preventDefault();
            window.location.reload();
        });

        var notice = $j("<div>", { id: "changelog-reload-notice" })
            .append(document.createTextNode("The schedule data is out of sync. "))
            .append(reloadLink);

        $j("body").prepend(notice);
    };
};
