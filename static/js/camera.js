/**
 * Live camera control and real-time status polling for Dashboard and Monitoring pages.
 */
(function () {
  const root = document.getElementById("camera-workspace");
  if (!root) return;

  const csrfToken = document.querySelector('meta[name="csrf-token"]')?.getAttribute("content") || "";
  const startBtn = document.getElementById("btn-start-camera");
  const checkBtn = document.getElementById("btn-check-capture");
  const stopBtn = document.getElementById("btn-stop-camera");
  const scanBtn = document.getElementById("btn-scan-cameras");
  const cameraSelect = document.getElementById("camera-index-select");
  const debugToggle = document.getElementById("toggle-debug-mode");

  let checkInFlight = false;

  const statusBadge = document.getElementById("camera-status-badge");
  const detectionText = document.getElementById("detection-status-text");
  const cooldownBadge = document.getElementById("cooldown-badge");
  const errorBox = document.getElementById("camera-error-alert");

  const latestImg = document.getElementById("latest-capture-img");
  const latestEmpty = document.getElementById("latest-capture-empty");
  const latestCode = document.getElementById("latest-entry-code");
  const latestResult = document.getElementById("latest-entry-result");
  const latestTime = document.getElementById("latest-entry-time");
  const latestRatio = document.getElementById("latest-entry-ratio");
  const latestConfidence = document.getElementById("latest-entry-confidence");
  const latestDetailLink = document.getElementById("latest-entry-link");

  function resultBadgeClass(result) {
    if (result === "WITHIN_LIMIT") return "badge badge-within";
    if (result === "ABOVE_LIMIT") return "badge badge-above";
    return "badge badge-uncertain";
  }

  function showError(msg) {
    if (!errorBox) return;
    if (msg) {
      errorBox.textContent = msg;
      errorBox.style.display = "block";
    } else {
      errorBox.textContent = "";
      errorBox.style.display = "none";
    }
  }

  function updateCameraUI(cam) {
    if (!cam) return;
    if (statusBadge) {
      if (cam.status === "running") {
        statusBadge.className = "badge badge-within";
        statusBadge.textContent = `Connected (${cam.camera_id})`;
      } else if (cam.status === "error") {
        statusBadge.className = "badge badge-above";
        statusBadge.textContent = "Camera Error";
      } else if (cam.status === "starting") {
        statusBadge.className = "badge badge-info";
        statusBadge.textContent = "Starting...";
      } else {
        statusBadge.className = "badge badge-neutral";
        statusBadge.textContent = "Stopped";
      }
    }

    if (startBtn) startBtn.disabled = Boolean(cam.running);
    if (stopBtn) stopBtn.disabled = !Boolean(cam.running);
    if (checkBtn && !checkInFlight) checkBtn.disabled = !Boolean(cam.running);
    if (detectionText) detectionText.textContent = cam.detection_status || "Idle";

    if (cooldownBadge) {
      if (cam.running && cam.person_present) {
        cooldownBadge.className = "badge badge-within";
        cooldownBadge.textContent = "Person Ready — Click Check";
      } else if (cam.running) {
        cooldownBadge.className = "badge badge-info";
        cooldownBadge.textContent = "Manual Check Mode";
      } else {
        cooldownBadge.className = "badge badge-neutral";
        cooldownBadge.textContent = "Standby";
      }
    }

    showError(cam.error_message || "");
  }

  function updateLatestCapture(entry) {
    if (!entry) return;
    if (latestImg) {
      if (entry.image_exists) {
        latestImg.src = `/captures/${entry.id}?t=${encodeURIComponent(entry.timestamp)}`;
        latestImg.style.display = "block";
        if (latestEmpty) latestEmpty.style.display = "none";
      } else {
        latestImg.style.display = "none";
        if (latestEmpty) latestEmpty.style.display = "block";
      }
    }
    if (latestCode) latestCode.textContent = entry.entry_code;
    if (latestTime) latestTime.textContent = `${entry.entry_date} ${entry.entry_time}`;
    if (latestRatio) {
      latestRatio.textContent =
        entry.hair_ratio !== null && entry.hair_ratio !== undefined
          ? Number(entry.hair_ratio).toFixed(2)
          : "N/A";
    }
    if (latestConfidence) {
      latestConfidence.textContent = `${Math.round(Number(entry.confidence || 0) * 100)}%`;
    }
    if (latestResult) {
      latestResult.className = resultBadgeClass(entry.result);
      latestResult.textContent = entry.result_label;
    }
    if (latestDetailLink) {
      latestDetailLink.href = `/entries/${entry.id}`;
      latestDetailLink.style.display = "inline-flex";
    }
  }

  async function postJson(url, body) {
    const res = await fetch(url, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": csrfToken,
      },
      body: JSON.stringify(body || {}),
    });
    const data = await res.json().catch(() => ({}));
    return { ok: res.ok, status: res.status, data };
  }

  if (startBtn) {
    startBtn.addEventListener("click", async () => {
      startBtn.disabled = true;
      showError("");
      const selectedIdx = cameraSelect ? Number(cameraSelect.value) : null;
      const resp = await postJson("/api/camera/start", { camera_index: selectedIdx });
      if (resp.data.camera) updateCameraUI(resp.data.camera);
      if (!resp.ok || !resp.data.ok) {
        showError(resp.data.message || "Failed to start webcam.");
      }
    });
  }

  if (stopBtn) {
    stopBtn.addEventListener("click", async () => {
      stopBtn.disabled = true;
      const resp = await postJson("/api/camera/stop", {});
      if (resp.data.camera) updateCameraUI(resp.data.camera);
    });
  }

  if (checkBtn) {
    checkBtn.addEventListener("click", async () => {
      if (checkInFlight) return;
      checkInFlight = true;
      checkBtn.disabled = true;
      checkBtn.textContent = "Checking...";
      showError("");
      try {
        const resp = await postJson("/api/camera/check", {});
        if (resp.data.camera) updateCameraUI(resp.data.camera);
        if (!resp.ok || !resp.data.ok) {
          showError(resp.data.message || "Unable to check current camera frame.");
        } else {
          if (resp.data.entry) updateLatestCapture(resp.data.entry);
          window.dispatchEvent(new CustomEvent("hairmonitor:status", { detail: resp.data }));
        }
      } catch (_err) {
        showError("Request failed while checking camera frame.");
      } finally {
        checkInFlight = false;
        checkBtn.textContent = "Check";
        if (stopBtn) checkBtn.disabled = stopBtn.disabled;
      }
    });
  }

  if (debugToggle) {
    debugToggle.addEventListener("change", async () => {
      await postJson("/api/camera/debug", { enabled: debugToggle.checked });
    });
  }

  if (scanBtn && cameraSelect) {
    scanBtn.addEventListener("click", async () => {
      scanBtn.disabled = true;
      scanBtn.textContent = "Scanning...";
      try {
        const res = await fetch("/api/camera/devices");
        const data = await res.json();
        if (data.ok && Array.isArray(data.devices) && data.devices.length > 0) {
          const currentVal = cameraSelect.value;
          cameraSelect.innerHTML = "";
          data.devices.forEach((dev) => {
            const opt = document.createElement("option");
            opt.value = String(dev.index);
            opt.textContent = dev.label;
            if (String(dev.index) === currentVal) opt.selected = true;
            cameraSelect.appendChild(opt);
          });
          showError("");
        } else {
          showError("No active webcam devices were found during scan. Verify your camera connection and Windows privacy permissions.");
        }
      } catch (err) {
        showError("Could not scan camera devices.");
      } finally {
        scanBtn.disabled = false;
        scanBtn.textContent = "Detect Cameras";
      }
    });
  }

  async function pollStatus() {
    try {
      const res = await fetch("/api/dashboard/status", { cache: "no-store" });
      if (res.status === 401) {
        window.location.href = "/login";
        return;
      }
      const data = await res.json();
      if (!data.ok) return;

      updateCameraUI(data.camera);

      if (data.camera && data.camera.latest_entry) {
        updateLatestCapture(data.camera.latest_entry);
      } else if (Array.isArray(data.recent_entries) && data.recent_entries.length > 0) {
        updateLatestCapture(data.recent_entries[0]);
      }

      // Notify dashboard updater if present on the page
      window.dispatchEvent(new CustomEvent("hairmonitor:status", { detail: data }));
    } catch (_err) {
      // Ignore transient polling interruptions
    }
  }

  pollStatus();
  setInterval(pollStatus, 1500);
})();
