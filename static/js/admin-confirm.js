// Admin moderation forms: ask once before a form with data-confirm is sent.
// Without JS the form simply submits (the server still checks permissions).
document.addEventListener("submit", function (event) {
  var form = event.target;
  if (!(form instanceof HTMLFormElement) || !form.dataset.confirm) return;
  if (!window.confirm(form.dataset.confirm)) event.preventDefault();
});
