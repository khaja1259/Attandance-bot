# Streamlit attendance dashboard

This is a password-protected, **manual-check** dashboard. It reads the ERP only
when you click **Check attendance now** and does not display subject attendance
in the dashboard. It sends the current subject table and change details to the
configured Telegram chat. Streamlit Community Cloud is not a reliable
always-on scheduler, so it does not guarantee five-minute checks or alerts
while closed. Use a Worker Cron Trigger or an always-on VM for that requirement.

The portal's Attendance Details page shows cumulative subject totals, not
day-by-day attendance events. Missed classes are inferred when `Classes Held`
is greater than `Classes Present`.

## Local run

From the project directory:

```powershell
python -m venv .streamlit-venv
.\.streamlit-venv\Scripts\Activate.ps1
python -m pip install -r .\requirements-streamlit.txt
python -m playwright install chromium
Copy-Item .\.streamlit\secrets.toml.example .\.streamlit\secrets.toml
```

Edit `.streamlit\secrets.toml` locally with a long dashboard password and
rotated ERP/Telegram credentials. Never commit this file or send its contents
in chat. Then start the app:

```powershell
python -m streamlit run .\streamlit_app.py
```

The first successful check sends the current table to Telegram and records a
baseline in the local `last_status_streamlit.json` file. Later manual checks
send the full table when it changes. Streamlit Community Cloud's local
filesystem is not durable across all app restarts or redeployments, so this is
not reliable duplicate prevention for a background monitor.

## Streamlit Community Cloud

1. Push the project to a GitHub repository you control. Do not commit
   `.streamlit/secrets.toml`, `.env`, or credentials.
2. In Community Cloud, create an app from that repository and select
   `streamlit_app.py` as the entry point. The root `requirements.txt` installs
   the Python dependencies; `packages.txt` lists Chromium's system libraries.
3. In the app settings, add the same keys from
   `.streamlit\secrets.toml.example` to **Secrets**, using only newly rotated
   credentials and a strong `DASHBOARD_PASSWORD`.
4. Deploy and test manually. The app attempts to install Chromium on the first
   check if it is not already present; that first launch may take several
   minutes or fail if the host cannot install/run the browser dependencies.
   The scraper waits for the ERP response and then the login fields; if the
   service still times out, the hosting environment may not be able to reach
   the ERP reliably.
5. Confirm the automated page is actually reading all subject rows before
   relying on it. The scraper now targets the verified
   `#ContentPlaceHolder1_gvStdHistory` grid first, but a successful deployment
   does not by itself confirm that the live ERP login/navigation works.

The Streamlit app only checks when a user manually clicks the button. It cannot
replace a continuously running Telegram bot or scheduled worker.
