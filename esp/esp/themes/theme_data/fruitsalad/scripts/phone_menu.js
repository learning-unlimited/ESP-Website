/* Phone menu and tab strip. The template loads this right after the tabs, so it
   runs before the page is first painted. Without it, everything stays open. */
(function () {
  var body = document.getElementById("body");
  var sidebar = document.getElementById("tab_sidebar");
  var menu = document.getElementById("menu");
  var menuToggle = document.getElementById("menu_toggle");
  var loginToggle = document.getElementById("login_toggle");
  var loginUser = document.getElementById("login_user");

  function addArrow(name, label, direction) {
    var arrow = document.createElement("button");
    arrow.type = "button";
    arrow.className = "menu_arrow " + name;
    arrow.hidden = true;
    // Tabbing through the links already scrolls the strip.
    arrow.tabIndex = -1;
    arrow.setAttribute("aria-label", label);
    arrow.innerHTML = '<span class="bi bi-chevron-' + (direction < 0 ? "left" : "right") + '" aria-hidden="true"></span>';
    arrow.addEventListener("click", function () {
      var still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      menu.scrollBy({ left: direction * menu.clientWidth * 0.6, behavior: still ? "auto" : "smooth" });
    });
    sidebar.appendChild(arrow);
    return arrow;
  }

  var earlier = addArrow("earlier", "Earlier sections", -1);
  var later = addArrow("later", "More sections", 1);

  function updateArrows() {
    earlier.hidden = menu.scrollLeft <= 4;
    later.hidden = menu.scrollLeft >= menu.scrollWidth - menu.clientWidth - 4;
  }

  function showCurrentTab() {
    var current = menu.querySelector(".current");
    if (current) { menu.scrollLeft = current.offsetLeft - 60; }
    updateArrows();
  }

  function setOpen(open) {
    body.classList.toggle("menu_open", open);
    menuToggle.setAttribute("aria-expanded", open ? "true" : "false");
    showCurrentTab();
  }

  body.classList.add("menu_collapsible");
  menuToggle.addEventListener("click", function () {
    setOpen(!body.classList.contains("menu_open"));
  });
  // The login and registration pages leave out the login box.
  if (loginUser) {
    loginToggle.hidden = false;
    loginToggle.addEventListener("click", function () {
      setOpen(true);
      loginUser.focus();
    });
  }

  menu.addEventListener("scroll", updateArrows);
  new ResizeObserver(showCurrentTab).observe(menu);
  showCurrentTab();
})();
