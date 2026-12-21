# Attendance Monitor

This repository contains a Python Playwright job that signs in to the ERP,
reads subject attendance, and sends Telegram alerts for new PRESENT or ABSENT
class updates. A Cloudflare Worker implementation is also in
`cloudflare/attendance-worker/`.

The Python job is a scheduled command, not a web server. The tracked source has
no Render backend, React/Vite/Next.js frontend, or MongoDB integration. For the
current code, GitHub Actions is the direct way to run the Python job on a
five-minute schedule.

## Requirements

- Python 3.12 or newer
- Chromium installed through Playwright
- ERP and Telegram credentials, stored in environment variables or GitHub
  Actions secrets

## Local setup

From the repository root on Windows PowerShell:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m playwright install chromium
```

Set the required variables from `.env.example` in your shell, then run:

```powershell
python -m unittest discover -v
python attendance_monitor.py
```

The script reads process environment variables directly; it does not load a
`.env` file. Keep real credentials out of the repository. The monitor stores
its local state in `last_status.json` by default.

## GitHub Actions schedule

The workflow in `.github/workflows/cron.yml` runs the monitor every five
minutes and also supports a manual run. GitHub scheduled workflows must be on
the repository's default branch. GitHub may delay scheduled runs during busy
periods.

### Push this branch

Run these commands from the repository root. Review `git status` before
staging so you do not add local secrets or data files:

```powershell
git status --short
git add -A
git commit -m "Prepare attendance monitor for GitHub Actions"
git push -u origin HEAD
```

Open a pull request and merge this branch into the repository's default branch
to activate the schedule.

1. Create or open the GitHub repository and push this project to it.
2. In **Settings > Secrets and variables > Actions > New repository secret**,
   add these five secrets:

   - `PORTAL_USERNAME`
   - `PORTAL_PASSWORD`
   - `TELEGRAM_BOT_TOKEN`
   - `TELEGRAM_CHAT_ID`
   - `ATTENDANCE_STATE_HMAC_KEY`

   Generate the HMAC key locally with:

   ```powershell
   python -c "import secrets; print(secrets.token_urlsafe(32))"
   ```

3. Optional portal overrides can be added under **Actions > Variables** using
   the names in `.env.example`. The defaults already match the current ERP
   page.
4. Open **Actions > Attendance monitor > Run workflow** to test it manually,
   then check the workflow run
   logs for the scheduled runs.

The workflow caches `last_status.json` between successful runs so the monitor
can compare attendance across runs. The first run may send a notice about
missed classes already present in the ERP.

### Avoid two schedulers running at once

The deployed Cloudflare Worker also has a five-minute Cron Trigger. Disable
that trigger in Cloudflare before enabling the GitHub schedule, or both
schedulers can send alerts independently. The Cloudflare Worker uses Browser
Run and can be subject to account usage limits.

## Render, Vercel, and MongoDB Atlas

These services are not currently wired into the tracked application:

- **Render:** There is no HTTP backend to deploy as a web service. Render Cron
  Jobs can run Python commands, but Render documents a minimum monthly charge
  for each Cron Job, so that is not a free replacement for this workflow. The
  current monitor also needs durable state between runs; a Render Cron Job
  cannot use a persistent disk. See the
  [Render Cron Job docs](https://render.com/docs/cronjobs).
- **Vercel:** There is no web frontend in this repository, so there is no
  `vercel.json` to add. Add one only if a React/Vite/Next.js frontend is added
  and needs routing configuration.
- **MongoDB Atlas:** The code does not use MongoDB and has no `MONGODB_URI`
  setting or MongoDB dependency. Creating an Atlas cluster now would not change
  how the monitor works. If you later add a database-backed API:

  1. Create an Atlas Free (M0) cluster.
  2. Create a database user and add only the required hosting IP addresses to
     the project IP access list.
  3. Copy the connection string and replace its username/password placeholders.
  4. Add it as `MONGODB_URI` in the backend's secret settings and implement the
     MongoDB driver connection in the code.

  See [Atlas Free clusters](https://www.mongodb.com/docs/atlas/tutorial/deploy-free-tier-cluster/).

If you later add a frontend, create a Vercel project from that frontend
directory and deploy it there. Add a `vercel.json` only if the selected
frontend framework needs custom rewrites. Neither Render nor Vercel can host
the current monitor as an HTTP app because this repository has no web server
or frontend source.

If a real web backend is added later, Render expects it to listen on
`0.0.0.0` and the port in `PORT` (Render's default is `10000`). That does not
apply to this scheduled Python command. The Cloudflare Worker exposes a
lightweight `/health` endpoint for its own deployment.

## Project files

- `attendance_monitor.py` - Python monitor and alert logic
- `telegram_api.py` - Telegram API helper
- `test_attendance_parser.py` - parser, alert, and state tests
- `requirements.txt` - Python runtime dependencies
- `.github/workflows/cron.yml` - five-minute GitHub Actions schedule
- `cloudflare/attendance-worker/` - optional Cloudflare Worker deployment
