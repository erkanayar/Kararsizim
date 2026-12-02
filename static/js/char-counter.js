// Live "n/150" counter under textareas marked with data-counter. The limit
// itself is enforced by maxlength and, for real, by the server.
// window.addCharCounters(root) re-runs it for markup swapped in later
// (live-update.js, vote.js); textareas that already have one are skipped.
(function () {
  function addCharCounters(root) {
    root.querySelectorAll("textarea[data-counter]:not([data-counter-ready])").forEach(function (area) {
      area.dataset.counterReady = "1";
      const max = Number(area.dataset.counter);
      const out = document.createElement("small");
      out.className = "muted char-count";
      out.setAttribute("aria-live", "polite");
      // A form may reserve a spot for it (the comment box puts it next to "Gönder").
      const slot = area.form && area.form.querySelector("[data-counter-slot]");
      if (slot) slot.appendChild(out); else area.insertAdjacentElement("afterend", out);

      function update() {
        out.textContent = area.value.length + "/" + max;
        out.classList.toggle("is-full", area.value.length >= max);
      }
      area.addEventListener("input", update);
      update();
    });
  }
  window.addCharCounters = addCharCounters;
  addCharCounters(document);
})();
