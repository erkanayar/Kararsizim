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

  // Compact (feed) cards show a stacked bar, the detail page shows full rows.
  // Keep both in sync with templates/polls/_poll_card.html.
  function buildStack(data) {
    const stack = el("div", "stack");
    stack.setAttribute("role", "img");
    stack.setAttribute(
      "aria-label",
      data.choices.map(function (c) { return c.text + " %" + Math.round(c.percent); }).join(", ")
    );
    data.choices.forEach(function (c, i) {
      if (!c.percent) return;
      const seg = el("span", "stack-seg opt-" + ((i % 5) + 1));
      seg.style.flex = c.percent + " 1 0%";
      stack.appendChild(seg);
    });
    return stack;
  }

  function buildLegend(data) {
    const list = el("ul", "stack-legend");
    data.choices.forEach(function (c, i) {
      const chosen = c.id === data.user_choice_id;
      const li = el("li", "legend-item opt-" + ((i % 5) + 1) + (chosen ? " is-chosen" : ""));
      li.append(
        el("span", "legend-text", (chosen ? "✓ " : "") + c.text),
        el("span", "legend-pct", "%" + Math.round(c.percent))
      );
      list.appendChild(li);
    });
    return list;
  }

  function buildRows(data) {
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
    return list;
  }

  function renderResults(card, data) {
    const compact = card.dataset.compact === "1";
    const nodes = compact ? [buildStack(data), buildLegend(data)] : [buildRows(data)];
    if (data.verdict) nodes.push(el("p", "verdict", data.verdict));
    card.querySelector(".poll-body").replaceChildren(...nodes);
    const total = card.querySelector(".total-votes");
    if (total) total.textContent = data.total_votes;
    unlockComments();
  }

  // Poll page: comments are hidden until one votes. After a vote, fetch the
  // page again and swap in the now-visible comments (the server decides).
  function unlockComments() {
    const section = document.querySelector("#yorumlar[data-locked]");
    if (!section) return;
    fetch(window.location.href, {
      credentials: "same-origin", cache: "no-store", headers: { "X-Live-Update": "1" },
    })
      .then(function (res) { return res.ok ? res.text() : null; })
      .then(function (html) {
        if (!html) return;
        const doc = new DOMParser().parseFromString(html, "text/html");
        const fresh = doc.getElementById("yorumlar");
        if (!fresh || fresh.hasAttribute("data-locked")) return;
        const copy = fresh.cloneNode(true);
        section.replaceWith(copy);
        if (window.addCharCounters) window.addCharCounters(copy);
      })
      .catch(function () { /* a refresh shows them anyway */ });
  }

  function showError(card, message) {
    const box = card.querySelector(".poll-error");
    box.textContent = message;
    box.hidden = false;
  }

  // The server can take a second or two, so show at once that the vote is on its way.
  function markSending(card, button) {
    card.setAttribute("aria-busy", "true");
    button.classList.add("is-sending");
    button.appendChild(el("span", "option-sending", "Gönderiliyor…"));
  }

  function release(card) {
    card.removeAttribute("aria-busy");
    card.querySelectorAll(".option").forEach(function (b) {
      b.disabled = false;
      b.classList.remove("is-sending");
      const note = b.querySelector(".option-sending");
      if (note) note.remove();
    });
  }

  document.addEventListener("submit", function (event) {
    const form = event.target;

    if (!form.classList.contains("vote-form")) return;
    event.preventDefault();
    const card = form.closest(".poll-card");
    const button = event.submitter;
    if (!button || !button.value) return;

    const body = new FormData();
    body.append("choice", button.value);
    card.querySelectorAll(".option").forEach(function (b) { b.disabled = true; });
    markSending(card, button);
    card.querySelector(".poll-error").hidden = true;  // a retry starts clean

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
        // Error pages (CSRF failure, server error) are HTML, not JSON.
        return res.json().then(
          function (data) { return { status: res.status, data: data }; },
          function () { return { status: res.status, data: null }; }
        );
      })
      .then(function (r) {
        if (r.data === null) {
          showError(card, r.status === 403
            ? "Sayfanın süresi doldu. Sayfayı yenileyip tekrar dene."
            : "Sunucuda bir sorun oluştu. Lütfen biraz sonra tekrar dene.");
          release(card);
        } else if (r.status === 409 || r.data.closed) {
          // Already voted, or the poll closed while the page was open.
          window.location.reload();
        } else if (r.data.ok) {
          card.removeAttribute("aria-busy");
          renderResults(card, r.data);
        } else {
          showError(card, r.data.error || "Bir şeyler ters gitti.");
          release(card);
        }
      })
      .catch(function () {
        showError(card, "Bağlantı hatası. Lütfen tekrar dene.");
        release(card);
      });
  });
})();
