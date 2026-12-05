/* Patient Booking & Discovery page logic (/book/{clinic_slug}) */

(() => {
  const CQ = window.ClinicQueue;
  const slug = window.CLINIC_SLUG;

  const statusBadge = document.getElementById("clinic-status-badge");
  const statCurrent = document.getElementById("stat-current");
  const statWaiting = document.getElementById("stat-waiting");
  const statWaitMins = document.getElementById("stat-wait-mins");
  const avgPacePill = document.getElementById("avg-pace-pill");
  const clinicNotice = document.getElementById("clinic-notice");
  const clinicNoticeBox = document.getElementById("clinic-notice-box");
  const clinicNoticeTitle = document.getElementById("clinic-notice-title");
  const clinicNoticeSub = document.getElementById("clinic-notice-sub");

  const bookingForm = document.getElementById("booking-form");
  const nameInput = document.getElementById("patient-name");
  const nameValidationMsg = document.getElementById("name-validation-msg");
  const phoneInput = document.getElementById("patient-phone");
  const phoneFieldWrap = document.getElementById("phone-field-wrap");
  const phoneValidationMsg = document.getElementById("phone-validation-msg");
  const errorBox = document.getElementById("booking-error");
  const submitBtn = document.getElementById("book-submit-btn");
  const submitText = document.getElementById("book-btn-text");

  const liveDot = document.getElementById("live-dot");
  const liveLabel = document.getElementById("live-label");

  const qrModal = document.getElementById("qr-modal");
  const openQrBtn = document.getElementById("open-qr-btn");
  const closeQrBtn = document.getElementById("close-qr-btn");
  const printQrBtn = document.getElementById("print-qr-btn");
  const copyBookUrlBtn = document.getElementById("copy-book-url-btn");

  function extractCoreDigits(raw) {
    let digits = (raw || "").replace(/\D/g, "");
    if (digits.length === 12 && digits.startsWith("91")) digits = digits.slice(2);
    else if (digits.length === 11 && digits.startsWith("0")) digits = digits.slice(1);
    return digits;
  }

  function validateNameInline() {
    const val = nameInput.value.trim();
    if (!val) {
      nameValidationMsg.textContent = "Please enter the patient's full name.";
      nameValidationMsg.classList.remove("hidden");
      return false;
    }
    nameValidationMsg.classList.add("hidden");
    return true;
  }

  function validatePhoneInline(strict = false) {
    const raw = phoneInput.value.trim();
    if (!raw && !strict) {
      phoneFieldWrap.classList.remove("is-valid", "is-invalid");
      phoneValidationMsg.className = "cq-validation-hint";
      phoneValidationMsg.textContent = "Used only to send your ~25-minute turn reminder and live tracker link.";
      return false;
    }
    const core = extractCoreDigits(raw);
    if (core.length === 10) {
      phoneFieldWrap.classList.add("is-valid");
      phoneFieldWrap.classList.remove("is-invalid");
      phoneValidationMsg.className = "cq-validation-hint is-valid";
      phoneValidationMsg.textContent = "Valid 10-digit WhatsApp number.";
      return true;
    }
    if (strict || raw.length >= 3) {
      phoneFieldWrap.classList.add("is-invalid");
      phoneFieldWrap.classList.remove("is-valid");
      phoneValidationMsg.className = "cq-validation-hint is-invalid";
      phoneValidationMsg.textContent = `Enter a 10-digit mobile number (${core.length}/10 digits).`;
    }
    return false;
  }

  function renderState(state) {
    if (!state || !state.clinic) return;
    const c = state.clinic;

    statCurrent.textContent = CQ.formatToken(c.current_token_number);
    statWaiting.textContent = String(c.total_waiting);
    statWaitMins.textContent = `~${c.est_wait_mins_new_booking}m`;
    avgPacePill.textContent = `~${c.avg_consult_mins} min/patient`;

    statusBadge.textContent = c.status;
    statusBadge.className = "cq-status-pill";
    if (c.status === "OPEN") {
      statusBadge.classList.add("cq-badge-open");
      statusBadge.classList.remove("cq-badge-paused", "cq-badge-closed");
      clinicNotice.classList.add("hidden");
      submitBtn.disabled = false;
      submitText.textContent = "Get My Token";
    } else if (c.status === "PAUSED") {
      statusBadge.classList.add("cq-badge-paused");
      statusBadge.classList.remove("cq-badge-open", "cq-badge-closed");
      clinicNotice.classList.remove("hidden");
      clinicNoticeBox.className = "cq-clinic-notice is-paused";
      clinicNoticeTitle.textContent = c.pause_reason
        ? `Doctor is on a short break (${c.pause_reason})`
        : "Doctor is on a short break / emergency pause";
      clinicNoticeSub.textContent = "You can still reserve your spot now — live tracking will resume shortly.";
      submitBtn.disabled = false;
      submitText.textContent = "Get My Token";
    } else {
      statusBadge.classList.add("cq-badge-closed");
      statusBadge.classList.remove("cq-badge-open", "cq-badge-paused");
      clinicNotice.classList.remove("hidden");
      clinicNoticeBox.className = "cq-clinic-notice is-closed";
      clinicNoticeTitle.textContent = "Clinic is currently closed";
      clinicNoticeSub.textContent = "Online token booking is closed until the clinic re-opens.";
      submitBtn.disabled = true;
      submitText.textContent = "Clinic Closed";
    }
  }

  if (window.INITIAL_CLINIC_STATE) {
    renderState(window.INITIAL_CLINIC_STATE);
  }

  CQ.connectLiveSocket({
    wsPath: `/ws/clinic/${slug}`,
    pollUrl: `/api/clinics/${slug}`,
    onData: renderState,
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

  nameInput.addEventListener("blur", validateNameInline);
  nameInput.addEventListener("input", () => {
    if (!nameValidationMsg.classList.contains("hidden")) validateNameInline();
  });
  phoneInput.addEventListener("input", () => validatePhoneInline(false));
  phoneInput.addEventListener("blur", () => {
    if (phoneInput.value.trim()) validatePhoneInline(true);
  });

  bookingForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    errorBox.classList.add("hidden");

    const nameOk = validateNameInline();
    const phoneOk = validatePhoneInline(true);

    if (!nameOk) {
      nameInput.focus();
      return;
    }
    if (!phoneOk) {
      phoneInput.focus();
      return;
    }

    submitBtn.disabled = true;
    submitText.textContent = "Generating Token...";

    try {
      const tracker = await CQ.apiJson(`/api/clinics/${slug}/book`, {
        method: "POST",
        body: JSON.stringify({
          patient_name: nameInput.value.trim(),
          phone: phoneInput.value.trim(),
        }),
      });
      window.location.href = `/track/${tracker.token.token_id}`;
    } catch (err) {
      errorBox.textContent = err.message;
      errorBox.classList.remove("hidden");
      submitBtn.disabled = false;
      submitText.textContent = "Get My Token";
    }
  });

  // QR Modal Controls
  function openQrModal() {
    qrModal.classList.remove("hidden");
    qrModal.classList.add("flex");
  }

  function closeQrModal() {
    qrModal.classList.add("hidden");
    qrModal.classList.remove("flex");
  }

  openQrBtn.addEventListener("click", openQrModal);
  closeQrBtn.addEventListener("click", closeQrModal);
  qrModal.addEventListener("click", (e) => {
    if (e.target === qrModal) closeQrModal();
  });
  printQrBtn.addEventListener("click", () => window.print());
  copyBookUrlBtn.addEventListener("click", () => {
    CQ.copyToClipboard(copyBookUrlBtn.dataset.url, "Booking URL copied.");
  });
})();
