import { launch } from "@cloudflare/playwright";

interface Env {
  BROWSER: Parameters<typeof launch>[0];
  STATE: KVNamespace;
  PORTAL_USERNAME: string;
  PORTAL_PASSWORD: string;
  TELEGRAM_BOT_TOKEN: string;
  TELEGRAM_CHAT_ID: string;
  ATTENDANCE_STATE_HMAC_KEY: string;
  LOGIN_URL?: string;
  LOGIN_USERNAME_SELECTOR?: string;
  LOGIN_PASSWORD_SELECTOR?: string;
  LOGIN_SUBMIT_SELECTOR?: string;
  ATTENDANCE_TABLE_SELECTOR?: string;
}

interface SavedState {
  state_version: 3;
  table_hash: string;
  absent_fingerprints: string[];
  subjects: Record<string, { held: number; present: number }>;
  overall_percentage: string | null;
}

interface SubjectAttendance {
  subject: string;
  held: number;
  present: number;
  percentage: string;
}

interface ParsedTable {
  headerIndex: number;
  text: string;
  absentRows: string[];
  subjects: SubjectAttendance[];
}

const STATE_KEY = "attendance-state-v2";
const DEFAULT_LOGIN_URL = "https://erp.lbrce.ac.in/Login/Default.aspx";
const TIMEOUT_MS = 30_000;

function normalize(value: string): string {
  return (value ?? "").replace(/\s+/g, " ").trim();
}

function parseCount(value: string): number | null {
  const match = value.match(/\d+/);
  return match ? Number(match[0]) : null;
}

function parseAttendanceRows(rows: string[][]): ParsedTable | null {
  const headerIndex = rows.findIndex((row) =>
    row.some((cell) => cell.toLowerCase().includes("subject")) &&
    row.some((cell) => cell.toLowerCase().includes("held") && cell.toLowerCase().includes("class")) &&
    row.some((cell) => cell.toLowerCase().includes("present") && cell.toLowerCase().includes("class")),
  );
  if (headerIndex < 0) return null;

  const header = rows[headerIndex].map((cell) => normalize(cell).toLowerCase());
  const subjectCol = header.findIndex((cell) => cell.includes("subject"));
  const heldCol = header.findIndex((cell) => cell.includes("class") && cell.includes("held"));
  const presentCol = header.findIndex((cell) => cell.includes("class") && cell.includes("present"));
  const statusCol = header.findIndex((cell) => cell.includes("status"));
  const percentageCol = header.findIndex((cell) => cell.includes("percentage"));
  const absentRows: string[] = [];
  const subjects: SubjectAttendance[] = [];

  for (const row of rows.slice(headerIndex + 1)) {
    if (Math.max(subjectCol, heldCol, presentCol) >= row.length) continue;
    const held = parseCount(row[heldCol]);
    const present = parseCount(row[presentCol]);
    const subject = normalize(row[subjectCol] ?? "");
    const percentage = percentageCol >= 0 ? normalize(row[percentageCol] ?? "") : "";
    if (subject && held !== null && present !== null) {
      subjects.push({ subject, held, present, percentage });
    }
    const statusAbsent = statusCol >= 0 && /\babsent\b/i.test(row[statusCol] ?? "");
    if (statusAbsent || (held !== null && present !== null && held > present)) {
      absentRows.push(normalize(row.join(" | ")));
    }
  }

  absentRows.sort();
  const text = rows
    .filter((row) => row.some((cell) => normalize(cell)))
    .map((row) => row.map(normalize).join(" | "))
    .join("\n");
  return { headerIndex, text, absentRows, subjects };
}

function parseOverallPercentage(text: string): string | null {
  const match = text.match(/Overall\s*\(\s*%\s*\)\s*[:\-]?\s*(\d+(?:\.\d+)?\s*%?)?/i);
  return match?.[1] ? normalize(match[1]) : null;
}

async function fingerprint(value: string, key: string): Promise<string> {
  const cryptoKey = await crypto.subtle.importKey(
    "raw",
    new TextEncoder().encode(key),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"],
  );
  const bytes = await crypto.subtle.sign("HMAC", cryptoKey, new TextEncoder().encode(value));
  const hex = [...new Uint8Array(bytes)].map((byte) => byte.toString(16).padStart(2, "0")).join("");
  return `hmac-sha256:${hex}`;
}

