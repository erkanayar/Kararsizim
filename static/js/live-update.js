// Keeps feed, profile and poll pages current without a manual refresh.
//
// Every minute (only while the tab is visible and the visitor has touched the
// page in the last 5 minutes) it fetches this same URL again and swaps in what
// changed. Coming back to the tab checks right away. The server renders that HTML exactly as for
// a normal page view, so the "no results before you vote" rules apply
// unchanged and no new data path exists.
//  - A card that already exists is replaced in place (new vote counts, closed
//    polls, "x minutes ago"), unless the visitor is voting on it right now.
//  - New or removed polls change the list itself. That is swapped in at once
//    when the visitor is at the top of an idle page; otherwise a "Yeni
//    anketler var" button appears so nothing jumps under their cursor.
//  - The header's unread-notification badge and the "Bildirimler" count in
//    the account menu are refreshed from the same response.
(function () {
  const INTERVAL = 60000;        // user's decision: once a minute
  const MAX_INTERVAL = 300000;   // back-off ceiling while failing
  const MIN_GAP = 5000;          // never two checks closer than this
  const IDLE_LIMIT = 300000;     // stop after 5 minutes without any interaction

  const area = document.getElementById("live-area");
  const cards = function () { return document.querySelectorAll(".poll-card"); };
  if (!area && !cards().length) return;

  let delay = INTERVAL;
  let timer = null;
  let lastRun = 0;
  let running = false;
  let stopped = false;
  let paused = false;            // idle: waiting for the next interaction
  let lastActivity = Date.now();

  // Same markup minus the per-render CSRF token and what scripts added
  // (character counters), so unchanged parts compare equal.
  function signature(node) {
    const copy = node.cloneNode(true);
    copy.querySelectorAll("input[name=csrfmiddlewaretoken], .char-count").forEach(function (i) { i.remove(); });
    copy.querySelectorAll("[data-counter-ready]").forEach(function (i) { i.removeAttribute("data-counter-ready"); });
    copy.querySelectorAll("details[open]").forEach(function (d) { d.removeAttribute("open"); });
    return copy.innerHTML;
  }

  // Voting right now, or a "Bildir" box is open: leave it alone.
  function busy(card) {
    return !!card.querySelector(".option:disabled, details[open]");
  }

  // Poll page: new comments appear too, unless the visitor is writing one
  // (focus or text in the box) or has a "Bildir" box open.
  function updateComments(doc) {
    const section = document.getElementById("yorumlar");
    const fresh = doc.getElementById("yorumlar");
    if (!section || !fresh) return;
    if (section.contains(document.activeElement) || section.querySelector("details[open]")) return;
    const draft = section.querySelector("textarea");
    if (draft && draft.value.trim()) return;
    if (signature(section) === signature(fresh)) return;
    const copy = fresh.cloneNode(true);
    section.replaceWith(copy);
    if (window.addCharCounters) window.addCharCounters(copy);
  }

  function showShareButtons(root) {
    root.querySelectorAll(".share-btn").forEach(function (b) { b.hidden = false; });
  }

  function pageIsIdle() {
    if (window.scrollY > 120) return false;
    const active = document.activeElement;
    if (active && active !== document.body && area && area.contains(active)) return false;
    return !Array.from(cards()).some(busy);
  }

  function ids(root) {
    return Array.from(root.querySelectorAll(".poll-card")).map(function (c) { return c.id; }).join(",");
  }

  function swapArea(fresh) {
    area.innerHTML = fresh.innerHTML;
    showShareButtons(area);
  }

  function showBanner(fresh) {
    let banner = area.querySelector(".live-banner");
    if (!banner) {
      banner = document.createElement("button");
      banner.type = "button";
      banner.className = "live-banner";
      banner.textContent = "Yeni anketler var · Göster";
      area.prepend(banner);
    }
    banner.onclick = function () {
      swapArea(fresh);
      window.scrollTo({ top: 0 });
    };
  }

  // Header: unread badge on the avatar (and its spoken label) and the count
  // next to "Bildirimler". Only text and one attribute change, so an open
  // menu stays open and nothing under the cursor moves.
  function updateNotifications(doc) {
    const toggle = document.getElementById("user-menu-toggle");
    const freshToggle = doc.getElementById("user-menu-toggle");
    if (toggle && freshToggle) {
      if (toggle.innerHTML !== freshToggle.innerHTML) toggle.innerHTML = freshToggle.innerHTML;
      const label = freshToggle.getAttribute("aria-label");
      if (toggle.getAttribute("aria-label") !== label) toggle.setAttribute("aria-label", label);
    }
    const link = document.getElementById("notif-link");
    const freshLink = doc.getElementById("notif-link");
    if (link && freshLink && link.innerHTML !== freshLink.innerHTML) link.innerHTML = freshLink.innerHTML;
  }

  function apply(doc) {
    updateNotifications(doc);
    // Never swap cards while a dialog is open: its form would be detached and
    // the visitor's "Sil" would silently do nothing.
    if (document.querySelector("dialog[open]")) return;
    const freshArea = doc.getElementById("live-area");

    // Decide about the list itself (new / removed polls, empty state, pager)
    // first, while the fetched document is still untouched.
    const listChanged = !!(area && freshArea && ids(area) !== ids(freshArea));
    if (listChanged && pageIsIdle()) {
      swapArea(freshArea);
      return;
    }

    // Cards that exist on both sides: update in place (copies, so `doc` stays intact).
    const oldById = {};
    cards().forEach(function (c) { oldById[c.id] = c; });
    doc.querySelectorAll(".poll-card").forEach(function (fresh) {
      const old = oldById[fresh.id];
      if (!old || busy(old) || signature(old) === signature(fresh)) return;
      const copy = fresh.cloneNode(true);
      old.replaceWith(copy);
      showShareButtons(copy);
    });
    updateComments(doc);

    // Visitor is scrolled down or busy: offer the new list instead of jumping.
    if (listChanged) showBanner(freshArea);
  }

  function poll() {
    if (stopped || running || paused || document.visibilityState !== "visible") return;
    if (Date.now() - lastActivity > IDLE_LIMIT) { paused = true; return; }  // forgotten tab
    running = true;
    lastRun = Date.now();
    fetch(window.location.href, {
      credentials: "same-origin",
      cache: "no-store",
      // Tells the server not to show (and use up) pending flash messages.
      headers: { "X-Live-Update": "1" },
    })
      .then(function (res) {
        if (res.status === 404 || res.redirected) { stopped = true; return null; }  // poll gone / renamed
        if (!res.ok) throw new Error("bad status");
        return res.text();
      })
      .then(function (html) {
        if (!html) return;
        apply(new DOMParser().parseFromString(html, "text/html"));
        delay = INTERVAL;
      })
      .catch(function () {
        delay = Math.min(delay * 2, MAX_INTERVAL);  // back off while offline or failing
      })
      .finally(function () {
        running = false;
        schedule();
      });
  }

  function schedule() {
    window.clearTimeout(timer);
    if (!stopped) timer = window.setTimeout(poll, delay);
  }

  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState === "visible" && Date.now() - lastRun > MIN_GAP) {
      window.clearTimeout(timer);
      poll();
    }
  });

  // Any interaction counts as "still here"; the first one after a pause resumes.
  function touched() {
    lastActivity = Date.now();
    if (paused) {
      paused = false;
      if (Date.now() - lastRun > MIN_GAP) poll(); else schedule();
    }
  }
  ["pointerdown", "pointermove", "keydown", "scroll", "touchstart"].forEach(function (name) {
    document.addEventListener(name, touched, { passive: true });
  });

  schedule();
})();
