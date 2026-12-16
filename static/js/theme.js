/**
 * Light / Dark theme switcher persisted in browser localStorage.
 */
(function () {
  const STORAGE_KEY = "hairmonitor-theme";
  const toggleBtn = document.getElementById("theme-toggle-btn");

  function currentTheme() {
    return document.documentElement.getAttribute("data-theme") === "dark" ? "dark" : "light";
  }

  function applyTheme(theme) {
    const isDark = theme === "dark";
    if (isDark) {
      document.documentElement.setAttribute("data-theme", "dark");
    } else {
      document.documentElement.removeAttribute("data-theme");
    }
    try {
      localStorage.setItem(STORAGE_KEY, theme);
    } catch (_err) {
      // Ignore storage restrictions
    }
    if (toggleBtn) {
      toggleBtn.setAttribute("aria-pressed", String(isDark));
      toggleBtn.textContent = isDark ? "Light Mode" : "Dark Mode";
    }
  }

  applyTheme(currentTheme());

  if (toggleBtn) {
    toggleBtn.addEventListener("click", () => {
      const next = currentTheme() === "dark" ? "light" : "dark";
      applyTheme(next);
    });
  }
})();
