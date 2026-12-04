(function attachCapturePolicy(root, factory) {
  const api = factory();
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  if (root) root.EDMCapturePolicy = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function createCapturePolicy() {
  const FRESH_DOWNLOAD_MS = 15 * 1000;

  function isFreshDownload(item, at = Date.now(), maxAgeMs = FRESH_DOWNLOAD_MS) {
    const started = Date.parse(String(item && item.startTime || ""));
    if (!Number.isFinite(started)) return true;
    return at - started <= maxAgeMs;
  }

  return { FRESH_DOWNLOAD_MS, isFreshDownload };
});
