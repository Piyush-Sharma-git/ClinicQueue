/* Shared ClinicQueue browser helpers: formatting, toasts, clipboard, and resilient WebSockets */

window.ClinicQueue = (() => {
  function formatToken(num) {
    if (num === null || num === undefined || Number.isNaN(Number(num))) {
      return "—";
    }
    return `#${String(num).padStart(2, "0")}`;
  }

  function parseUtcIso(isoStr) {
    if (!isoStr) return null;
    const hasTz = /([zZ]|[+-]\d{2}:?\d{2})$/.test(isoStr);
    const normalized = hasTz ? isoStr : `${isoStr}Z`;
    const date = new Date(normalized);
    return Number.isNaN(date.getTime()) ? null : date;
  }

  function formatTime(isoStr) {
    const date = parseUtcIso(isoStr);
    if (!date) return "—";
    return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  }

  function formatElapsed(isoStr) {
    const date = parseUtcIso(isoStr);
    if (!date) return "00:00";
    const diffSec = Math.max(0, Math.floor((Date.now() - date.getTime()) / 1000));
    const mins = Math.floor(diffSec / 60);
    const secs = diffSec % 60;
    return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
  }

  function escapeHtml(text) {
    const div = document.createElement("div");
    div.textContent = text ?? "";
    return div.innerHTML;
  }

  function showToast(message, type = "success") {
    const container = document.getElementById("toast-container");
    if (!container) return;

    const variant = ["success", "info", "warning", "error"].includes(type) ? type : "success";

    const el = document.createElement("div");
    el.className = `toast-enter cq-toast is-${variant}`;
    el.innerHTML = `
      <span class="cq-toast-dot" aria-hidden="true"></span>
      <span>${escapeHtml(message)}</span>
    `;
    container.appendChild(el);

    setTimeout(() => {
      el.classList.add("opacity-0", "transition-opacity", "duration-150");
      setTimeout(() => el.remove(), 180);
    }, 3400);
  }

  async function copyToClipboard(text, successMsg = "Copied to clipboard.") {
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
      } else {
        const ta = document.createElement("textarea");
        ta.value = text;
        ta.style.position = "fixed";
        ta.style.left = "-9999px";
        document.body.appendChild(ta);
        ta.focus();
        ta.select();
        document.execCommand("copy");
        ta.remove();
      }
      showToast(successMsg, "success");
      return true;
    } catch (_err) {
      showToast("Unable to copy automatically — please copy manually.", "warning");
      return false;
    }
  }

  function buildWhatsAppShareUrl(phone, text) {
    const encoded = encodeURIComponent(text);
    const digits = (phone || "").replace(/\D/g, "");
    if (digits.length === 10) {
      return `https://wa.me/91${digits}?text=${encoded}`;
    }
    if (digits.length > 10) {
      return `https://wa.me/${digits}?text=${encoded}`;
    }
    return `https://wa.me/?text=${encoded}`;
  }

  async function apiJson(url, options = {}) {
    const resp = await fetch(url, {
      headers: {
        "Content-Type": "application/json",
        ...(options.headers || {}),
      },
      ...options,
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      let detail = data.detail || "Something went wrong. Please try again.";
      if (Array.isArray(detail) && detail.length > 0) {
        detail = detail.map((d) => d.msg || JSON.stringify(d)).join(", ");
      }
      throw new Error(detail);
    }
    return data;
  }

  function connectLiveSocket({ wsPath, pollUrl, onData, onStatus }) {
    let ws = null;
    let pollTimer = null;
    let reconnectTimer = null;
    let heartbeatTimer = null;
    let retryDelay = 1500;
    let closedByUser = false;

    const updateStatus = (connected) => {
      if (typeof onStatus === "function") onStatus(connected);
    };

    const startPollingFallback = () => {
      if (pollTimer || !pollUrl) return;
      pollTimer = setInterval(async () => {
        try {
          const fresh = await apiJson(pollUrl, { method: "GET" });
          onData(fresh);
        } catch (_err) {
          // Next 3s cycle retries automatically
        }
      }, 3000);
    };

    const stopPollingFallback = () => {
      if (pollTimer) {
        clearInterval(pollTimer);
        pollTimer = null;
      }
    };

    const connect = () => {
      if (closedByUser) return;
      const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
      const wsUrl = `${protocol}//${window.location.host}${wsPath}`;

      try {
        ws = new WebSocket(wsUrl);
      } catch (_err) {
        updateStatus(false);
        startPollingFallback();
        return;
      }

      ws.onopen = () => {
        retryDelay = 1500;
        updateStatus(true);
        stopPollingFallback();
        heartbeatTimer = setInterval(() => {
          if (ws && ws.readyState === WebSocket.OPEN) {
            ws.send("ping");
          }
        }, 25000);
      };

      ws.onmessage = (event) => {
        try {
          const payload = JSON.parse(event.data);
          onData(payload);
        } catch (_err) {
          // Ignore malformed frame
        }
      };

      ws.onclose = () => {
        if (heartbeatTimer) {
          clearInterval(heartbeatTimer);
          heartbeatTimer = null;
        }
        updateStatus(false);
        startPollingFallback();
        if (!closedByUser) {
          reconnectTimer = setTimeout(connect, retryDelay);
          retryDelay = Math.min(retryDelay * 1.5, 6000);
        }
      };

      ws.onerror = () => {
        if (ws) ws.close();
      };
    };

    connect();

    return () => {
      closedByUser = true;
      stopPollingFallback();
      if (reconnectTimer) clearTimeout(reconnectTimer);
      if (heartbeatTimer) clearInterval(heartbeatTimer);
      if (ws) ws.close();
    };
  }

  return {
    formatToken,
    formatTime,
    formatElapsed,
    escapeHtml,
    showToast,
    copyToClipboard,
    buildWhatsAppShareUrl,
    apiJson,
    connectLiveSocket,
  };
})();
