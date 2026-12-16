/**
 * Multi-select, Select All, bulk actions (delete / export), and accessible confirmation dialog.
 */
(function () {
  const dialog = document.getElementById("delete-confirm-dialog");
  const form = document.getElementById("delete-confirm-form");
  const messageEl = document.getElementById("delete-confirm-message");
  const cancelBtn = document.getElementById("delete-cancel-btn");
  const bulkIdsContainer = document.getElementById("delete-bulk-ids");

  const selectAllBox = document.getElementById("select-all-entries");
  const rowBoxes = Array.from(document.querySelectorAll(".entry-select-checkbox"));
  const selectedCountBadge = document.getElementById("selected-count-badge");
  const bulkDeleteBtn = document.getElementById("btn-bulk-delete");
  const bulkExcelBtn = document.getElementById("btn-bulk-excel");
  const bulkPdfBtn = document.getElementById("btn-bulk-pdf");
  const bulkExportForm = document.getElementById("bulk-export-form");
  const bulkExportFormat = document.getElementById("bulk-export-format");
  const bulkExportIds = document.getElementById("bulk-export-ids");

  function openConfirm(actionUrl, messageText, selectedIds) {
    if (!dialog || !form) return;
    form.setAttribute("action", actionUrl);
    if (messageEl) messageEl.textContent = messageText;
    if (bulkIdsContainer) {
      bulkIdsContainer.innerHTML = "";
      (selectedIds || []).forEach((id) => {
        const input = document.createElement("input");
        input.type = "hidden";
        input.name = "entry_ids";
        input.value = String(id);
        bulkIdsContainer.appendChild(input);
      });
    }
    if (typeof dialog.showModal === "function") {
      dialog.showModal();
    } else if (window.confirm(messageText)) {
      form.submit();
    }
  }

  // Single-row delete buttons (History & Detail pages)
  document.querySelectorAll("[data-delete-url]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const url = btn.getAttribute("data-delete-url");
      const code = btn.getAttribute("data-entry-code") || "this entry";
      if (!url) return;
      openConfirm(
        url,
        `Are you sure you want to permanently delete ${code} and its captured photograph? This action cannot be undone.`,
        []
      );
    });
  });

  if (cancelBtn && dialog) {
    cancelBtn.addEventListener("click", () => dialog.close());
  }

  function getSelectedIds() {
    return rowBoxes.filter((cb) => cb.checked).map((cb) => cb.value);
  }

  function syncSelectionUI() {
    const selected = getSelectedIds();
    const total = rowBoxes.length;

    if (selectAllBox) {
      selectAllBox.checked = total > 0 && selected.length === total;
      selectAllBox.indeterminate = selected.length > 0 && selected.length < total;
    }

    if (selectedCountBadge) {
      selectedCountBadge.textContent = `${selected.length} selected`;
    }

    const hasSelection = selected.length > 0;
    if (bulkDeleteBtn) bulkDeleteBtn.disabled = !hasSelection;
    if (bulkExcelBtn) bulkExcelBtn.disabled = !hasSelection;
    if (bulkPdfBtn) bulkPdfBtn.disabled = !hasSelection;
  }

  if (selectAllBox) {
    selectAllBox.addEventListener("change", () => {
      const checked = selectAllBox.checked;
      rowBoxes.forEach((cb) => {
        cb.checked = checked;
      });
      syncSelectionUI();
    });
  }

  rowBoxes.forEach((cb) => {
    cb.addEventListener("change", syncSelectionUI);
  });

  if (bulkDeleteBtn) {
    bulkDeleteBtn.addEventListener("click", () => {
      const selected = getSelectedIds();
      if (selected.length === 0) return;
      const bulkUrl = bulkDeleteBtn.getAttribute("data-bulk-delete-url");
      if (!bulkUrl) return;
      openConfirm(
        bulkUrl,
        `Are you sure you want to permanently delete ${selected.length} selected entry record(s) and their captured photographs? This action cannot be undone.`,
        selected
      );
    });
  }

  function submitBulkExport(format) {
    const selected = getSelectedIds();
    if (selected.length === 0 || !bulkExportForm || !bulkExportIds || !bulkExportFormat) return;
    bulkExportFormat.value = format;
    bulkExportIds.innerHTML = "";
    selected.forEach((id) => {
      const input = document.createElement("input");
      input.type = "hidden";
      input.name = "entry_ids";
      input.value = String(id);
      bulkExportIds.appendChild(input);
    });
    bulkExportForm.submit();
  }

  if (bulkExcelBtn) {
    bulkExcelBtn.addEventListener("click", () => submitBulkExport("excel"));
  }
  if (bulkPdfBtn) {
    bulkPdfBtn.addEventListener("click", () => submitBulkExport("pdf"));
  }

  syncSelectionUI();
})();
