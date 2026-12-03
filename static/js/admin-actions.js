// Admin change lists: the action buttons (templates/admin/actions.html).
// Before a button submits, its confirmation text gets the number of selected
// rows; confirm-dialog.js (loaded too) then shows the site's own dialog. With
// nothing selected the button submits straight away and Django answers
// "select some items first", so there is no pointless question.
(function () {
  document.addEventListener("click", function (event) {
    const button = event.target.closest(".kz-actions-bar button[name=action]");
    if (!button || !button.dataset.confirmTitle) return;
    const bar = button.closest(".kz-actions-bar");
    const form = button.form;
    const across = form && form.querySelector("input[name=select_across]");
    const count = across && across.value === "1"
      ? Number(bar.dataset.total)
      : form.querySelectorAll("input.action-select:checked").length;
    if (count) {
      button.dataset.confirm = bar.dataset.confirmTemplate.replace("__N__", String(count));
    } else {
      delete button.dataset.confirm;
    }
  }, true);
})();