async function subjectStateKey(subject: string, key: string): Promise<string> {
  return fingerprint(normalize(subject).toLowerCase(), key);
}

async function formatSubjectAlerts(
  current: SubjectAttendance[],
  previous: SavedState["subjects"] | undefined,
  key: string,
): Promise<string[]> {
  const previousStates = previous || {};
  const alerts: string[] = [];
  for (const item of current) {
    const old = previousStates[await subjectStateKey(item.subject, key)];
    if (!old) continue;
    const heldDelta = item.held - old.held;
    const presentDelta = item.present - old.present;
    if (heldDelta <= 0) continue;

    let status: string;
    if (presentDelta === heldDelta) status = "✅ PRESENT";
    else if (presentDelta === 0) status = "❌ ABSENT";
    else continue;

    alerts.push(
      `${status} in ${item.subject} (Present: ${item.present}/${item.held}, ${item.percentage || "N/A"})`,
    );
  }
  return alerts;
}

async function clickVisibleText(page: any, text: string): Promise<void> {
  const locator = page.getByText(text, { exact: true });
  const deadline = Date.now() + TIMEOUT_MS;
  while (Date.now() < deadline) {
    const count = await locator.count();
    for (let index = 0; index < count; index++) {
      const item = locator.nth(index);
      if (await item.isVisible()) {
        await item.click();
        return;
      }
    }
    await page.waitForTimeout(250);
  }
  throw new Error(`Could not find a visible ${text} menu item.`);
}

async function collectAttendance(env: Env): Promise<{
  text: string;
  absentRows: string[];
  subjects: SubjectAttendance[];
  overallPercentage: string | null;
}> {
  const browser = await launch(env.BROWSER);
  try {
    const page = await browser.newPage();
    page.setDefaultTimeout(TIMEOUT_MS);
    page.setDefaultNavigationTimeout(60_000);

    const loginUrl = env.LOGIN_URL || DEFAULT_LOGIN_URL;
    const usernameSelector = env.LOGIN_USERNAME_SELECTOR || "#txtusername";
    const passwordSelector = env.LOGIN_PASSWORD_SELECTOR || "#txtpassword";
    const submitSelector = env.LOGIN_SUBMIT_SELECTOR || 'button[onclick="return login()"]';
    await page.goto(loginUrl, { waitUntil: "commit", timeout: 60_000 });
    await page.locator(usernameSelector).waitFor({ state: "visible" });
    await page.locator(passwordSelector).waitFor({ state: "visible" });
    const loginPageUrl = page.url();
    await page.locator(usernameSelector).fill(env.PORTAL_USERNAME);
    await page.locator(passwordSelector).fill(env.PORTAL_PASSWORD);
    await page.locator(submitSelector).click();
    await page.waitForFunction(
      (url: string) => window.location.href !== url || Boolean(document.querySelector("#alert_container #alert_div")),
      loginPageUrl,
      { timeout: TIMEOUT_MS },
    );

    const loginAlert = page.locator("#alert_container #alert_div");
    if (await loginAlert.isVisible()) {
      throw new Error(`ERP login rejected: ${normalize(await loginAlert.innerText()).slice(0, 240)}`);
    }
    if (page.url() === loginPageUrl) throw new Error("ERP login completed without signing in.");

    await clickVisibleText(page, "Discipline");
    await clickVisibleText(page, "Attendance");
    const tableSelector = env.ATTENDANCE_TABLE_SELECTOR || "#ContentPlaceHolder1_gvStdHistory";
    const deadline = Date.now() + TIMEOUT_MS;
    let selected: ParsedTable | null = null;
    while (Date.now() < deadline && !selected) {
      for (const frame of page.frames()) {
        const preferred = frame.locator(tableSelector);
        const preferredCount = await preferred.count();
        const tables = preferredCount > 0 ? preferred : frame.locator("table:visible");
        const count = await tables.count();
        for (let index = 0; index < count; index++) {
          const table = tables.nth(index);
          if (!(await table.isVisible())) continue;
          const rows = await table.evaluate((element: HTMLTableElement) =>
            Array.from(element.rows, (row) => Array.from(row.cells, (cell) => (cell.innerText || cell.textContent || "").trim())),
          );
          const parsed = parseAttendanceRows(rows);
          if (!parsed) continue;
          if (!selected || rows.length > selected.headerIndex + 1) selected = parsed;
        }
      }
      if (!selected) await page.waitForTimeout(500);
    }
    const parsed = selected as ParsedTable | null;
    if (!parsed) throw new Error("Could not find the ERP attendance details table.");
    if (!parsed.text) throw new Error("The ERP attendance table loaded but was empty.");
    const overallPercentage = parseOverallPercentage(await page.locator("body").innerText());
    return {
      text: parsed.text,
      absentRows: parsed.absentRows,
      subjects: parsed.subjects,
      overallPercentage,
    };
  } finally {
    await browser.close();
  }
}

