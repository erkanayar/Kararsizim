// The account menu and the avatar picker on one's own profile are <details>
// elements, so they already work without JS. This closes them on a click
// outside or on Escape, like a normal menu. Closing the avatar picker any
// way other than "Kaydet" also drops an unsaved pick.
(function () {
  const boxes = Array.from(document.querySelectorAll("details.user-menu, details.avatar-edit"));
  if (!boxes.length) return;

  function pickerForm(box) {
    return box.classList.contains("avatar-edit") ? box.querySelector("form") : null;
  }

  function close(box) {
    const form = pickerForm(box);
    if (form) form.reset();
    box.open = false;
  }

  document.addEventListener("click", function (event) {
    boxes.forEach(function (box) {
      if (box.open && !box.contains(event.target)) close(box);
    });
  });

  document.addEventListener("keydown", function (event) {
    if (event.key !== "Escape") return;
    boxes.forEach(function (box) {
      if (box.open) {
        close(box);
        box.querySelector("summary").focus();
      }
    });
  });

  // "Vazgeç" (type="reset"): the browser restores the saved avatar; close too.
  boxes.forEach(function (box) {
    const form = pickerForm(box);
    if (!form) return;
    form.addEventListener("reset", function (event) {
      if (event.target !== form) return;
      window.setTimeout(function () {
        if (!box.open) return;
        box.open = false;
        box.querySelector("summary").focus();
      }, 0);
    });
  });
})();
