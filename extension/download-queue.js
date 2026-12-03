(function attachDownloadQueue(root, factory) {
  const api = factory();
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  if (root) root.EDMDownloadQueue = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function createDownloadQueue() {
  const PENDING_TTL_MS = 3 * 60 * 1000;
  const FALLBACK_TTL_MS = 30 * 1000;
  const MAX_PENDING = 100;

  function normalizeUrl(value) {
    try {
      const parsed = new URL(String(value || ""));
      parsed.hash = "";
      return parsed.href;
    } catch (_) {
      return String(value || "").trim();
    }
  }

  function captureKey(entry) {
    const filename = String(entry && entry.filename || "").trim().toLowerCase();
    return `${normalizeUrl(entry && entry.url)}\n${filename}`;
  }

  function reconcilePending(raw, at = Date.now(), ttlMs = PENDING_TTL_MS,
                            maxPending = MAX_PENDING) {
    const rows = [];
    for (const [id, value] of Object.entries(raw || {})) {
      if (!value || typeof value !== "object") continue;
      const createdAt = Number(value.createdAt || 0);
      if (!Number.isFinite(createdAt) || createdAt < at - ttlMs) continue;
      rows.push([id, { ...value, createdAt }]);
    }
    rows.sort((a, b) => a[1].createdAt - b[1].createdAt);
    const unique = new Map();
    for (const [id, value] of rows) unique.set(captureKey(value), [id, value]);
    return Object.fromEntries(
      Array.from(unique.values())
        .sort((a, b) => b[1].createdAt - a[1].createdAt)
        .slice(0, maxPending)
    );
  }

  function markFallback(raw, url, at = Date.now(), ttlMs = FALLBACK_TTL_MS) {
    const result = {};
    for (const [key, value] of Object.entries(raw || {})) {
      const createdAt = Number(value && value.createdAt || 0);
      if (Number.isFinite(createdAt) && createdAt >= at - ttlMs) {
        result[key] = { createdAt };
      }
    }
    const key = normalizeUrl(url);
    if (key) result[key] = { createdAt: at };
    return result;
  }

  function claimFallback(raw, item, at = Date.now(), ttlMs = FALLBACK_TTL_MS) {
    const fallbacks = { ...(raw || {}) };
    const keys = new Set([
      normalizeUrl(item && item.url),
      normalizeUrl(item && item.finalUrl)
    ].filter(Boolean));
    for (const key of keys) {
      const marker = fallbacks[key];
      const createdAt = Number(marker && marker.createdAt || 0);
      if (Number.isFinite(createdAt) && createdAt >= at - ttlMs) {
        delete fallbacks[key];
        return { owned: true, fallbacks };
      }
    }
    for (const [key, value] of Object.entries(fallbacks)) {
      const createdAt = Number(value && value.createdAt || 0);
      if (!Number.isFinite(createdAt) || createdAt < at - ttlMs) {
        delete fallbacks[key];
      }
    }
    return { owned: false, fallbacks };
  }

  function canonicalCaptureId(response, fallbackId) {
    const capture = response && response.capture;
    return String(
      (capture && capture.capture_id) ||
      (response && response.capture_id) ||
      fallbackId ||
      ""
    );
  }

  return {
    PENDING_TTL_MS,
    FALLBACK_TTL_MS,
    MAX_PENDING,
    normalizeUrl,
    captureKey,
    reconcilePending,
    markFallback,
    claimFallback,
    canonicalCaptureId
  };
});
