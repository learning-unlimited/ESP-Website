function showColor() {
    $j('.color').each(function(i){
        $j(this).spectrum({
            type: "color",
            showInput: true,
            showInitial: true,
            showButtons: false,
            preferredFormat: "hex",
            palette: [palette_list],
            showPaletteOnly: true
        });
        // Create the "Reset Color" button.  Read data-default dynamically at
        // click time so the button reflects any Bootswatch-theme dropdown changes
        // that updated data-default after the picker was initialised.
        var resetButton = $j('<button class="reset-color" type="button" style="margin-left: 1.5px;">Reset Color</button>').on('click', function() {
            var $inp = $j(this).siblings("input");
            $inp.spectrum("set", $inp.data("default")); // Reset color to current default
            updateContrastWarnings();
        });
        // Create the "Remove" button
        var removeButton = $j('<button class="remove-color" type="button" style="margin-left: 5px;">Remove Variable</button>').on('click', function() {
            var input = $j(this).siblings("input");
            input.spectrum("destroy");
            $j(this).parents(".control-group").remove();
            $j("option[value=" + input.attr("name") + "]").show();
        });
        if ($j(this).siblings(".reset-color").length == 0) {
            $j(this).parent(".controls").append(resetButton);
        }
        var reg = new RegExp("optional", "i");
        if (reg.test($j(this).parents("[id^=adv_category]").children("h3").text()) && $j(this).siblings(".remove-color").length == 0) {
            $j(this).parent(".controls").append(removeButton);
        }
    });
}

function showBasePalette() {
    $j('#palette_base_div .palette').each(function(i){
        $j(this).spectrum({
            type: "color",
            showInput: true,
            allowEmpty: false,
            showPalette: false,
            showInitial: true,
            showButtons: true,
            preferredFormat: "hex",
            disabled: true
        });
    });
}

function showCustomPalette() {
    $j('#palette_custom_div .palette').each(function(i){
        $j(this).spectrum({
            type: "color",
            showInput: true,
            allowEmpty: false,
            showPalette: false,
            showInitial: true,
            showButtons: true,
            preferredFormat: "hex",
            cancelText: "Remove"
        });
    });
    var $active;
    $j("#palette_custom_div .sp-replacer").on('click', function(e) {
        $active = $j(e.target).closest(".sp-replacer").prev();
    });
    $j(".sp-container button.sp-cancel").on('click', function(e) {
        $active.spectrum("destroy");
        $active.remove();
    });
}

//  Contrast warnings: colour pairs the site draws together are checked against
//  the WCAG AA minimum for text (4.5:1).  They only warn; saving is never blocked.
var CONTRAST_MIN_RATIO = 4.5;

function colorField(name) {
    return $j('#theme_editor_accordion input.color[name="' + name + '"]');
}

//  "#abc" or "#aabbcc" as "#aabbcc"; null for anything else (e.g. an SCSS expression).
function normalizedHex(value) {
    var match = /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.exec($j.trim(String(value || '')));
    if (!match) {
        return null;
    }
    var hex = match[1].toLowerCase();
    return '#' + (hex.length === 3 ? hex.replace(/(.)/g, '$1$1') : hex);
}

//  Mirrors ThemeController._relative_luminance and _contrast_ratio.
function relativeLuminance(hex) {
    var channels = [1, 3, 5].map(function (i) {
        var c = parseInt(hex.substr(i, 2), 16) / 255;
        return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
    });
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2];
}

function contrastRatio(hex1, hex2) {
    var l1 = relativeLuminance(hex1), l2 = relativeLuminance(hex2);
    return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
}

function colorFieldChanged($input) {
    return normalizedHex($input.val()) !== normalizedHex($input.data('default'));
}

//  The field's label, prefixed with its subheading (e.g. "Hover Links") where the section has one.
function colorFieldLabel($input) {
    //  Advanced-section labels point at the field's name rather than its id.
    var $label = $j('label[for="' + $input.attr('id') + '"]');
    if (!$label.length) {
        $label = $j('label[for="' + $input.attr('name') + '"]');
    }
    var label = $j.trim($label.text()).replace(/:$/, '');
    var $group = $input.closest('.control-group');
    var $subheading = $group.prevAll('h5').first();
    if ($subheading.length && !$subheading.is($group.parent().children('h5').first())) {
        label = $j.trim($subheading.text()) + ' ' + label;
    }
    return label;
}

