
// The class description popup lives in the page as #class-desc-modal
var class_desc_opener = null;
function class_desc_modal(){
    var el = document.getElementById('class-desc-modal');
    if (!bootstrap.Modal.getInstance(el)) {
        // show() doesn't restore focus on close, so return it to the "More info" link
        el.addEventListener('hidden.bs.modal', function(){
            if (class_desc_opener && document.contains(class_desc_opener)) { class_desc_opener.focus(); }
        });
    }
    return bootstrap.Modal.getOrCreateInstance(el);
}

// Dictionary to keep track of classes' extra info as and when we load them
var class_info = {};
// Initial popup that tells the user we're loading the class data
loading_class_desc = function(){
    class_desc_opener = document.activeElement;
    $j('#class-desc-modal-title').text('Loading');
    $j('#class-desc-modal .modal-body').html('Loading class info...');
    class_desc_modal().show();
};


// Function to fill the class description popup
fill_class_desc = function(class_id){
    var parent_class_id = sections[class_id].parent_class;
    extra_info = class_info[parent_class_id];
    $j('#class-desc-modal-title').text(sections[class_id].emailcode + ": " + extra_info.title);
    var $body = $j('#class-desc-modal .modal-body').empty();
    $body.append("<p><b>Category:</b> " + extra_info.category + "</p>");
    //$body.append("<p>Difficulty: " + extra_info.difficulty + "</p>");
    $body.append("<p><b>Description:</b> " + extra_info.class_info + "</p>");
};


// Called to open a class description
open_class_desc = function(class_id){
    // Display a loading popup while we wait
    loading_class_desc();

    // Get the class info if we don't have it already
    var parent_class_id = sections[class_id].parent_class;
    if (!class_info[parent_class_id]){
	json_get('class_info', {'class_id': parent_class_id}, function(data){
		// Once we get the class data, store it for later, then go
		// fill the popup
		class_info[parent_class_id] = data.classes[parent_class_id];
		fill_class_desc(class_id);
	    });
    }
    else{
	// If we already have the data, go fill the popup
	fill_class_desc(class_id);
    }
};

