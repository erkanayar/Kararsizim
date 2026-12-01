// Live "n/150" counter under textareas marked with data-counter. The limit
// itself is enforced by maxlength and, for real, by the server.
(function () {
  document.querySelectorAll("textarea[data-counter]").forEach(function (area) {
    const max = Number(area.dataset.counter);
    const out = document.createElement("small");
    out.className = "muted char-count";
    out.setAttribute("aria-live", "polite");
    area.insertAdjacentElement("afterend", out);

    function update() {
      out.textContent = area.value.length + "/" + max;
      out.classList.toggle("is-full", area.value.length >= max);
    }
    area.addEventListener("input", update);
    update();
  });
})();