//  [foreground, background, mode] field names; pairs with a field missing from the page are
//  skipped.  mode limits a pair under a Bootswatch theme: 'stock' skips it, 'drawn' skips it
//  until the background is edited (the theme only draws it then), and 'scss' checks unedited
//  fields at their SCSS defaults, which rules that ignore Bootswatch still render.  A function
//  mode is called with whether a Bootswatch theme is selected and says whether to check.
function contrastPairs() {
    var theme = $j('#theme_editor_accordion').data('theme');
    //  Page text sits on the content frame in the themes that have one.
    var surface = colorField('contentBackground').length ? 'contentBackground' : 'bodyBackground';
    var notBarebones = function () { return theme !== 'barebones'; };
    var pairs = [
        ['textColor', surface], ['headingsColor', surface],
        ['linkColor', surface], ['linkColorHover', surface],
        ['btnLinkColor', 'btnBackground'], ['btnPrimaryLinkColor', 'btnPrimaryBackground'],
        ['navbarInverseLinkColor', 'navbarInverseBackground'],
        ['navbarInverseBrandColor', 'navbarInverseBackground'],
        //  droplets' hovered and active navbar items (plus, without Bootswatch, its dropdown
        //  items and buttons) on the highlight; under Bootswatch an unedited highlight isn't
        //  drawn, so hovered items sit on the navbar itself.
        ['navbarInverseLinkColorHover', 'navbarInverseBackgroundHighlight', 'drawn'],
        ['navbarInverseLinkColor', 'navbarInverseBackgroundHighlight', 'drawn'],
        ['navbarInverseLinkColorHover', 'navbarInverseBackground', function (bootswatchActive) {
            return bootswatchActive && !colorFieldChanged(colorField('navbarInverseBackgroundHighlight'));
        }],
        //  floaty's page titles.
        ['titleColor', 'contentTitleBackground', 'scss'],
        //  barebones' sidebar links are checked below.
        ['sidebarActive', 'sidebarActiveBackground', notBarebones],
        ['sidebarLinkHover', 'sidebarHover', notBarebones]
    ];
    //  Other themes use these navbar fields for borders or backgrounds, not text.
    if (theme === 'bigpicture') {
        pairs = pairs.concat([
            ['navbarText', 'navbarBackground'], ['navbarText', 'navbarBackgroundHighlight', 'stock'],
            ['navbarLinkColor', 'navbarBackground'], ['navbarLinkColorHover', 'navbarBackground'],
            ['navbarLinkColor', 'navbarBackgroundHighlight', 'stock'],
            ['navbarLinkColorHover', 'navbarBackgroundHighlight', 'stock'],
            ['sidebarHeader', 'sidebarBackground']
        ]);
    }
    if (theme === 'barebones') {
        //  barebones' light navbar fades into the highlight only once the highlight is edited.
        var highlightEdited = function () {
            return colorFieldChanged(colorField('navbarBackgroundHighlight'));
        };
        pairs = pairs.concat([
            ['navbarText', 'navbarBackground'], ['navbarLinkColor', 'navbarBackground'],
            ['navbarLinkColorHover', 'navbarBackground'],
            ['navbarText', 'navbarBackgroundHighlight', highlightEdited],
            ['navbarLinkColor', 'navbarBackgroundHighlight', highlightEdited],
            ['navbarLinkColorHover', 'navbarBackgroundHighlight', highlightEdited],
            ['sidebarHeader', 'sidebarBackground']
        ]);
        //  barebones applies each sidebar link colour only once it is edited, so pair the colours
        //  the sidebar's links actually render in: plain, hovered, active, and hovered active.
        //  An edited link colour also holds on hover; otherwise Bootstrap's hover colour applies.
        var edited = function (name) { return colorFieldChanged(colorField(name)); };
        var hoverText = edited('sidebarLinkHover') || !edited('sidebarLink') ? 'sidebarLinkHover' : 'sidebarLink';
        var hoverBg = edited('sidebarHover') ? 'sidebarHover' : 'sidebarBackground';
        var activeEdited = edited('sidebarActive'), activeBgEdited = edited('sidebarActiveBackground');
        $j.each([
            ['sidebarLink', 'sidebarBackground'],
            [hoverText, hoverBg],
            [activeEdited ? 'sidebarActive' : 'sidebarLink',
             activeBgEdited ? 'sidebarActiveBackground' : 'sidebarBackground'],
            [activeEdited ? 'sidebarActive' : hoverText,
             activeBgEdited ? 'sidebarActiveBackground' : hoverBg]
        ], function (i, pair) {
            if (!pairs.some(function (p) { return p[0] === pair[0] && p[1] === pair[1] && !p[2]; })) {
                pairs.push(pair);
            }
        });
    }
    if (theme === 'bigpicture' || theme === 'circles') {
        pairs = pairs.concat([
            ['sidebarText', 'sidebarBackground'], ['sidebarLink', 'sidebarBackground'],
            ['sidebarLinkHover', 'sidebarBackground']
        ]);
    }
    if (theme === 'floaty') {
        pairs.push(['sidebarLink', 'sidebarBackground']);
    }
    return pairs;
}

