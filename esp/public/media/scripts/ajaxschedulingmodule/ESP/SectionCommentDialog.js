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
            this.el.find('form')[0].reset();
        }.bind(this),
    });
    //  Enter in the comment field submits the form; save instead of reloading.
    el.find('form').on("submit", function(evt) {
        evt.preventDefault();
        this.doSetComment();
    }.bind(this));
    this.sections = sections;

    /**
     * Show the dialog for the given section.
     */
    this.show = function(section) {
        this.el.data('section', section.id);
        this.el.find('#commentDialog-comment').val(section.schedulingComment);
        if(section.schedulingLocked) {
            this.el.find('#commentDialog-lock').prop("checked", true);
        }
        this.dialog.dialog("open");
    }.bind(this);

    this.doSetComment = function() {
        var comment = this.el.find('#commentDialog-comment').val();
        var commentLen = Array.from(comment).length;
        if (commentLen > 256) {
            alert("Comment must be 256 characters or fewer (currently " + commentLen + ").");
            return false;
        }
        var section = this.sections.sections_data[this.el.data('section')];
        this.sections.setComment(section,
                                 comment,
                                 this.el.find('#commentDialog-lock').prop("checked"),
                                 false,
                                 function() {
                                     this.dialog.dialog("close");
                                 }.bind(this),
                                 function() {
                                     // Keep the dialog open so the user's draft is preserved
                                 });
        return true;
    }.bind(this);
}
