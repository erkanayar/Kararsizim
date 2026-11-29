// Progressive enhancement for the poll form: add/remove choice inputs (2-5).
(function () {
  const MIN = 2;
  const MAX = 5;
  const list = document.getElementById("choice-list");
  const addBtn = document.getElementById("add-choice");
  if (!list || !addBtn) return;

  function rows() {
    return list.querySelectorAll(".choice-row");
  }

  function refresh() {
    const all = rows();
    addBtn.hidden = all.length >= MAX;
    all.forEach(function (row, i) {
      const input = row.querySelector("input");
      input.placeholder = "Seçenek " + (i + 1);
      input.setAttribute("aria-label", "Seçenek " + (i + 1));
      row.querySelector(".remove-choice").hidden = all.length <= MIN;
    });
  }

  addBtn.addEventListener("click", function () {
    if (rows().length >= MAX) return;
    const row = rows()[0].cloneNode(true);
    row.querySelector("input").value = "";
    list.appendChild(row);
    refresh();
    row.querySelector("input").focus();
  });

  list.addEventListener("click", function (event) {
    const btn = event.target.closest(".remove-choice");
    if (!btn || rows().length <= MIN) return;
    btn.closest(".choice-row").remove();
    refresh();
  });

  refresh();
})();
