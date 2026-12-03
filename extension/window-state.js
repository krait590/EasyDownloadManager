(function attachWindowState(root, factory) {
  const api = factory();
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  if (root) root.EDMWindowState = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function createWindowState() {
  function hasVisibleNormalWindow(windows) {
    return (Array.isArray(windows) ? windows : []).some((item) => {
      if (!item || item.state === "minimized") return false;
      return !item.type || item.type === "normal";
    });
  }

  return { hasVisibleNormalWindow };
});
