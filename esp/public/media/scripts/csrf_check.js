var CSRF_ALERT_MESSAGE = 'It appears your session has become disconnected. Please make sure cookies are enabled and try again.';

//  Show the "session disconnected" warning.  The modal is built here on first
//  use so every page that loads Bootstrap gets it without its own copy of the
//  markup; pages built on their own skeletons without Bootstrap (the onsite
//  webapps and the Django admin) fall back to a plain alert.
function showCsrfAlert()
{
    if (!window.bootstrap)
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
    }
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
