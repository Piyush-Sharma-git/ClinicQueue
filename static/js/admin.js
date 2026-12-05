/* Receptionist / Clinic Admin Dashboard logic (/admin/{clinic_slug}) */

(() => {
  const CQ = window.ClinicQueue;
  const slug = window.CLINIC_SLUG;

  let currentState = window.INITIAL_CLINIC_STATE || null;
  let activeTab = "active";
  let latestShareTarget = null;
  let prevNotificationCount = currentState ? (currentState.notifications || []).length : 0;

  const statusBadge = document.getElementById("admin-status-badge");
  const headerAvgMins = document.getElementById("header-avg-mins");
  const pauseResumeBtn = document.getElementById("pause-resume-btn");
  const openCloseBtn = document.getElementById("open-close-btn");
  const toggleLogsBtn = document.getElementById("toggle-logs-btn");
  const logsCountBadge = document.getElementById("logs-count-badge");

  const liveDot = document.getElementById("live-dot");
  const liveLabel = document.getElementById("live-label");

  const pauseBanner = document.getElementById("admin-pause-banner");
  const pauseBannerTitle = document.getElementById("admin-pause-title");
  const pauseBannerSub = document.getElementById("admin-pause-sub");
  const bannerResumeBtn = document.getElementById("banner-resume-btn");

  const kpiWaiting = document.getElementById("kpi-waiting");
  const kpiCompleted = document.getElementById("kpi-completed");
  const kpiAvgMins = document.getElementById("kpi-avg-mins");
  const nowServingToken = document.getElementById("now-serving-token");
  const nowServingName = document.getElementById("now-serving-name");
  const nowServingMeta = document.getElementById("now-serving-meta");
  const nowServingElapsed = document.getElementById("now-serving-elapsed");

  const nextPatientBtn = document.getElementById("next-patient-btn");
  const nextPatientLabel = document.getElementById("next-patient-label");
  const holdCurrentBtn = document.getElementById("hold-current-btn");

  const walkinForm = document.getElementById("walkin-form");
  const walkinNameInput = document.getElementById("walkin-name");
  const walkinPhoneInput = document.getElementById("walkin-phone");
  const walkinSubmitBtn = document.getElementById("walkin-submit-btn");
  const walkinError = document.getElementById("walkin-error");
  const shareBoxKicker = document.getElementById("share-box-kicker");
  const shareBoxLabel = document.getElementById("share-box-label");
  const copyShareBtn = document.getElementById("copy-share-link-btn");
  const openWaShareBtn = document.getElementById("open-wa-share-btn");

  const heldStrip = document.getElementById("held-strip");
  const heldStripCount = document.getElementById("held-strip-count");
  const heldStripList = document.getElementById("held-strip-list");
  const queueList = document.getElementById("queue-list");

  const tabCountActive = document.getElementById("tab-count-active");
  const tabCountWaiting = document.getElementById("tab-count-waiting");
  const tabCountHeld = document.getElementById("tab-count-held");
  const tabCountDone = document.getElementById("tab-count-done");
  const tabCountAll = document.getElementById("tab-count-all");

  const pauseModal = document.getElementById("pause-modal");
  const pauseReasonInput = document.getElementById("pause-reason-input");
  const pauseCancelBtn = document.getElementById("pause-cancel-btn");
  const pauseConfirmBtn = document.getElementById("pause-confirm-btn");

  const logsBackdrop = document.getElementById("logs-drawer-backdrop");
  const closeLogsBtn = document.getElementById("close-logs-btn");
  const logsList = document.getElementById("logs-list");
  const resetDemoBtn = document.getElementById("admin-reset-demo-btn");

  function statusBadgeClass(status) {
    if (status === "OPEN") return "cq-badge-open";
    if (status === "PAUSED") return "cq-badge-paused";
    return "cq-badge-closed";
  }

  function tokenStatusBadgeClass(status) {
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

  function getSharePayload(token) {
    if (token) {
      const msg = `Hi ${token.patient_name}, track your live queue status for Token ${CQ.formatToken(token.token_number)} at ${currentState.clinic.name}: ${token.track_url}`;
      return {
        kicker: "Walk-In Added — Ready to Share",
        label: `Token ${CQ.formatToken(token.token_number)} · ${token.patient_name}`,
        phone: token.phone,
        text: msg,
        url: token.track_url,
      };
    }
    const bookUrl = window.CLINIC_BOOK_URL || `${window.location.origin}/book/${slug}`;
    return {
      kicker: "Quick Share Link",
      label: "Clinic booking link for phone callers",
      phone: null,
      text: `Book your live queue token for ${currentState.clinic.name} (${currentState.clinic.doctor_name}): ${bookUrl}`,
      url: bookUrl,
    };
  }

  function updateShareCard(token = null) {
    const target = getSharePayload(token || latestShareTarget);
    shareBoxKicker.textContent = target.kicker;
    shareBoxLabel.textContent = target.label;
    openWaShareBtn.href = CQ.buildWhatsAppShareUrl(target.phone, target.text);
  }

  function renderHeldStrip(tokens) {
    const heldTokens = tokens.filter((t) => t.status === "HELD");
    if (heldTokens.length === 0) {
      heldStrip.classList.add("hidden");
      heldStripList.innerHTML = "";
      return;
    }

    heldStrip.classList.remove("hidden");
    heldStripCount.textContent = String(heldTokens.length);
    heldStripList.innerHTML = heldTokens
      .map(
        (t) => `
      <div class="cq-held-row">
        <div class="min-w-0">
          <div class="flex items-center gap-2">
            <span class="cq-held-token font-mono-token font-bold">${CQ.formatToken(t.token_number)}</span>
            <span class="cq-queue-name truncate">${CQ.escapeHtml(t.patient_name)}</span>
          </div>
          <div class="cq-queue-meta">
            Held ${CQ.formatTime(t.held_at)}${t.phone ? ` · ${CQ.escapeHtml(t.phone)}` : ""}
          </div>
        </div>
        <button
          type="button"
          data-action="reinsert"
          data-token-id="${CQ.escapeHtml(t.token_id)}"
          class="cq-action is-reinsert"
        >
          Re-insert (+2)
        </button>
      </div>`
      )
      .join("");
  }

  function renderQueueList(tokens) {
    let filtered = tokens;
    if (activeTab === "active") {
      filtered = tokens.filter((t) => t.status === "IN_CONSULTATION" || t.status === "WAITING");
    } else if (activeTab === "WAITING") {
      filtered = tokens.filter((t) => t.status === "WAITING");
    } else if (activeTab === "HELD") {
      filtered = tokens.filter((t) => t.status === "HELD");
    } else if (activeTab === "done") {
      filtered = tokens.filter((t) => t.status === "COMPLETED" || t.status === "CANCELLED");
    }

    if (filtered.length === 0) {
      queueList.innerHTML = `
        <div class="cq-empty-state">
          No patients in this view right now.
        </div>
      `;
      return;
    }

    queueList.innerHTML = filtered
      .map((t) => {
        const isCurrent = t.status === "IN_CONSULTATION";
        const isWaiting = t.status === "WAITING";
        const isHeld = t.status === "HELD";
        const tokenId = CQ.escapeHtml(t.token_id);
        const waitText = isWaiting
          ? `${t.patients_ahead} ahead · ~${t.est_wait_mins}m`
          : isCurrent
            ? `Started ${CQ.formatTime(t.started_at)}`
            : isHeld
              ? `Held ${CQ.formatTime(t.held_at)}`
              : t.ended_at
                ? `Ended ${CQ.formatTime(t.ended_at)}`
                : "";
        let actions = "";

        if (isWaiting || isCurrent) {
          actions += `<button data-action="hold" data-token-id="${tokenId}" class="cq-action is-hold">Hold</button>`;
          actions += `<button data-action="copy" data-token-id="${tokenId}" class="cq-action">Copy</button>`;
          if (isWaiting) {
            actions += `<button data-action="cancel" data-token-id="${tokenId}" class="cq-action is-danger">Cancel</button>`;
          }
        } else if (isHeld) {
          actions += `<button data-action="reinsert" data-token-id="${tokenId}" class="cq-action is-reinsert">Re-insert (+2)</button>`;
          actions += `<button data-action="cancel" data-token-id="${tokenId}" class="cq-action is-danger">Cancel</button>`;
        }

        return `
          <article class="cq-queue-row${isCurrent ? " is-current" : ""}">
            <div class="cq-queue-person">
              <span class="cq-queue-number${isHeld ? " is-held" : ""} font-mono-token">${CQ.formatToken(t.token_number)}</span>
              <div class="min-w-0">
                <div>
                  <span class="cq-queue-name">${CQ.escapeHtml(t.patient_name)}</span>
                  <span class="cq-queue-status ${tokenStatusBadgeClass(t.status)}">${t.status.replace("_", " ")}</span>
                  ${t.notified_25m ? `<span class="cq-queue-alert">25m alert sent</span>` : ""}
                </div>
                <div class="cq-queue-meta">
                  ${CQ.escapeHtml(t.source)} · ${CQ.formatTime(t.created_at)} · ${t.phone ? `+91 ${CQ.escapeHtml(t.phone)}` : "No phone"}
                  · <a href="/track/${tokenId}" target="_blank">Tracker ↗</a>
                </div>
              </div>
            </div>
            <div class="cq-queue-end">
              ${waitText ? `<span class="cq-queue-wait font-mono-token">${waitText}</span>` : ""}
              ${actions}
            </div>
          </article>
        `;
      })
      .join("");
  }

  function renderNotifications(notifications) {
    logsCountBadge.textContent = String(notifications.length);
    if (notifications.length === 0) {
      logsList.innerHTML = `<div class="cq-empty-state">No WhatsApp alerts logged yet.</div>`;
      return;
    }

    logsList.innerHTML = notifications
      .map(
        (n) => `
      <article class="cq-alert-entry">
        <div class="flex items-center justify-between gap-2 mb-1.5">
          <div class="flex items-center gap-1.5 flex-wrap">
            <span class="cq-queue-status ${
              n.event_type === "ALERT_25M" ? "cq-badge-paused" : "cq-badge-waiting"
            }">
              ${CQ.escapeHtml(n.event_type)}
            </span>
            <span class="cq-queue-status cq-badge-neutral">
              ${CQ.escapeHtml(n.provider)} · ${CQ.escapeHtml(n.status)}
            </span>
          </div>
          <span class="cq-alert-time font-mono-token">${CQ.formatTime(n.created_at)}</span>
        </div>
        <div class="cq-alert-person">
          ${n.token_number ? `<span class="font-mono-token">${CQ.formatToken(n.token_number)}</span> · ` : ""}${CQ.escapeHtml(n.patient_name)}
          <span class="cq-alert-phone font-mono-token">(+91 ${CQ.escapeHtml(n.recipient_phone)})</span>
        </div>
        <p class="cq-alert-message break-words">
          ${CQ.escapeHtml(n.message)}
        </p>
      </article>`
      )
      .join("");
  }

  function renderAdminState(state) {
    if (!state || !state.clinic) return;
    currentState = state;
    const c = state.clinic;
    const tokens = state.tokens || [];
    const counts = state.counts || {};
    const notifications = state.notifications || [];

    if (notifications.length > prevNotificationCount) {
      const newest = notifications[0];
      if (newest && newest.event_type === "ALERT_25M") {
        CQ.showToast(
          `25m WhatsApp alert sent to ${newest.patient_name} (${CQ.formatToken(newest.token_number)}).`,
          "warning"
        );
      }
    }
    prevNotificationCount = notifications.length;

    statusBadge.textContent = c.status;
    statusBadge.className = `cq-status-pill ${statusBadgeClass(c.status)}`;
    headerAvgMins.textContent = `~${c.avg_consult_mins} min/patient`;
    kpiAvgMins.textContent = `~${c.avg_consult_mins}m`;

    // Pause / Resume and Open / Close controls
    if (c.status === "PAUSED") {
      pauseResumeBtn.textContent = "Resume Queue";
      pauseResumeBtn.className = "cq-control-button is-resume";
      pauseBanner.classList.remove("hidden");
      pauseBannerTitle.textContent = c.pause_reason ? `Queue Paused — ${c.pause_reason}` : "Queue Paused";
      pauseBannerSub.textContent = "Patients currently see the break notice on their live tracker.";
    } else if (c.status === "OPEN") {
      pauseResumeBtn.textContent = "Pause Queue";
      pauseResumeBtn.className = "cq-control-button is-pause";
      pauseBanner.classList.add("hidden");
    } else {
      pauseResumeBtn.textContent = "Pause Queue";
      pauseResumeBtn.className = "cq-control-button is-disabled";
      pauseBanner.classList.add("hidden");
    }

    openCloseBtn.textContent = c.status === "CLOSED" ? "Open Clinic" : "Close Clinic";

    // Now serving
    const currentToken = tokens.find((t) => t.status === "IN_CONSULTATION") || null;
    kpiWaiting.textContent = String(counts.WAITING || 0);
    kpiCompleted.textContent = String(counts.COMPLETED || 0);

    if (currentToken) {
      nowServingToken.textContent = CQ.formatToken(currentToken.token_number);
      nowServingName.textContent = currentToken.patient_name;
      nowServingMeta.textContent = `${currentToken.source} · Started ${CQ.formatTime(currentToken.started_at)}${currentToken.phone ? ` · +91 ${currentToken.phone}` : ""}`;
      nowServingElapsed.textContent = CQ.formatElapsed(currentToken.started_at);
      holdCurrentBtn.disabled = false;
      holdCurrentBtn.dataset.tokenId = currentToken.token_id;
    } else {
      nowServingToken.textContent = "—";
      nowServingName.textContent = "No patient in consultation";
      nowServingMeta.textContent = c.total_waiting > 0 ? 'Tap "Call Next Patient" to begin the next visit.' : "Queue is currently clear.";
      nowServingElapsed.textContent = "00:00";
      holdCurrentBtn.disabled = true;
      delete holdCurrentBtn.dataset.tokenId;
    }

    const canAdvance = c.status === "OPEN" && (Boolean(currentToken) || c.total_waiting > 0);
    nextPatientBtn.disabled = !canAdvance;
    if (c.status === "PAUSED") {
      nextPatientLabel.textContent = "Resume Queue to Advance";
    } else if (c.status === "CLOSED") {
      nextPatientLabel.textContent = "Clinic Closed";
    } else if (c.total_waiting > 0) {
      const nextWaiting = tokens.find((t) => t.status === "WAITING");
      nextPatientLabel.textContent = nextWaiting
        ? `Call Next Patient (${CQ.formatToken(nextWaiting.token_number)} ${nextWaiting.patient_name})`
        : "Call Next Patient";
    } else if (currentToken) {
      nextPatientLabel.textContent = `Complete ${CQ.formatToken(currentToken.token_number)}`;
    } else {
      nextPatientLabel.textContent = "No Patients Waiting";
    }

    // Tab counts
    const activeCount = (counts.IN_CONSULTATION || 0) + (counts.WAITING || 0);
    const doneCount = (counts.COMPLETED || 0) + (counts.CANCELLED || 0);
    tabCountActive.textContent = String(activeCount);
    tabCountWaiting.textContent = String(counts.WAITING || 0);
    tabCountHeld.textContent = String(counts.HELD || 0);
    tabCountDone.textContent = String(doneCount);
    tabCountAll.textContent = String(tokens.length);

    renderHeldStrip(tokens);
    renderQueueList(tokens);
    renderNotifications(notifications);
    updateShareCard();
  }

  // Live Elapsed Tick every second
  setInterval(() => {
    if (!currentState || !currentState.tokens) return;
    const currentToken = currentState.tokens.find((t) => t.status === "IN_CONSULTATION");
    if (currentToken && currentToken.started_at) {
      nowServingElapsed.textContent = CQ.formatElapsed(currentToken.started_at);
    }
  }, 1000);

  if (currentState) {
    renderAdminState(currentState);
  }

  CQ.connectLiveSocket({
    wsPath: `/ws/clinic/${slug}`,
    pollUrl: `/api/clinics/${slug}`,
    onData: renderAdminState,
    onStatus: (connected) => {
      if (connected) {
        liveDot.className = "cq-live-dot is-connected";
        liveLabel.textContent = "Live";
      } else {
        liveDot.className = "cq-live-dot is-syncing";
        liveLabel.textContent = "Syncing";
      }
    },
  });

  // Next Patient primary action
  nextPatientBtn.addEventListener("click", async () => {
    nextPatientBtn.disabled = true;
    try {
      const updated = await CQ.apiJson(`/api/clinics/${slug}/next`, { method: "POST" });
      renderAdminState(updated);
      const act = updated.last_action || {};
      const parts = [];
      if (act.completed_token) {
        parts.push(`Completed ${CQ.formatToken(act.completed_token)}${act.actual_duration_mins !== null ? ` (${act.actual_duration_mins}m)` : ""}`);
      }
      if (act.called_token) {
        parts.push(`Called ${CQ.formatToken(act.called_token)}`);
      }
      if (act.ema_updated) {
        parts.push(`Avg: ${act.avg_consult_mins}m`);
      }
      CQ.showToast(parts.join(" · ") || "Queue advanced.", "success");
    } catch (err) {
      CQ.showToast(err.message, "error");
    } finally {
      if (currentState) renderAdminState(currentState);
    }
  });

  // Hold current patient button
  holdCurrentBtn.addEventListener("click", async () => {
    const tokenId = holdCurrentBtn.dataset.tokenId;
    if (!tokenId) return;
    await performTokenAction(tokenId, "hold");
  });

  async function performTokenAction(tokenId, action) {
    try {
      const updated = await CQ.apiJson(`/api/clinics/${slug}/tokens/${tokenId}/${action}`, {
        method: "POST",
      });
      renderAdminState(updated);
      const msgs = {
        hold: "Patient marked absent (On Hold).",
        reinsert: "Held patient re-inserted at Current Token + 2.",
        cancel: "Token cancelled.",
      };
      CQ.showToast(msgs[action] || "Updated.", "info");
    } catch (err) {
      CQ.showToast(err.message, "error");
    }
  }

  function handleActionClick(e) {
    const btn = e.target.closest("[data-action]");
    if (!btn) return;
    const action = btn.dataset.action;
    const tokenId = btn.dataset.tokenId;
    if (!tokenId) return;

    if (action === "copy") {
      const tok = (currentState?.tokens || []).find((t) => t.token_id === tokenId);
      if (tok) {
        const share = getSharePayload(tok);
        CQ.copyToClipboard(share.text, `Copied tracking link for ${CQ.formatToken(tok.token_number)}.`);
      }
      return;
    }

    if (action === "cancel") {
      if (!confirm("Cancel this patient's token?")) return;
    }
    performTokenAction(tokenId, action);
  }

  queueList.addEventListener("click", handleActionClick);
  heldStripList.addEventListener("click", handleActionClick);

  // Quick Walk-in form
  walkinForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    walkinError.classList.add("hidden");
    const name = walkinNameInput.value.trim();
    const phone = walkinPhoneInput.value.trim();

    if (!name) {
      walkinError.textContent = "Please enter patient name.";
      walkinError.classList.remove("hidden");
      return;
    }

    walkinSubmitBtn.disabled = true;
    walkinSubmitBtn.textContent = "Adding...";
    try {
      const updated = await CQ.apiJson(`/api/clinics/${slug}/walkin`, {
        method: "POST",
        body: JSON.stringify({
          patient_name: name,
          phone: phone || null,
        }),
      });
      walkinNameInput.value = "";
      walkinPhoneInput.value = "";

      const act = updated.last_action || {};
      const newTok = (updated.tokens || []).find((t) => t.token_id === act.token_id) || null;
      if (newTok) {
        latestShareTarget = newTok;
      }
      renderAdminState(updated);
      CQ.showToast(`Walk-in ${CQ.formatToken(act.token_number)} added for ${act.patient_name}.`, "success");
    } catch (err) {
      walkinError.textContent = err.message;
      walkinError.classList.remove("hidden");
    } finally {
      walkinSubmitBtn.disabled = false;
      walkinSubmitBtn.textContent = "+ Add Walk-In";
    }
  });

  copyShareBtn.addEventListener("click", () => {
    const target = getSharePayload(latestShareTarget);
    CQ.copyToClipboard(target.text, "WhatsApp tracking message copied.");
  });

  // Queue tabs
  document.getElementById("queue-tabs").addEventListener("click", (e) => {
    const btn = e.target.closest(".queue-tab");
    if (!btn) return;
    activeTab = btn.dataset.tab;
    document.querySelectorAll(".queue-tab").forEach((el) => {
      el.classList.toggle("is-active", el.dataset.tab === activeTab);
    });
    if (currentState) renderQueueList(currentState.tokens || []);
  });

  // Pause / Resume & Open / Close Clinic
  function openPauseModal() {
    pauseReasonInput.value = "";
    pauseModal.classList.remove("hidden");
    pauseModal.classList.add("flex");
    pauseReasonInput.focus();
  }

  function closePauseModal() {
    pauseModal.classList.add("hidden");
    pauseModal.classList.remove("flex");
  }

  async function setClinicStatus(status, pauseReason = null) {
    try {
      const updated = await CQ.apiJson(`/api/clinics/${slug}/status`, {
        method: "PATCH",
        body: JSON.stringify({ status, pause_reason: pauseReason }),
      });
      renderAdminState(updated);
      CQ.showToast(`Clinic status set to ${status}.`, status === "OPEN" ? "success" : "warning");
    } catch (err) {
      CQ.showToast(err.message, "error");
    }
  }

  pauseResumeBtn.addEventListener("click", () => {
    if (!currentState) return;
    if (currentState.clinic.status === "CLOSED") return;
    if (currentState.clinic.status === "PAUSED") {
      setClinicStatus("OPEN", null);
    } else {
      openPauseModal();
    }
  });

  bannerResumeBtn.addEventListener("click", () => setClinicStatus("OPEN", null));

  openCloseBtn.addEventListener("click", () => {
    if (!currentState) return;
    const nextStatus = currentState.clinic.status === "CLOSED" ? "OPEN" : "CLOSED";
    setClinicStatus(nextStatus, null);
  });

  document.querySelectorAll(".pause-preset").forEach((chip) => {
    chip.addEventListener("click", () => {
      pauseReasonInput.value = chip.dataset.reason;
    });
  });

  pauseCancelBtn.addEventListener("click", closePauseModal);
  pauseModal.addEventListener("click", (e) => {
    if (e.target === pauseModal) closePauseModal();
  });

  pauseConfirmBtn.addEventListener("click", async () => {
    const reason = pauseReasonInput.value.trim() || "Doctor Break";
    closePauseModal();
    await setClinicStatus("PAUSED", reason);
  });

  // Logs Slide-Over Drawer
  function openLogsDrawer() {
    logsBackdrop.classList.remove("hidden");
    logsBackdrop.classList.add("flex");
  }

  function closeLogsDrawer() {
    logsBackdrop.classList.add("hidden");
    logsBackdrop.classList.remove("flex");
  }

  toggleLogsBtn.addEventListener("click", openLogsDrawer);
  closeLogsBtn.addEventListener("click", closeLogsDrawer);
  logsBackdrop.addEventListener("click", (e) => {
    if (e.target === logsBackdrop) closeLogsDrawer();
  });

  // Subtle Reset Demo button (rendered only when DEMO_MODE=true)
  if (resetDemoBtn) {
    resetDemoBtn.addEventListener("click", async () => {
      if (!confirm("Reset clinic queue back to the 6 sample patients (#1–#6)?")) return;
      try {
        const updated = await CQ.apiJson(`/api/clinics/${slug}/reset-demo`, { method: "POST" });
        latestShareTarget = null;
        prevNotificationCount = (updated.notifications || []).length;
        renderAdminState(updated);
        CQ.showToast("Demo queue reset to #1–#6.", "success");
      } catch (err) {
        CQ.showToast(err.message, "error");
      }
    });
  }
})();
