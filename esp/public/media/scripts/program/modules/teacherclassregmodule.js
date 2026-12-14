// Draft saves and discards are not class submissions, so they skip the
// grade-range confirmation. Set by those buttons, consumed on the next submit.
var skip_grade_range_check = false;

// Those buttons also opt out of the site-wide double-submit guard, so they
// carry their own: a second click must not create a second draft.
var draft_action_submitted = false;

function start_draft_action(confirm_message)
{
    if (draft_action_submitted)
    {
        return false;
    }
    if (confirm_message && !confirm(confirm_message))
    {
        return false;
    }
    draft_action_submitted = true;
    skip_grade_range_check = true;
    return true;
}

function check_grade_range(form)
{
    if (skip_grade_range_check)
    {
        skip_grade_range_check = false;
        return true;
    }
    console.log("Checking!");
    var grade_max = $j(form).find('#id_grade_max').val();
    var grade_min = $j(form).find('#id_grade_min').val();
    if (grade_max - grade_min >= 4)
    {
        return confirm("Are you sure you want your class to have grade range "+grade_min+"-"+grade_max+"? \
Managing a class with grade range "+grade_min+"-"+grade_max+" can be more difficult due to the \
difference in maturity levels between middle and high school students. \
Click OK if you are sure this is what you want, or click Cancel to go back \
and change the grade range.");
    }
    else
    {
        return true;
    }
}

// Only the class edit page provides these; this script is also used on the co-teacher pages
var sectionNumsEl = document.getElementById('section-numbers-per-duration');
var sectionNums = sectionNumsEl ? JSON.parse(sectionNumsEl.textContent) : {};

function updateMaxSections(){
	var num_sections_cur = $j("#id_num_sections");
	var maxSections = sectionNums[$j("#id_duration").val()];

	num_sections_cur.empty();

	for (let i = 0; i <= maxSections; i++) {
		if (i == 0){
			num_sections_cur.append('<option value= > </option>');
		}
		else {
			num_sections_cur.append('<option value='+ i +' >' + String(i) + '</option>');
		}
	}
}

$j(function(){
	var duration = $j("#id_duration");
	duration.on("change", function(){
		updateMaxSections();
	})
});


function setup_autocomplete()
{
    $j("#teacher_name").autocomplete({
	source: function(request, response) {
            $j.ajax({
		url: "/teach/"+base_url+"/teacherlookup/",
		dataType: "json",
		data: {name: request.term},
		success: function(data) {
		    var output = $j.map(data, function(item) {
			return {
			    label: item.name + " (" + item.username + ")",
			    value: item.name,
			    id: item.id
			};
		    });
		    response(output);
		}
	    });
	},
	select: function(event, ui) {
	    $j("#teacher_id").val(ui.item.id);
	}
    });

    $j("[name=moderator_name]").autocomplete({
	source: function(request, response) {
            $j.ajax({
		url: "/teach/"+base_url+"/moderatorlookup/",
		dataType: "json",
		data: {name: request.term},
		success: function(data) {
		    var output = $j.map(data, function(item) {
			return {
			    label: item.name + " (" + item.username + ")",
			    value: item.name,
			    id: item.id
			};
		    });
		    response(output);
		}
	    });
	},
	select: function(event, ui) {
	    $j("#moderator_id_" + $j(this).data("secid")).val(ui.item.id);
	}
    });
}
