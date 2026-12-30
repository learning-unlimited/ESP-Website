//  Behavior for the inline student schedule fragment.
//
//  The schedule fragment is re-rendered by the ajax_schedule view, which is
//  invoked by name in ajax_tools.js.

//  Attach the removal confirmation dialogs to the remove links currently in the
//  document.  The dialogs live inside the schedule fragment, so this has to be
//  re-run every time the fragment is replaced.
//  Keep this in sync with the equivalent inline script in
//  templates/users/student_schedule.html, which does the same thing for the
//  server-rendered copy of this schedule.
function setup_remove_confirmation()
{
    //  A replaced fragment can drop an open modal but leave its backdrop.
    if (!$j(".modal.show").length) {
        $j(".modal-backdrop").remove();
        $j("body").removeClass("modal-open").css({overflow: "", paddingRight: ""});
    }

    //  When clicking any remove link, handle the event here rather than immediately removing the class.
    //  Display a warning modal, and give the user an option to confirm the removal or cancel it.
    $j("a.remove").click(function(eventObject) {
        //  The hyperlink click is always cancelled at first.
        //  If the user confirms the removal,
        //  the clearslot link is followed, and the class is removed.
        eventObject.preventDefault();
        var $a_remove_tag = $j(this);
        var cls_code = $j(this).attr("data-sec-code");
        //  "enrolled" for enrolled classes, "applied" for non-enrolled classes
        var remove_type = $j(this).attr("data-remove-type");
        var $modal = $j("#" + remove_type + "-remove-confirm");
        $modal.find(".modal-title").text("Remove class " + cls_code + "?");
        $modal.find(".remove-confirm-action").off("click").on("click", function() {
            bootstrap.Modal.getOrCreateInstance($modal[0]).hide();
            window.location.replace($a_remove_tag.attr("href"));
        });
        //  show() doesn't restore focus on close, so return it to the remove link.
        $modal[0].addEventListener("hidden.bs.modal", function() {
            if (document.contains($a_remove_tag[0])) { $a_remove_tag.trigger("focus"); }
        }, {once: true});
        bootstrap.Modal.getOrCreateInstance($modal[0]).show();
    });
}

//  Applied after the ajax_schedule view replaces the schedule markup.
//  options.reg_open:     whether student registration is currently open
//  options.onsite_local: whether this is an onsite session, in which
//                        case the removal confirmation dialogs are skipped
function apply_student_schedule(options)
{
    options = options || {};

    //  Show or hide the catalog's "add class" buttons to match whether
    //  registration is open.
    $j(".addbutton").css({visibility: options.reg_open ? "visible" : "hidden"});

    if (!options.onsite_local)
    {
        $j(setup_remove_confirmation);
    }
}

//  Only registered when this page also loaded the Ajax tools
if (typeof register_handler === "function")
{
    register_handler("student_schedule", apply_student_schedule);
}
