// Dashboard behaviour. Values are inserted with textContent only, never innerHTML,
// so text from audit logs can never run as HTML or script.
(function () {
  "use strict";
  const form = document.getElementById("search");
  const tbody = document.querySelector("#results tbody");
  const status = document.getElementById("status");
  const exportLink = document.getElementById("export");
  const columns = ["transaction_id", "event_date", "account_id", "action_type", "amount",
                   "user_id", "source_file"];

  function mode() {
    return form.querySelector("input[name=mode]:checked").value;
  }

  function showFieldsForMode() {
    const current = mode();
    form.querySelectorAll("[data-mode]").forEach(function (el) {
      el.hidden = el.dataset.mode.split(" ").indexOf(current) === -1;
    });
  }

  function params() {
    const p = new URLSearchParams();
    const current = mode();
    p.set("mode", current);
    new FormData(form).forEach(function (value, key) {
      if (key === "mode" || typeof value !== "string" || !value.trim()) return;
      const field = form.querySelector("[name=" + key + "]").closest("[data-mode]");
      if (field && field.hidden) return;
      p.set(key, value.trim());
    });
    return p;
  }

  function formatAmount(value) {
    if (value === null || value === undefined) return "";
    return Math.round(value * 100) === value * 100 ? value.toFixed(2) : String(value);
  }

  function message(text, isError) {
    status.textContent = text;
    status.classList.toggle("error", Boolean(isError));
  }

  function render(records) {
    tbody.replaceChildren();
    if (!records.length) {
      const row = tbody.insertRow();
      const cell = row.insertCell();
      cell.colSpan = columns.length;
      cell.className = "muted";
      cell.textContent = "No matching records.";
      return;
    }
    records.forEach(function (record) {
      const row = tbody.insertRow();
      columns.forEach(function (column) {
        const cell = row.insertCell();
        if (column === "amount") {
          cell.className = "num";
          cell.textContent = formatAmount(record.amount);
        } else {
          if (column === "transaction_id" || column === "event_date") cell.className = "mono";
          cell.textContent = record[column] === null ? "" : record[column];
        }
      });
    });
  }

  async function runSearch(event) {
    event.preventDefault();
    const p = params();
    message("Searching…");
    exportLink.setAttribute("aria-disabled", "true");
    try {
      const response = await fetch("/api/search?" + p.toString());
      const body = await response.json();
      if (!response.ok) throw new Error(body.error || "Search failed");
      render(body.records);
      const note = body.truncated ? " (showing the first " + body.limit + "; export gets all)" : "";
      message(body.count + " record" + (body.count === 1 ? "" : "s") + " in " +
              body.elapsed_ms + " ms" + note);
      exportLink.href = "/api/export?" + p.toString();
      exportLink.setAttribute("aria-disabled", "false");
    } catch (err) {
      message(err.message, true);
    }
  }

  form.querySelectorAll("input[name=mode]").forEach(function (radio) {
    radio.addEventListener("change", showFieldsForMode);
  });
  form.addEventListener("submit", runSearch);
  showFieldsForMode();
})();
