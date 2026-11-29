// Copy a poll link to the clipboard. The button is hidden in the HTML and only
// shown here, so it never appears when JavaScript is unavailable.
(function () {
  document.querySelectorAll(".share-btn").forEach(function (btn) {
    btn.hidden = false;
  });

  function fallbackCopy(text) {
    const area = document.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    let ok = false;
    try {
      ok = document.execCommand("copy");
    } catch (e) {
      ok = false;
    }
    area.remove();
    return ok;
  }

  document.addEventListener("click", function (event) {
    const btn = event.target.closest(".share-btn");
    if (!btn) return;
    const url = window.location.origin + btn.dataset.sharePath;
    const original = btn.dataset.label || btn.textContent;
    btn.dataset.label = original;

    const done = function (ok) {
      btn.textContent = ok ? "Kopyalandı ✓" : "Kopyalanamadı";
      window.setTimeout(function () { btn.textContent = original; }, 1800);
    };

    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(url).then(
        function () { done(true); },
        function () { done(fallbackCopy(url)); }
      );
    } else {
      done(fallbackCopy(url));
    }
  });
})();
