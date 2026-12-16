/**
 * Auto-updates KPI cards and the recent entries table on the Dashboard page.
 */
(function () {
  const tableBody = document.getElementById("recent-entries-body");
  const statTotal = document.getElementById("stat-total");
  const statWithin = document.getElementById("stat-within");
  const statAbove = document.getElementById("stat-above");
  const statUncertain = document.getElementById("stat-uncertain");

  if (!tableBody && !statTotal) return;

  function badgeClass(result) {
    if (result === "WITHIN_LIMIT") return "badge badge-within";
    if (result === "ABOVE_LIMIT") return "badge badge-above";
    return "badge badge-uncertain";
  }

  function escapeHtml(text) {
    const div = document.createElement("div");
    div.textContent = text == null ? "" : String(text);
    return div.innerHTML;
  }

  window.addEventListener("hairmonitor:status", (event) => {
    const data = event.detail;
    if (!data) return;

    if (data.stats) {
      if (statTotal) statTotal.textContent = String(data.stats.total ?? 0);
      if (statWithin) statWithin.textContent = String(data.stats.within_limit ?? 0);
      if (statAbove) statAbove.textContent = String(data.stats.above_limit ?? 0);
      if (statUncertain) statUncertain.textContent = String(data.stats.uncertain ?? 0);
    }

    if (tableBody && Array.isArray(data.recent_entries)) {
      if (data.recent_entries.length === 0) {
        tableBody.innerHTML =
          '<tr><td colspan="6" style="text-align:center;color:#64748b;padding:1.4rem;">No entry records captured yet.</td></tr>';
        return;
      }

      tableBody.innerHTML = data.recent_entries
        .map((entry) => {
          const thumbHtml = entry.image_exists
            ? `<img class="thumb-img" src="/captures/${entry.id}" alt="Capture ${escapeHtml(entry.entry_code)}" onerror="this.src='/static/images/missing-capture.svg'">`
            : `<img class="thumb-img" src="/static/images/missing-capture.svg" alt="Missing capture">`;

          return `
            <tr>
              <td><strong>${escapeHtml(entry.entry_code)}</strong></td>
              <td>${escapeHtml(entry.entry_date)}</td>
              <td>${escapeHtml(entry.entry_time)}</td>
              <td>${thumbHtml}</td>
              <td><span class="${badgeClass(entry.result)}">${escapeHtml(entry.result_label)}</span></td>
              <td><a class="btn btn-sm" href="/entries/${entry.id}">Details</a></td>
            </tr>
          `;
        })
        .join("");
    }
  });
})();
