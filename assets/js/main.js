/* Shared site controls. Content remains visible and links remain usable without JS. */
(function () {
  "use strict";

  var root = document.documentElement;
  var themeButton = document.querySelector(".theme-toggle");
  var themeLabel = document.querySelector(".theme-label");
  var themeKey = "tp.theme.v2";
  var systemDark = window.matchMedia("(prefers-color-scheme: dark)");

  function theme() {
    return root.getAttribute("data-theme") || (systemDark.matches ? "dark" : "light");
  }

  function updateThemeControl() {
    if (!themeButton) return;
    var dark = theme() === "dark";
    themeButton.setAttribute("aria-pressed", dark ? "true" : "false");
    themeButton.setAttribute("aria-label", dark ? "Switch to light theme" : "Switch to dark theme");
    if (themeLabel) themeLabel.textContent = dark ? "Light" : "Dark";
  }

  if (themeButton) {
    updateThemeControl();
    themeButton.addEventListener("click", function () {
      var next = theme() === "dark" ? "light" : "dark";
      root.setAttribute("data-theme", next);
      try { localStorage.setItem(themeKey, next); } catch (error) {}
      updateThemeControl();
    });
    if (systemDark.addEventListener) systemDark.addEventListener("change", updateThemeControl);
  }

  var skipLink = document.querySelector(".skip-link");
  var main = document.getElementById("main-content");
  if (skipLink && main) {
    skipLink.addEventListener("click", function () {
      // Make the destination the next keyboard position, not just a scroll target.
      if (!main.hasAttribute("tabindex")) main.setAttribute("tabindex", "-1");
      main.focus();
    });
  }

  var menuButton = document.querySelector(".menu-toggle");
  var navLinks = document.querySelector(".nav-links");
  function closeMenu(restoreFocus) {
    if (!menuButton || !navLinks) return;
    navLinks.classList.remove("is-open");
    menuButton.setAttribute("aria-expanded", "false");
    menuButton.setAttribute("aria-label", "Open navigation");
    if (restoreFocus) menuButton.focus();
  }

  if (menuButton && navLinks) {
    menuButton.addEventListener("click", function () {
      var opening = menuButton.getAttribute("aria-expanded") !== "true";
      navLinks.classList.toggle("is-open", opening);
      menuButton.setAttribute("aria-expanded", opening ? "true" : "false");
      menuButton.setAttribute("aria-label", opening ? "Close navigation" : "Open navigation");
    });
    navLinks.addEventListener("click", function (event) {
      if (event.target.closest("a")) closeMenu();
    });
    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape" && menuButton.getAttribute("aria-expanded") === "true") {
        event.preventDefault();
        closeMenu(true);
      }
    });
    window.addEventListener("resize", function () {
      if (window.innerWidth > 760) closeMenu();
    });
  }
})();
