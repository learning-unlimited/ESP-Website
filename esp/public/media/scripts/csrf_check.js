var CSRF_ALERT_MESSAGE = 'It appears your session has become disconnected. Please make sure cookies are enabled and try again.';
var csrfAlertOpener = null;

//  Build the modal on first use; pages without Bootstrap (onsite webapps,
//  Django admin) fall back to a plain alert.
function showCsrfAlert()
{
    //  Bootstrap can't stack modals; modal-open lasts until any closing one finishes.
    if (!window.bootstrap ||
        ($j('body').hasClass('modal-open') &&
         !$j('#csrf-alert-modal').hasClass('show')))
    {
        alert(CSRF_ALERT_MESSAGE);
        return;
    }
    var el = document.getElementById('csrf-alert-modal');
    if (!el)
    {
        var $modal = $j('<div class="modal fade" id="csrf-alert-modal" tabindex="-1" aria-labelledby="csrf-alert-modal-title" aria-hidden="true">' +
            '<div class="modal-dialog"><div class="modal-content">' +
            '<div class="modal-header">' +
            '<h5 class="modal-title" id="csrf-alert-modal-title">Oops!</h5>' +
            '<button type="button" class="btn-close" data-bs-dismiss="modal" aria-label="Close"></button>' +
            '</div>' +
            '<div class="modal-body"></div>' +
            '<div class="modal-footer"><button type="button" class="btn btn-primary" data-bs-dismiss="modal">OK</button></div>' +
            '</div></div></div>');
        $modal.find('.modal-body').text(CSRF_ALERT_MESSAGE);
        el = $modal.appendTo('body')[0];
        //  show() doesn't restore focus on close, so return it to the opener.
        el.addEventListener('hidden.bs.modal', function() {
            if (csrfAlertOpener && document.contains(csrfAlertOpener)) { csrfAlertOpener.focus(); }
        });
    }
    if (!el.classList.contains('show')) { csrfAlertOpener = document.activeElement; }
    bootstrap.Modal.getOrCreateInstance(el).show();
}

function strip_tags(str)
{
    return str.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt");
}

var check_csrf_cookie = function(form)
{
    //console.log("CSRF check!");
    //If the form is null, return false
    if (!form) return false;

    //Check if the form is external
    var hostname = new RegExp(location.host);
    var prefix = new RegExp("[A-Za-z-].*://");
    if (prefix.test(form.action) && !hostname.test(form.action))
    {
        //Delete the csrfmiddlewaretoken if it has it
        $j(form).find("input[name=csrfmiddlewaretoken]").remove();
        return true;
    }

    //Refresh the csrf token if needed
    refresh_csrf_cookie();

    //If this form is missing the csrfmiddlewaretoken, add it
    if (!form.csrfmiddlewaretoken)
    {
        //  console.log('Missing csrfmiddlewaretoken, adding');
        $j(form).append(csrf_token_string());
    }

    //Check it
    var csrf_token = $j(form.csrfmiddlewaretoken).val();
    //  console.log(csrf_token);
    csrf_cookie = $j.cookie("esp_csrftoken");
    if (csrf_cookie == null)
    {
        showCsrfAlert();
        return false;
    }

    if (csrf_cookie != $j(form.csrfmiddlewaretoken).val())
    {
        //  console.log('Not matching. csrf_cookie: ' + csrf_cookie + ', csrfmiddlewaretoken: ' + csrf_token);
    }
    return true;
}
