# Deploy the attendance monitor to Cloudflare Workers

This Worker replaces the GitHub Actions runner for scheduled checks. It uses Cloudflare Browser Run (Playwright) for the ERP browser session and Workers KV for a keyed, non-reversible change state.

## Prerequisites

- Node.js and npm installed locally.
- A Cloudflare account with Workers and Browser Run enabled.
- The ERP and Telegram credentials currently used by the monitor. Set them as Worker secrets; do not commit them.

## First deployment

From this directory:

```powershell
npm.cmd install
npx.cmd wrangler login
npx.cmd wrangler kv namespace create ATTENDANCE_STATE
```

Copy the KV namespace ID printed by Wrangler into `wrangler.jsonc`, replacing `REPLACE_WITH_KV_NAMESPACE_ID`. Then add secrets:

```powershell
npx.cmd wrangler secret put PORTAL_USERNAME
npx.cmd wrangler secret put PORTAL_PASSWORD
npx.cmd wrangler secret put TELEGRAM_BOT_TOKEN
npx.cmd wrangler secret put TELEGRAM_CHAT_ID
npx.cmd wrangler secret put ATTENDANCE_STATE_HMAC_KEY
```

For `ATTENDANCE_STATE_HMAC_KEY`, generate a random value locally, for example with Node:

```powershell
node -e "console.log(require('crypto').randomBytes(32).toString('base64url'))"
```

Deploy and inspect the Worker:

```powershell
npm.cmd run deploy
npx.cmd wrangler tail
```

The `*/5 * * * *` trigger is UTC. Check **Workers & Pages → your Worker → Triggers → Cron Triggers** and **Cron Events** in the Cloudflare dashboard. Cron trigger changes can take several minutes to propagate. The first successful run creates a baseline and may notify about current missed classes.

## Optional ERP overrides

If the ERP changes its login controls or attendance table, set these as Worker variables in `wrangler.jsonc` under `vars`: `LOGIN_URL`, `LOGIN_USERNAME_SELECTOR`, `LOGIN_PASSWORD_SELECTOR`, `LOGIN_SUBMIT_SELECTOR`, and `ATTENDANCE_TABLE_SELECTOR`. Keep credentials in Worker secrets.

## Existing GitHub schedule

After confirming the Cloudflare Cron Trigger works, disable the GitHub Actions schedule (or remove its schedule trigger) to avoid duplicate alerts. Keep the workflow_dispatch trigger only if you still want GitHub Actions for manual runs.
