// Inline profile-text editor on one's own profile page. The <details> box
// already opens and closes without JS; this focuses the text area when it
// opens and adds a "Vazgeç" button that restores the saved text.
(function () {
  const box = document.querySelector(".bio-edit");
  if (!box) return;
  const area = box.querySelector("textarea");
  const cancel = box.querySelector("[data-bio-cancel]");
  const saved = area.value;

  box.addEventListener("toggle", function () {
    if (box.open) area.focus();
  });

  cancel.hidden = false;
  cancel.addEventListener("click", function () {
    area.value = saved;
    area.dispatchEvent(new Event("input"));  // refresh the n/150 counter
    box.open = false;
  });
})();
