# Attendance Automation

Android + Python/Playwright app to automate college attendance checking.

See the Setup Guide in the project for full instructions.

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

### Telegram monitor
The Telegram worker supports `/today`, `/check`, `/status`, and `/help`, and
checks the ERP every 5 minutes. See [DEPLOYMENT.md](DEPLOYMENT.md) for secure
environment setup and Docker deployment instructions. The `/today` command
shows the cumulative Attendance Details summary provided by the ERP page.

### Streamlit dashboard
`streamlit_app.py` provides a password-protected manual check page. It does not
display attendance details; it sends the current subject table and changes to
Telegram. It is not an always-on monitor. See `STREAMLIT_DEPLOY.md` for setup.
