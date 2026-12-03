// Replaces the browser's own confirm() box with a dialog that matches the site.
//
// A form (or one of its submit buttons) opts in with data-confirm (the explanation) plus optional
// data-confirm-title, data-confirm-ok (button label), data-confirm-cancel and
// data-confirm-tone="danger" (red button) or "warn" (amber, admin bans).
// The admin loads this file too, with translated labels in the attributes. Without JavaScript the form simply
// submits, as before. Browsers without <dialog> fall back to confirm().
//
// Uses the native <dialog> element: it traps focus, closes on Escape and puts
// focus back on the button that opened it. Focus starts on "Vazgeç" (the safe
// choice), so pressing Enter by accident never deletes anything.
(function () {
  const supported = typeof HTMLDialogElement === "function";
  let parts = null;

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function build() {
    const dialog = el("dialog", "confirm-dialog");
    dialog.setAttribute("aria-labelledby", "confirm-title");
    dialog.setAttribute("aria-describedby", "confirm-text");

    const form = el("form");
    form.method = "dialog";  // its buttons close the dialog and set returnValue
    const title = el("h2", "confirm-title");
    title.id = "confirm-title";
    const text = el("p", "confirm-text muted");
    text.id = "confirm-text";

    const actions = el("div", "confirm-actions");
    const cancel = el("button", "btn btn-soft", "Vazgeç");
    cancel.value = "cancel";
    const ok = el("button", "btn");
    ok.value = "ok";
    actions.append(cancel, ok);
    form.append(title, text, actions);
    dialog.append(form);

    // A click on the dim backdrop (outside the card) cancels. Only clicks aimed
    // at the dialog itself count: pressing Enter or Space on a button also sends
    // a click, with coordinates 0,0, which would otherwise look like "outside".
    dialog.addEventListener("click", function (event) {
      if (event.target !== dialog) return;
      const box = dialog.getBoundingClientRect();
      const outside = event.clientX < box.left || event.clientX > box.right ||
                      event.clientY < box.top || event.clientY > box.bottom;
      if (outside) dialog.close("cancel");
    });

    document.body.append(dialog);
    return { dialog: dialog, title: title, text: text, cancel: cancel, ok: ok };
  }

  function ask(form, onConfirm) {
    const title = form.dataset.confirmTitle || "Emin misin?";
    const message = form.dataset.confirm;

    if (!supported) {
      if (window.confirm(title + "\n\n" + message)) onConfirm();
      return;
    }

    parts = parts || build();
    parts.title.textContent = title;
    parts.text.textContent = message;
    parts.ok.textContent = form.dataset.confirmOk || "Tamam";
    parts.cancel.textContent = form.dataset.confirmCancel || "Vazgeç";
    const tone = form.dataset.confirmTone;
    parts.ok.className = "btn" + (tone === "danger" ? " btn-danger" : tone === "warn" ? " btn-warn" : "");
    parts.dialog.returnValue = "";  // Escape / backdrop leave it empty = cancelled
    parts.dialog.onclose = function () {
      if (parts.dialog.returnValue === "ok") onConfirm();
    };
    parts.dialog.showModal();
    parts.cancel.focus();
  }

  document.addEventListener("submit", function (event) {
    const form = event.target;
    const submitter = event.submitter;
    // A button may carry its own data-confirm (one form, several actions,
    // e.g. ban or close in the admin); otherwise the form's is used.
    const source = submitter && submitter.dataset && submitter.dataset.confirm ? submitter : form;
    if (!source.dataset || !source.dataset.confirm) return;

    if (form.dataset.confirmed) {  // second pass, after the visitor agreed
      delete form.dataset.confirmed;
      return;
    }

    event.preventDefault();
    ask(source, function () {
      form.dataset.confirmed = "1";
      if (form.requestSubmit) form.requestSubmit(submitter || undefined);
      else form.submit();
    });
  });
})();