function formatAlert(tableText: string, newAbsent: string[], tableChanged: boolean): string | null {
  if (!tableChanged && newAbsent.length === 0) return null;
  const parts: string[] = [];
  if (tableChanged) parts.push("Attendance table updated in the ERP.", "", "Current subject attendance:", tableText);
  if (newAbsent.length) {
    parts.push("", `New missed-class entr${newAbsent.length === 1 ? "y" : "ies"} detected.`, ...newAbsent.slice(0, 10).map((row) => `- ${row}`));
  }
  return parts.join("\n");
}

async function sendTelegram(env: Env, text: string): Promise<void> {
  const response = await fetch(`https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/sendMessage`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ chat_id: env.TELEGRAM_CHAT_ID, text }),
  });
  const body = await response.json() as { ok?: boolean; description?: string };
  if (!response.ok || !body.ok) {
    throw new Error(`Telegram sendMessage failed (HTTP ${response.status}): ${body.description || "unreadable error response"}`);
  }
}

async function runCheck(env: Env): Promise<void> {
  for (const name of ["PORTAL_USERNAME", "PORTAL_PASSWORD", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "ATTENDANCE_STATE_HMAC_KEY"] as const) {
    if (!env[name]) throw new Error(`Missing required Worker secret: ${name}`);
  }

  const { text, absentRows, subjects, overallPercentage } = await collectAttendance(env);
  const tableHash = await fingerprint(text, env.ATTENDANCE_STATE_HMAC_KEY);
  const previous = await env.STATE.get<SavedState>(STATE_KEY, "json");
  const absentFingerprints = await Promise.all(absentRows.map((row) => fingerprint(row, env.ATTENDANCE_STATE_HMAC_KEY)));
  const subjectAlerts = await formatSubjectAlerts(
    subjects,
    previous?.state_version === 3 ? previous.subjects : undefined,
    env.ATTENDANCE_STATE_HMAC_KEY,
  );
  const alert = previous
    ? (subjectAlerts.length ? subjectAlerts.join("\n") : null)
    : formatAlert(text, absentRows, false);
  if (alert) await sendTelegram(env, alert);
  const subjectStates: SavedState["subjects"] = {};
  for (const item of subjects) {
    subjectStates[await subjectStateKey(item.subject, env.ATTENDANCE_STATE_HMAC_KEY)] = {
      held: item.held,
      present: item.present,
    };
  }
  await env.STATE.put(STATE_KEY, JSON.stringify({
    state_version: 3,
    table_hash: tableHash,
    absent_fingerprints: absentFingerprints,
    subjects: subjectStates,
    overall_percentage: overallPercentage,
  } satisfies SavedState));
  console.log(alert ? "Attendance alert sent and state saved." : "No attendance changes; state saved.");
}

export default {
  async fetch(request: Request): Promise<Response> {
    const url = new URL(request.url);
    if (url.pathname === "/health") {
      return Response.json({ status: "ok" });
    }
    return new Response("Attendance monitor is deployed. Checks run on the configured schedule.\n", {
      headers: { "content-type": "text/plain; charset=utf-8" },
    });
  },
  async scheduled(_controller: ScheduledController, env: Env, ctx: ExecutionContext): Promise<void> {
    ctx.waitUntil(runCheck(env));
  },
};
