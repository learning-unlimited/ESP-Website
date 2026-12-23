/* Set up jQuery and shortcuts */
$j = $.noConflict();

$j.getScriptWithCaching = function(url, callback, cache){
// Like getScript, but doesn't do cache busting
$j.ajax({
        type: "GET",
        url: url,
        success: callback,
        dataType: "script",
        cache: true
});
};

$j(document).on('focusin', 'input[type=number]', function() {
        $j(this).on('wheel mousewheel DOMMouseScroll.numberInputBlur', function() {
                this.blur();
        });
});

$j(document).on('focusout', 'input[type=number]', function() {
        $j(this).off('wheel.numberInputBlur mousewheel.numberInputBlur DOMMouseScroll.numberInputBlur');
});

// Fetch fonts used only inside collapsed accordions now, so a first expand doesn't reflow mid-animation.
$j(function() {
        if (!document.fonts) return;
        var fonts = {};
        $j('.accordion-collapse:not(.show)').find('*').addBack().each(function() {
                var s = getComputedStyle(this);
                fonts[s.fontStyle + ' ' + s.fontWeight + ' 1em ' + s.fontFamily] = true;
        });
        Object.keys(fonts).forEach(function(font) { document.fonts.load(font); });
});
