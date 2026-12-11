/**
 * Search box for the global and per-program tag settings pages.
 *
 * Row filtering is done by utils/search_filter.js; this script keeps the
 * surrounding collapsible categories in sync: categories with no matching tags
 * are hidden, categories with matches are expanded so the tag is visible, and
 * clearing the box restores whatever the admin had open beforehand.
 */
(function() {
    "use strict";

    var INPUT_ID = "tag-search-input";
    var LIST_ID = "tag-list";
    var ROW_SELECTOR = ".tag-row";

    // Set state directly rather than synthesizing clicks, which would toggle
    // whichever state a category happens to be in.
    function setExpanded(item, expanded) {
        var button = item.querySelector(".accordion-button");
        var content = item.querySelector(".accordion-collapse");
        if (button) {
            button.classList.toggle("collapsed", !expanded);
            button.setAttribute("aria-expanded", expanded ? "true" : "false");
        }
        if (content) {
            content.classList.toggle("show", expanded);
        }
    }

    function isExpanded(item) {
        var content = item.querySelector(".accordion-collapse");
        return !!content && content.classList.contains("show");
    }

    function setVisible(item, visible) {
        item.style.display = visible ? "" : "none";
    }

    function itemsWithMatches($matched) {
        var items = [];
        $matched.each(function() {
            var item = this.closest(".accordion-item");
            if (item && items.indexOf(item) === -1) {
                items.push(item);
            }
        });
        return items;
    }

    function describe(count) {
        if (count === 0) {
            return "No tags match your search.";
        }
        return count === 1 ? "1 tag matches your search."
                           : count + " tags match your search.";
    }

    function init() {
        var container = document.getElementById(LIST_ID);
        if (!container || !document.getElementById(INPUT_ID) || !window.initSearchFilter) {
            return;
        }

        var items = Array.prototype.slice.call(container.querySelectorAll(".accordion-item"));
        var status = document.getElementById("tag-search-status");
        var expandedBeforeSearch = null;

        window.initSearchFilter(INPUT_ID, LIST_ID, ROW_SELECTOR, {
            onFilter: function(query, $matched) {
                if (!query) {
                    items.forEach(function(item, i) {
                        setVisible(item, true);
                        if (expandedBeforeSearch) {
                            setExpanded(item, expandedBeforeSearch[i]);
                        }
                    });
                    expandedBeforeSearch = null;
                    if (status) {
                        status.textContent = "";
                    }
                    return;
                }

                if (!expandedBeforeSearch) {
                    expandedBeforeSearch = items.map(isExpanded);
                }

                var matchedItems = itemsWithMatches($matched);
                items.forEach(function(item) {
                    var hasMatch = matchedItems.indexOf(item) !== -1;
                    setVisible(item, hasMatch);
                    setExpanded(item, hasMatch);
                });

                if (status) {
                    status.textContent = describe($matched.length);
                }
            }
        });
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", init);
    } else {
        init();
    }
})();
