# Attendance Automation

Python/Playwright attendance checker with Telegram notifications, plus the
existing Android and backend projects.

## Quick Start

### Backend
```powershell
cd backend
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
playwright install chromium
python app.py
```

### Android
Open `android/AttendanceApp/` in Android Studio, sync Gradle, run on emulator or device.

## Automatic Telegram attendance checks

GitHub Actions runs `attendance_monitor.py` on a five-minute schedule. It logs
in to the ERP with Playwright, stores only keyed fingerprints for duplicate
prevention, and sends new attendance-table changes to Telegram. There is no
Streamlit dashboard.

Add these repository secrets under **Settings → Secrets and variables →
Actions**:

- `PORTAL_USERNAME`
- `PORTAL_PASSWORD`
- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_CHAT_ID`
- `ATTENDANCE_STATE_HMAC_KEY` — a random secret used to protect cached state.
  Generate one locally with `python -c "import secrets; print(secrets.token_urlsafe(32))"`.

Rotate any portal or Telegram credentials previously shared in chat before
adding them. Do not put secret values in the repository.

After adding secrets, use **Actions → Attendance monitor → Run workflow** to
test it. The scheduled job runs every five minutes, but GitHub may delay or
skip scheduled runs during high load; this is not a guaranteed real-time
scheduler. The first run may notify about absences already present.
