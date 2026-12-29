/**
 * The object that initializes and renders all the pieces of the scheduler
 * Has Timeslots, Sections, MessagePanel, SectionInfoPanel, SectionCommentDialog,
 * Matrix, Directory, and ChangelogFetcher (and possibly ModeratorDirectory)
 *
 * @param data: The data fetched from the server
 * @param directoryEl: The jquery element that will become the directory
 * @param matrixEl: The jquery element that will become the matrix
 * @param messageEl: The jquery element that will become the message panel
 * @param sectionInfoEl: The jquery element that will become the section info panel
 * @param last_applied_index: The place in the changelog the scheduler is currently at.
 * @param update_interval: The interval in milliseconds between changelog fetches.
 */
function Scheduler(
    data,
    directoryEl,
    moderatorEl,
    matrixEl,
    messageEl,
    sectionInfoEl,
    sectionDialogEl,
    update_interval
) {
    /**
     * Initialize the scheduler
     * Set up all the data, objects, handlers, and keyboard shortcuts
     */
    this.init = function() {
        // Populate data with resources
        $j.each(data.rooms, function(index, room) {
            room.resources = [];
            room.resource_lines = [];
            $j.each(room.associated_resources, function(index, resource) {
                var resource_type = data.resource_types[resource.res_type_id];
                room.resources.push({
                    'resource_type': resource_type,
                    'value': resource.value,
                });
                var desc = resource_type.name;
                if(resource.value) {
                    desc += ': ' + resource.value;
                }
                room.resource_lines.push(desc);
            });
        });

        $j.each(data.sections, function(index, section) {
            requests = section.resource_requests[section.id];
            if(requests) {
                $j.each(requests, function(index, resource_array) {
                    resource_array[0] = data.resource_types[resource_array[0]];
                });
            } else {
                section.resource_requests = {};
                section.resource_requests[section.id] = [];
            }


        });

        this.lunch_timeslots = data.lunch_timeslots;
        this.timeslots = new Timeslots(data.timeslots, this.lunch_timeslots);

        this.rooms = data.rooms;

        this.sections = new Sections(data.sections,
                                     data.section_details,
                                     data.categories,
                                     data.teachers,
                                     data.moderators,
                                     data.schedule_assignments,
                                     new ApiClient());

        if(has_moderator_module === "True"){
            this.moderatorDirectory = new ModeratorDirectory(moderatorEl,
                                                             data.moderators);
        } else {
            this.moderatorDirectory = null;
        }

        this.messagePanel = new MessagePanel(messageEl,
                                             "<i>Welcome to the Ajax Scheduler!</i><br><br>" +
                                             "<strong>Delete</strong>: unschedule the selected section<br>" +
                                             "<strong>Ctrl/Cmd + Click</strong>: swap the clicked section with the selected section<br>" +
                                             "<strong>Recurring mode</strong>: select explicit timeslots, then click \"Save recurring timeslots\"<br>" +
                                             "<strong>Escape</strong>: unselect the selected section" + (has_moderator_module === "True" ? "/moderator": "") + "<br>" +
                                             "<strong>F1</strong>: open the 'Classes' tab<br>" +
                                             "<strong>F2</strong>: open the 'Room Filters' tab<br>" +
                                             "<strong>F3</strong>: open the 'Checks' tab<br>" +
                                             (has_moderator_module === "True" ? "<strong>F4</strong>: open the 'Moderators' tab<br>": "") +
                                             "<strong>/</strong>: Search for a class");
        this.sectionCommentDialog = new SectionCommentDialog(sectionDialogEl, this.sections);
        this.sectionInfoPanel = new SectionInfoPanel(sectionInfoEl,
                                                     this.sections,
                                                     this.messagePanel,
                                                     this.sectionCommentDialog)

        this.matrix = new Matrix(
            this.timeslots,
            this.rooms,
            data.categories,
            this.sections,
            matrixEl,
            this.messagePanel,
            this.sectionInfoPanel,
            this.moderatorDirectory
        );

        this.matrix.bindScheduler(this);

        this.directory = new Directory(this.sections,
                                       directoryEl,
                                       data.schedule_assignments,
                                       this.matrix);

        this.changelogFetcher = new ChangelogFetcher(
            this.matrix,
            new ApiClient()
        );

        // Set up keyboard shortcuts
        // Delete and '/' edit text, so they aren't shortcuts while typing in a form field
        var isTyping = function(evt) {
            return $j(evt.target).is("input, textarea, select, [contenteditable]");
        };
        $j("body").on("keydown", function(evt) {
            // console.log(evt);
            if(evt.key === 'Delete') { // delete is pressed: unschedule the selected section
                if(!isTyping(evt) && this.sections.selectedSection) {
                    this.sections.unscheduleSection(this.sections.selectedSection);
                }
            } else if(evt.key === 'Escape') { // escape is pressed: unselect the currently selected section and/or moderator
                this.sections.unselectSection()
                if(has_moderator_module === "True") this.moderatorDirectory.unselectModerator()
            } else if(evt.key === 'F1') { // F1 is pressed: open the first tab (class directory)
                evt.preventDefault();
                $j("#side-panel").tabs({active: 0});
            } else if(evt.key === 'F2') { // F2 is pressed: open the second tab (room filters)
                evt.preventDefault();
                $j("#side-panel").tabs({active: 1});
            } else if(evt.key === 'F3') { // F3 is pressed: open the third tab (scheduling checks)
                evt.preventDefault();
                $j("#side-panel").tabs({active: 2});
            } else if(evt.key === 'F4') { // F4 is pressed: open the fourth tab (moderator directory)
                evt.preventDefault();
                $j("#side-panel").tabs({active: 3});
            }
        }.bind(this));

        $j('body').on("keyup", function(evt) {
            if(evt.key === '/' && !isTyping(evt)) { // '/' is pressed: open the class directory and focus on the search box
                $j("#side-panel").tabs({active: 0});
                $j("#class-search-text").trigger("focus");
            }
        });

        // set up handler for selecting moderators
        $j("body").on("click", "td.moderator-cell", function(evt, ui) {
            var moderatorCell = $j(evt.currentTarget).data("moderatorCell");
            this.moderatorDirectory.selectModerator(moderatorCell.moderator);
        }.bind(this));

        // prevent above handler if clicking a link within a moderator cell
        $j("body").on("click", "td.moderator-cell > a", function(evt){
            evt.stopPropagation();
        });

        // set up handler for selecting moderators from section info panel
        $j("body").on("click", "a.moderator-link", function(evt, ui) {
            var modID = $j(evt.currentTarget).data("moderator");
            this.moderatorDirectory.selectModerator(this.moderatorDirectory.moderators[modID]);
        }.bind(this));

        // set up handlers for selecting/scheduling classes and assigning/unassigning moderators
        $j("body").on("click", "td.matrix-cell > a", function(evt, ui) {
            var cell = $j(evt.currentTarget.parentElement).data("cell");
            if((evt.ctrlKey || evt.metaKey) && this.sections.selectedSection){
                // attempt to swap the previously selected section with the section in the newly clicked cell
                this.sections.swapSections(this.sections.selectedSection, cell.section);
            } else if((evt.ctrlKey || evt.metaKey) && has_moderator_module === "True" && this.moderatorDirectory.selectedModerator) {
                if(this.moderatorDirectory.selectedModerator.sections.includes(cell.section.id)) {
                    this.moderatorDirectory.unassignModerator(cell.section);
                } else {
                    this.moderatorDirectory.assignModerator(cell.section);
                }
            } else {
                this.sections.selectSection(cell.section);
            }
        }.bind(this));

        $j("body").on("click", "td.teacher-available-cell", function(evt, ui) {
            var cell = $j(evt.currentTarget).data("cell");
            if(this.sections.selectedSection) {
                if (this.sections.recurringSelectionMode) {
                    this.sections.toggleRecurringTimeslot(this.sections.selectedSection, cell.room_id, cell.timeslot_id);
                } else {
                    this.sections.scheduleSection(this.sections.selectedSection,
                                                  cell.room_id, cell.timeslot_id);
                }
            }
        }.bind(this));

        $j("body").on("click", "td.disabled-cell", function(evt, ui) {
            this.sections.unselectSection();
        }.bind(this));

        // set up handlers to schedule and unschedule ghost sections while hovering over empty cells
        $j("body").on("mouseenter", "td.teacher-available-cell", function(evt, ui) {
            if(this.sections.selectedSection){
                var cell = $j(evt.currentTarget).data("cell");
                this.sections.scheduleAsGhost(cell.room_id, cell.timeslot_id);
            }
        }.bind(this));

        // any cell, as the one with the ghost may have become unavailable while hovering
        $j("body").on("mouseleave click", "td.matrix-cell", function(evt, ui) {
            this.sections.unscheduleAsGhost();
        }.bind(this));

        // set up handler from print button
        $j("body").on("click", "#print_button", function(evt, ui) {
            printJS({
                printable: "matrix-div",
                type: 'html',
                css: ["/media/styles/scheduling.css", "/media/scripts/ajaxschedulingmodule/lib/fixed_table_rc.css", "https://ajax.aspnetcdn.com/ajax/jquery.ui/" + jqueryui_version + "/themes/base/jquery-ui.css"],
                targetStyles: ['*'],
                maxWidth: 5000,
                ignoreElements: ['print_button', 'legend_button']
            });
        });

        // set up handler for legend button
        $j("body").on("click", "#legend_button", function(evt, ui) {
            $j("#legend").toggle();
            if ($j("#legend_button").html() == "Show Legend") {
                $j("#legend_button").html("Hide Legend");
            } else {
                $j("#legend_button").html("Show Legend");
            }
        });
        $j("body").on("click", "#legend", function(evt, ui) {
            $j("#legend").hide();
            $j("#legend_button").html("Show Legend");
        });
    };

    this.init();

    // Render all the objects on the page
    this.render = function(){
        this.directory.render();
        if(has_moderator_module === "True") this.moderatorDirectory.render();
        this.matrix.render();
        this.changelogFetcher.pollForChanges(update_interval);
    };
};
