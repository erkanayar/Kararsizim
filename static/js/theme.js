// Light/dark theme switch. The initial theme is set by the inline script in
// base.html (before first paint); this only wires up the toggle button, which
// stays hidden when JavaScript is unavailable.
(function () {
  const button = document.getElementById("theme-toggle");
  if (!button) return;
  const root = document.documentElement;

  function current() {
    return root.dataset.theme === "dark" ? "dark" : "light";
  }

  function render() {
    const dark = current() === "dark";
    button.textContent = dark ? "☀" : "☾";
    button.setAttribute("aria-label", dark ? "Aydınlık moda geç" : "Karanlık moda geç");
    button.setAttribute("aria-pressed", dark ? "true" : "false");
  }

  button.addEventListener("click", function () {
    const next = current() === "dark" ? "light" : "dark";
    root.dataset.theme = next;
    try {
      localStorage.setItem("theme", next);
    } catch (e) {
      // Storage can be blocked (private mode); the choice then lasts one page view.
    }
    render();
  });

  button.hidden = false;
  render();
})();
