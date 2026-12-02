// Keep a form's submit button disabled (and faded, see .btn:disabled) until
// its required "terms" box is ticked. Progressive enhancement only: without JS
// the button stays enabled and the server rejects an unticked box.
(function () {
  document.querySelectorAll("form").forEach(function (form) {
    const box = form.querySelector('input[type="checkbox"][name="terms"]');
    const button = form.querySelector('button[type="submit"]');
    if (!box || !button) return;
    function sync() { button.disabled = !box.checked; }
    box.addEventListener("change", sync);
    // Browsers may restore the tick after back/forward navigation.
    window.addEventListener("pageshow", sync);
    sync();
  });
})();
