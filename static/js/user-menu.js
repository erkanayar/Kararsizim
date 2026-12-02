// The account menu and the avatar picker on one's own profile are <details>
// elements, so they already work without JS. This only closes them on a
// click outside or on Escape, like a normal menu.
(function () {
  const boxes = Array.from(document.querySelectorAll("details.user-menu, details.avatar-edit"));
  if (!boxes.length) return;

  document.addEventListener("click", function (event) {
    boxes.forEach(function (box) {
      if (box.open && !box.contains(event.target)) box.open = false;
    });
  });

  document.addEventListener("keydown", function (event) {
    if (event.key !== "Escape") return;
    boxes.forEach(function (box) {
      if (box.open) {
        box.open = false;
        box.querySelector("summary").focus();
      }
    });
  });
})();
