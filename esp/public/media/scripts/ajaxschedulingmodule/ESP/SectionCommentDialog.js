/**
 * Dialog box to set the comment for class.
 *
 * @param el: The element to use for dialog
 * @param sections: The sections object of the scheduler
 */
function SectionCommentDialog(el, sections) {
    this.el = el;
    this.dialog = el.dialog({
        autoOpen: false,
        title: "Set Comment",
        height: 200,
        width: 450,
        modal: true,
        buttons: {
            "Set Comment": function() {
                this.doSetComment();
            }.bind(this),
            Cancel: function() {
                this.dialog.dialog("close");
            }.bind(this),
        },
        close: function() {
            // End this editing session so a late save response can't close a newer one
            this.sessionId++;
            this.setSaving(false);
            this.el.find('form')[0].reset();
        }.bind(this),
    });
    //  Enter in the comment field submits the form; save instead of reloading.
    el.find('form').on("submit", function(evt) {
        evt.preventDefault();
        this.doSetComment();
    }.bind(this));
    this.sections = sections;
    this.sessionId = 0;
    this.saving = false;
    this.saveButton = this.dialog.dialog("widget").find(".ui-dialog-buttonpane button").filter(function() {
        return $j(this).text() === "Set Comment";
    });

    /**
     * Mark whether a save is in flight, and show it on the save button.
     */
    this.setSaving = function(saving) {
        this.saving = saving;
        this.saveButton.button("option", {
            label: saving ? "Saving\u2026" : "Set Comment",
            disabled: saving,
        });
    }.bind(this);

    /**
     * Show the dialog for the given section.
     */
    this.show = function(section) {
        this.sessionId++;
        this.setSaving(false);
        this.el.data('section', section.id);
        this.el.find('#commentDialog-comment').val(section.schedulingComment);
        if(section.schedulingLocked) {
            this.el.find('#commentDialog-lock').prop("checked", true);
        }
        this.dialog.dialog("open");
    }.bind(this);

    this.doSetComment = function() {
        if (this.saving) {
            return false;
        }
        var comment = this.el.find('#commentDialog-comment').val();
        var commentLen = Array.from(comment).length;
        if (commentLen > 256) {
            alert("Comment must be 256 characters or fewer (currently " + commentLen + ").");
            return false;
        }
        var section = this.sections.sections_data[this.el.data('section')];
        var locked = this.el.find('#commentDialog-lock').prop("checked");
        var session = this.sessionId;
        this.setSaving(true);
        this.sections.setComment(section,
                                 comment,
                                 locked,
                                 false,
                                 function() {
                                     if (session !== this.sessionId) {
                                         return;
                                     }
                                     // Keep edits typed while the save was pending
                                     if (this.el.find('#commentDialog-comment').val() !== comment ||
                                         this.el.find('#commentDialog-lock').prop("checked") !== locked) {
                                         this.setSaving(false);
                                         return;
                                     }
                                     this.dialog.dialog("close");
                                 }.bind(this),
                                 function() {
                                     // Keep the dialog open so the user's draft is preserved
                                     if (session === this.sessionId) {
                                         this.setSaving(false);
                                     }
                                 }.bind(this));
        return true;
    }.bind(this);
}