//  The colour a field renders for a pair with the given mode.
function renderedHex($input, mode, bootswatchActive) {
    if (mode === 'scss' && bootswatchActive && !colorFieldChanged($input)) {
        return normalizedHex($input.data('scss-default'));
    }
    return normalizedHex($input.val());
}

//  Under Bootswatch, an unchanged button label follows a changed button colour
//  automatically (see theme_editor/scss/main.scss), so there is nothing to check.
var AUTO_CONTRAST_LABELS = {btnLinkColor: 'btnBackground', btnPrimaryLinkColor: 'btnPrimaryBackground'};

function updateContrastWarnings() {
    var bootswatchActive = !!$j('#bootswatch-theme-select').val();
    var $summaryList = $j('#contrast-summary ul').empty();
    var failures = [];
    $j('#theme_editor_accordion .contrast-warning').remove();
    $j.each(contrastPairs(), function (i, pair) {
        var $fg = colorField(pair[0]), $bg = colorField(pair[1]);
        if (!$fg.length || !$bg.length) {
            return;
        }
        if (bootswatchActive && AUTO_CONTRAST_LABELS[pair[0]] === pair[1]
                && !colorFieldChanged($fg) && colorFieldChanged($bg)) {
            return;
        }
        if (bootswatchActive && (pair[2] === 'stock' || (pair[2] === 'drawn' && !colorFieldChanged($bg)))) {
            return;
        }
        if (typeof pair[2] === 'function' && !pair[2](bootswatchActive)) {
            return;
        }
        var fg = renderedHex($fg, pair[2], bootswatchActive), bg = renderedHex($bg, pair[2], bootswatchActive);
        if (!fg || !bg) {
            return;
        }
        var ratio = contrastRatio(fg, bg);
        if (ratio >= CONTRAST_MIN_RATIO) {
            return;
        }
        //  Round down so a ratio just under the minimum never reads as 4.5:1.
        var shown = (Math.floor(ratio * 10) / 10).toFixed(1) + ':1';
        var section = $j.trim($bg.closest('.card').find('.card-header button').text());
        $j('<div class="contrast-warning"></div>')
            .text('Contrast with ' + colorFieldLabel($bg) + ' is ' + shown
                  + ', below the WCAG AA minimum of 4.5:1.')
            .appendTo($fg.closest('.controls'));
        failures.push({field: $fg[0], text: section + ': ' + colorFieldLabel($fg) + ' on '
                                            + colorFieldLabel($bg) + ' (' + shown + ')'});
    });
    //  List them in page order.
    failures.sort(function (a, b) {
        return a.field === b.field ? 0
            : (a.field.compareDocumentPosition(b.field) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1);
    });
    $j.each(failures, function (i, failure) {
        $j('<a></a>').attr('href', '#' + failure.field.id).text(failure.text)
            .appendTo($j('<li></li>').appendTo($summaryList));
    });
    $j('#contrast-summary').prop('hidden', failures.length === 0);
}

