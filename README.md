# ClinicQueue — Real-Time Hybrid Clinic Queue MVP

**ClinicQueue** is a mobile-first, zero-download queue management web application built for local clinics. Patients scan a reception QR code or book online in 10 seconds, track their live token position without refreshing, and automatically receive smart **~25-minute WhatsApp alerts** driven by an adaptive Exponential Moving Average (EMA) consultation timer.

---

## Features

- **Real-Time Live Updates (WebSockets + 3s Polling Fallback):** Queue advances, pauses, holds, cancellations, and walk-ins reflect instantly across the Receptionist Dashboard, Booking Page, and Patient Live Trackers.
- **3 Clean Mobile-First Views:**
  - **Landing Page (`/`):** Side-by-side launchpad for Receptionist Dashboard, Patient Booking, and Sample Patient Live Tracker.
  - **Patient Booking & Discovery (`/book/{clinic_slug}`):** Live clinic status (`OPEN` / `PAUSED` / `CLOSED`), current token, total waiting, estimated wait time, 10-second booking form, and a **Printable Reception QR Code Poster** modal.
  - **Patient Live Tracker (`/track/{token_id}`):** Real-time token badge, currently serving token, patients ahead, estimated wait time, contextual alert banners (`Waiting`, `Get Ready! ~25 mins`, `Doctor Break / Pause`, `It's Your Turn!`), and self-cancellation.
  - **Receptionist / Clinic Admin Dashboard (`/admin/{clinic_slug}`):** Big primary `"Next Patient"` button, live consultation elapsed timer, quick walk-in form (optional phone) with one-click `"Copy / Share WhatsApp Link"`, `"Pause / Resume Queue"` with reason, `"Mark Absent (Hold)"`, `"Re-insert Held Patient"` at `Current_Token + 2`, and a toggleable `"Sent WhatsApp Alerts Log"` drawer.
- **Adaptive EMA & 25-Min Smart Alerts:**
  - Starts at `7.0` mins average consultation time per clinic.
  - Ignores outlier consultations outside `1.0 <= actual_duration <= 45.0` mins and updates via `avg_consult_mins = 0.7 * avg_consult_mins + 0.3 * actual_duration`.
  - Automatically triggers a single `ALERT_25M` WhatsApp notification when `est_wait_mins <= 25` (`patients_ahead > 0` and `notified_25m == False`).
- **Pre-Seeded Demo Data:** Automatically seeds `sharma-clinic` (**Dr. R.K. Sharma**) with 6 sample patients (`#1` in consultation, `#2`–`#6` waiting, where `#6` starts at `28 mins` so clicking **"Next Patient"** immediately triggers the 25-minute alert!).

---

## Quick Start

### 1. Create and Activate Virtual Environment

**Windows (PowerShell):**
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

**macOS / Linux:**
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Run the Development Server

```bash
uvicorn main:app --reload
```

Open **http://127.0.0.1:8000/** in your browser!

### 3. Quick Side-by-Side Test

1. Open `/` and launch **Receptionist Dashboard** (`/admin/sharma-clinic`) in one window and **Token #06 Live Tracker** (`/track/sharma-t6`) in another window.
2. In the Receptionist Dashboard, click **"Next Patient"**:
   - Token `#01` finishes (~6 min consultation), updating the EMA rolling average to `6.7 mins`.
   - Token `#02` enters consultation (`It's Your Turn!` on `/track/sharma-t2`).
   - Token `#06` drops from `28 mins` to `~20 mins` (`<= 25`), triggering the **25-minute WhatsApp alert** in your server console, in the **Sent WhatsApp Alerts Log** drawer, and on `/track/sharma-t6` as the **"Get Ready!"** banner.

---

## Configuration (Optional)

Copy `.env.example` to `.env` to customize settings locally:

- **`DEMO_MODE`** (`true` by default): Enables `POST /api/clinics/{clinic_slug}/reset-demo` and the UI demo reset actions. Set `DEMO_MODE=false` in production (returns HTTP `403`).

### Database (SQLite by default, PostgreSQL / Supabase ready)
By default, ClinicQueue creates and uses a local `clinicqueue.db` SQLite file. To switch to PostgreSQL or Supabase:
```bash
export DATABASE_URL="postgresql://user:password@host:5432/clinicqueue"
```

### WhatsApp Webhooks (`notification_service.py`)
By default (`NOTIFICATION_PROVIDER=mock`), alerts print formatted boxes to the console and save to the `notification_logs` table for the UI drawer. To connect live providers:

- **Twilio WhatsApp:**
  ```bash
  export NOTIFICATION_PROVIDER="twilio"
  export TWILIO_ACCOUNT_SID="AC..."
  export TWILIO_AUTH_TOKEN="..."
  export TWILIO_WHATSAPP_FROM="whatsapp:+14155238886"
  ```
- **AiSensy WhatsApp:**
  ```bash
  export NOTIFICATION_PROVIDER="aisensy"
  export AISENSY_API_KEY="..."
  export AISENSY_CAMPAIGN_NAME="clinicqueue_turn_alert"
  ```

---

## Running Automated Tests

```bash
pytest -v
```
