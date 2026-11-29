// Vote without a page reload; falls back to normal form posts without JS.
(function () {
  function getCookie(name) {
    const match = document.cookie.split("; ").find(function (c) {
      return c.startsWith(name + "=");
    });
    return match ? decodeURIComponent(match.split("=")[1]) : "";
  }

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function renderResults(card, data) {
    const list = el("ul", "results");
    data.choices.forEach(function (c, i) {
      const chosen = c.id === data.user_choice_id;
      const li = el("li", "result opt-" + ((i % 5) + 1) + (chosen ? " is-chosen" : ""));
      const bar = el("span", "bar");
      bar.style.setProperty("--p", c.percent + "%");
      const text = el("span", "result-text", (chosen ? "✓ " : "") + c.text);
      const pct = el("span", "result-pct", "%" + Math.round(c.percent));
      li.append(bar, text, pct);
      list.appendChild(li);
    });
    card.querySelector(".poll-body").replaceChildren(list);
    const total = card.querySelector(".total-votes");
    if (total) total.textContent = data.total_votes;
  }

  function showError(card, message) {
    const box = card.querySelector(".poll-error");
    box.textContent = message;
    box.hidden = false;
  }

  document.addEventListener("submit", function (event) {
    const form = event.target;

    if (form.dataset.confirm) {
      if (!window.confirm(form.dataset.confirm)) event.preventDefault();
      return;
    }

    if (!form.classList.contains("vote-form")) return;
    event.preventDefault();
    const card = form.closest(".poll-card");
    const button = event.submitter;
    if (!button || !button.value) return;

    const body = new FormData();
    body.append("choice", button.value);
    card.querySelectorAll(".option").forEach(function (b) { b.disabled = true; });

    fetch(card.dataset.voteUrl, {
      method: "POST",
      body: body,
      credentials: "same-origin",
      headers: {
        "X-CSRFToken": getCookie("csrftoken"),
        "X-Requested-With": "XMLHttpRequest",
        "Accept": "application/json",
      },
    })
      .then(function (res) {
        return res.json().then(function (data) { return { status: res.status, data: data }; });
      })
      .then(function (r) {
        if (r.status === 401 && r.data.login_url) {
          window.location.href = r.data.login_url;
        } else if (r.status === 409 || r.data.closed) {
          // Already voted, or the poll closed while the page was open.
          window.location.reload();
        } else if (r.data.ok) {
          renderResults(card, r.data);
        } else {
          showError(card, r.data.error || "Bir şeyler ters gitti.");
          card.querySelectorAll(".option").forEach(function (b) { b.disabled = false; });
        }
      })
      .catch(function () {
        showError(card, "Bağlantı hatası. Lütfen tekrar dene.");
        card.querySelectorAll(".option").forEach(function (b) { b.disabled = false; });
      });
  });
})();
