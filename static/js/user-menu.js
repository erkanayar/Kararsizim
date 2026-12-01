// The account menu is a <details> element, so it already works without JS.
// This only closes it on a click outside or on Escape, like a normal menu.
(function () {
  const menu = document.querySelector(".user-menu");
  if (!menu) return;

  document.addEventListener("click", function (event) {
    if (menu.open && !menu.contains(event.target)) menu.open = false;
  });

  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape" && menu.open) {
      menu.open = false;
      menu.querySelector("summary").focus();
    }
  });
})();