//  Opens the editor section holding a field and scrolls the field into view.
function showContrastField(field) {
    var section = $j(field).closest('.collapse')[0];
    var scroll = function () {
        $j(field).closest('.control-group')[0].scrollIntoView({block: 'center'});
    };
    if (!section || section.classList.contains('show')) {
        scroll();
        return;
    }
    section.addEventListener('shown.bs.collapse', scroll, {once: true});
    bootstrap.Collapse.getOrCreateInstance(section, {toggle: false}).show();
}

$j(document).ready(function(){
    
    showColor();
    showBasePalette();
    showCustomPalette();
    updateContrastWarnings();
    $j(document).on('move.spectrum change hide.spectrum', '#theme_editor_accordion input.color',
                    updateContrastWarnings);
    $j('#contrast-summary').on('click', 'a', function (e) {
        e.preventDefault();
        showContrastField(document.getElementById(this.hash.slice(1)));
    });
    $j(".length, .text").each(function(){
        var el = $j(this)
        var default_val = el.data("default");
        var resetButton = $j('<button class="reset-length" type="button" style="margin-left: 1.5px;">Reset</button>').on('click', function() {
            el.val(default_val); // Reset to default value
        });
        el.parent(".controls").append(resetButton);
    });
    $j('#addToPalette').on('click', function(){
        var newColor = $j('<input>');
        newColor.addClass('palette');
        newColor.attr({
            name: 'palette',
            type: 'text',
            value: 'black'
        });
        $j('#palette_custom_div').append(newColor);
        $j('#palette_custom_div').append(" ");
        showCustomPalette();
    });

    $j('[rel=popover]').each(function(){
        $j(this).popover({placement:'left', animation:false});
    });
    
    //  Make optional variable dropdown blank
    $j('select.select_opt_var').val('');
    
    //  Allow form elements to be created for optional variables
    $j('button.add_opt_var_button').on('click', function (event) {
        event.preventDefault();
        
        // Determine which optional variable we are trying to add.
        var button_id = event.target.id;
        var button_id_prefix = 'add_opt_var_';
        var select_id = 'new_opt_var_' + button_id.substr(button_id_prefix.length);
        var select_el = $j('#' + select_id);
        var select_val = select_el.val();
        var option_el = select_el.find(":selected");
        var default_color = option_el.data('default');
        option_el.hide();
        select_el.val("");
        
        // Don't want duplicate variables
        if ($j("#id_" + select_val).length == 0) {
            // Create a new color input field
            var colorInput = $j('<input>')
                .attr({
                    id: 'id_' + select_val,
                    class: 'color',
                    type: 'text',
                    value: default_color,
                    name: select_val,
                    style: 'display: none;'
                });

            // Create the "Reset Color" button
            var resetButton = $j('<button class="reset-color" type="button" style="margin-left: 5px;">Reset Color</button>').on('click', function() {
                $j(this).siblings("input").spectrum("set", default_color); // Reset color to default
            });

            // Create the "Remove" button
            var removeButton = $j('<button class="remove-color" type="button" style="margin-left: 5px;">Remove Variable</button>').on('click', function() {
                $j(this).siblings("input").spectrum("destroy");
                $j(this).parents(".control-group").remove();
                option_el.show();
            });

            // Create a control group and append the color input and reset button
            var controlsDiv = $j('<div class="controls">')
                .append(colorInput)
                .append(resetButton)
                .append(removeButton);
            var controlGroup = $j('<div class="control-group">')
                .append($j('<label class="control-label" for="' + select_val + '">').html(select_val))
                .append(controlsDiv)

            // Append the control group to the parent element
            $j(event.target).parent().parent().parent().append(controlGroup);

            showColor();
        }
    });
});
