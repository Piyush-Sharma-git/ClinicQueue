/* Patient Live Tracker page logic (/track/{token_id}) */

(() => {
  const CQ = window.ClinicQueue;
  const tokenId = window.TRACK_TOKEN_ID;

  const statusBanner = document.getElementById("status-banner");
  const bannerIcon = document.getElementById("banner-icon");
  const bannerTitle = document.getElementById("banner-title");
  const bannerSubtitle = document.getElementById("banner-subtitle");

  const yourTokenNum = document.getElementById("your-token-number");
  const patientNameLabel = document.getElementById("patient-name-label");
  const tokenStatusChip = document.getElementById("token-status-chip");
  const currentlyServing = document.getElementById("currently-serving");
  const patientsAhead = document.getElementById("patients-ahead");
  const estWaitMins = document.getElementById("est-wait-mins");
  const avgConsult = document.getElementById("avg-consult");
  const lastUpdated = document.getElementById("last-updated");

  const cancelBtn = document.getElementById("cancel-token-btn");
  const rebookLink = document.getElementById("rebook-link");
  const copyLinkBtn = document.getElementById("copy-tracker-link");

  const cancelModal = document.getElementById("cancel-modal");
  const cancelDismiss = document.getElementById("cancel-modal-dismiss");
  const cancelConfirm = document.getElementById("cancel-modal-confirm");

  const liveDot = document.getElementById("live-dot");
  const liveLabel = document.getElementById("live-label");

  let lastBannerType = null;

  const BANNER_STYLES = {
    turn: { className: "is-turn", icon: "✓" },
    alert_25m: { className: "is-alert", icon: "!" },
    next: { className: "is-next", icon: "↗" },
    paused: { className: "is-paused", icon: "Ⅱ" },
    held: { className: "is-held", icon: "…" },
    cancelled: { className: "is-cancelled", icon: "×" },
    completed: { className: "is-completed", icon: "✓" },
    closed: { className: "is-closed", icon: "×" },
    waiting: { className: "is-waiting", icon: "·" },
  };

  function statusChipClass(status) {
    switch (status) {
      case "IN_CONSULTATION":
        return "cq-badge-open";
      case "WAITING":
        return "cq-badge-waiting";
      case "HELD":
        return "cq-badge-paused";
      case "COMPLETED":
        return "cq-badge-neutral";
      case "CANCELLED":
        return "cq-badge-closed";
      default:
        return "cq-badge-neutral";
    }
  }

  function renderTracker(state) {
    if (!state || !state.token || !state.clinic) return;
    const t = state.token;
    const c = state.clinic;

    const style = BANNER_STYLES[state.banner_type] || BANNER_STYLES.waiting;
    statusBanner.className = `cq-tracker-banner ${style.className}`;
    bannerIcon.textContent = style.icon;
    bannerTitle.textContent = state.banner_title;
    bannerSubtitle.textContent = state.banner_subtitle;
    bannerSubtitle.className = "cq-banner-subtitle";

    if (lastBannerType && lastBannerType !== state.banner_type) {
      if (state.banner_type === "alert_25m") {
        CQ.showToast("Get Ready! Your turn is coming up soon.", "warning");
      } else if (state.banner_type === "turn") {
        CQ.showToast("It's Your Turn! Please walk inside.", "success");
      } else if (state.banner_type === "paused") {
        CQ.showToast("Queue paused by clinic.", "warning");
      }
    }
    lastBannerType = state.banner_type;

    yourTokenNum.textContent = CQ.formatToken(t.token_number);
    patientNameLabel.textContent = t.patient_name;
    tokenStatusChip.textContent = t.status.replace("_", " ");
    tokenStatusChip.className = `cq-status-chip ${statusChipClass(t.status)}`;

    currentlyServing.textContent = CQ.formatToken(c.current_token_number);

    if (t.status === "WAITING" || t.status === "IN_CONSULTATION") {
      patientsAhead.textContent = t.patients_ahead !== null ? String(t.patients_ahead) : "—";
      estWaitMins.textContent = t.est_wait_mins !== null ? `${t.est_wait_mins} min` : "—";
    } else {
      patientsAhead.textContent = "—";
      estWaitMins.textContent = "—";
    }

    avgConsult.textContent = `${c.avg_consult_mins} min`;
    lastUpdated.textContent = new Date().toLocaleTimeString([], {
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
    });

    if (state.can_cancel) {
      cancelBtn.classList.remove("hidden");
    } else {
      cancelBtn.classList.add("hidden");
    }

    if (t.status === "CANCELLED" || t.status === "COMPLETED") {
      rebookLink.classList.remove("hidden");
    } else {
      rebookLink.classList.add("hidden");
    }
  }

  if (window.INITIAL_TRACKER_STATE) {
    renderTracker(window.INITIAL_TRACKER_STATE);
  }

  CQ.connectLiveSocket({
    wsPath: `/ws/track/${tokenId}`,
    pollUrl: `/api/track/${tokenId}`,
    onData: renderTracker,
    onStatus: (connected) => {
      if (connected) {
        liveDot.className = "cq-live-dot is-connected";
        liveLabel.textContent = "Live";
      } else {
        liveDot.className = "cq-live-dot is-syncing";
        liveLabel.textContent = "Syncing (3s)";
      }
    },
  });

  // Cancel token modal
  function openCancelModal() {
    cancelModal.classList.remove("hidden");
    cancelModal.classList.add("flex");
  }

  function closeCancelModal() {
    cancelModal.classList.add("hidden");
    cancelModal.classList.remove("flex");
  }

  cancelBtn.addEventListener("click", openCancelModal);
  cancelDismiss.addEventListener("click", closeCancelModal);
  cancelModal.addEventListener("click", (e) => {
    if (e.target === cancelModal) closeCancelModal();
  });

  cancelConfirm.addEventListener("click", async () => {
    cancelConfirm.disabled = true;
    cancelConfirm.textContent = "Cancelling...";
    try {
      const updated = await CQ.apiJson(`/api/track/${tokenId}/cancel`, { method: "POST" });
      renderTracker(updated);
      closeCancelModal();
      CQ.showToast("Your token has been cancelled.", "info");
    } catch (err) {
      CQ.showToast(err.message, "error");
    } finally {
      cancelConfirm.disabled = false;
      cancelConfirm.textContent = "Yes, Cancel";
    }
  });

  copyLinkBtn.addEventListener("click", () => {
    CQ.copyToClipboard(window.location.href, "Tracking link copied.");
  });
})();
