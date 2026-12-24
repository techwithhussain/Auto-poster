/**
 * AutoPoster Pro — Google Apps Script License + Google Proxy API
 *
 * This Web App does two jobs:
 *   1. License checks (as before).
 *   2. A secure proxy for reading Google Docs and reading/writing Google Sheets,
 *      so the Service Account key NEVER ships inside the desktop app.
 *
 * ──────────────────────────────────────────────────────────────────────────
 * SETUP (one time):
 * 1. Open your "Auto Poster License" Google Sheet.
 * 2. Extensions -> Apps Script. Paste this whole file. Save.
 * 3. Set two Script Properties (Project Settings -> Script properties -> Add):
 *      API_SECRET  =  <a new long random secret of your choice>
 *      SA_JSON     =  <paste the ENTIRE contents of service_account.json>
 *    (Using Script Properties keeps both secrets OUT of this source code.)
 * 4. Deploy -> New deployment -> Web app.
 *      Execute as: Me
 *      Who has access: Anyone
 * 5. Copy the Web App URL -> put it in the app's .env as LICENSE_API_URL=...
 *    and set the SAME API_SECRET in .env as LICENSE_API_SECRET=...
 *
 * NOTE: users keep sharing their Google Doc + Sheet with the service account
 * email (forum-bot@...), exactly as before. Nothing changes for them.
 * ──────────────────────────────────────────────────────────────────────────
 */

// Fallback only. Prefer setting these as Script Properties (see setup above).
const DEFAULT_API_SECRET = "AUTOPOSTER_PRO_2026_SECRET";

function _apiSecret() {
  return (
    PropertiesService.getScriptProperties().getProperty("API_SECRET") ||
    DEFAULT_API_SECRET
  );
}

function doGet() {
  return _json({ ok: true, service: "AutoPoster Pro API" });
}

function doPost(e) {
  try {
    const body = JSON.parse((e && e.postData && e.postData.contents) || "{}");
    if (body.secret !== _apiSecret()) {
      return _json({ ok: false, valid: false, message: "Unauthorized API request." });
    }

    const action = String(body.action || "license").trim();
    switch (action) {
      case "license":
        return _handleLicense(body);
      case "doc_get":
        return _handleDocGet(body);
      case "sheet_values":
        return _handleSheetValues(body);
      case "sheet_append":
        return _handleSheetAppend(body);
      case "error_log":
        return _handleErrorLog(body);
      default:
        return _json({ ok: false, message: "Unknown action: " + action });
    }
  } catch (err) {
    return _json({ ok: false, valid: false, message: "API error: " + String(err) });
  }
}

/* ========================= LICENSE ========================= */

function _handleLicense(body) {
  const keyClean = String(body.license_key || "").trim();
  const machineClean = String(body.machine_id || "").trim().toUpperCase();
  if (!keyClean) {
    return _json({ valid: false, message: "Please enter a License Key." });
  }

  const sheet = SpreadsheetApp.getActiveSpreadsheet().getSheets()[0];
  const rows = sheet.getDataRange().getValues();
  if (!rows || rows.length === 0) {
    return _json({ valid: false, message: "License Sheet is empty." });
  }

  const extraHeaders = [
    [7, "Allowed Sites"],
    [8, "App Version"],
    [9, "Last Seen"],
    [10, "Device Info"],
    [11, "Total Posts"],
    [12, "Today Posts"],
    [13, "Last Error"],
    [14, "Notice"],
  ];
  for (let h = 0; h < extraHeaders.length; h++) {
    const col = extraHeaders[h][0];
    if (String(rows[0][col - 1] || "").trim() === "") {
      sheet.getRange(1, col).setValue(extraHeaders[h][1]);
    }
  }

  const nowIst = Utilities.formatDate(new Date(), "Asia/Kolkata", "yyyy-MM-dd HH:mm:ss");
  const todayIst = nowIst.slice(0, 10);
  const noticeText = String(sheet.getRange("N2").getValue() || "").trim();

  for (let i = 1; i < rows.length; i++) {
    const row = rows[i];
    const rowKey = String(row[0] || "").trim();
    if (rowKey !== keyClean) continue;

    const userName = String(row[1] || "User").trim() || "User";
    const status = String(row[2] || "").trim().toUpperCase();
    const boundMachine = String(row[3] || "").trim().toUpperCase();
    const rawExpiry = row[4];
    const expiryStr =
      rawExpiry instanceof Date
        ? Utilities.formatDate(rawExpiry, "Asia/Kolkata", "yyyy-MM-dd")
        : String(rawExpiry || "").trim();
    const rawAllowed = String(row[6] || "").trim();

    if (status !== "ACTIVE") {
      return _json({
        valid: false,
        message: "License is " + (status || "INACTIVE") + ". Contact Admin.",
        user_name: userName,
      });
    }

    if (expiryStr && /^\d{4}-\d{2}-\d{2}$/.test(expiryStr) && todayIst > expiryStr) {
      return _json({
        valid: false,
        message: "License expired on " + expiryStr + ". Contact Admin.",
        user_name: userName,
        expires_at: expiryStr,
      });
    }

    if (boundMachine && machineClean && boundMachine !== machineClean) {
      return _json({
        valid: false,
        message: "License is already bound to another PC.",
        user_name: userName,
      });
    }

    if (!boundMachine && machineClean) {
      sheet.getRange(i + 1, 4).setValue(machineClean);
    }

    const appVersion = String(body.app_version || "").trim();
    const deviceInfo = String(body.device_info || "").trim();
    if (appVersion) sheet.getRange(i + 1, 8).setValue(appVersion);
    sheet.getRange(i + 1, 9).setValue(nowIst);
    if (deviceInfo) sheet.getRange(i + 1, 10).setValue(deviceInfo);

    return _json({
      valid: true,
      message: "Active (" + userName + ")",
      user_name: userName,
      expires_at: expiryStr,
      allowed_sites: _parseAllowedSites(rawAllowed),
      notice: noticeText,
    });
  }

  return _json({ valid: false, message: "Invalid License Key." });
}

/* ===================== GOOGLE PROXY ======================= */
// Reads/writes run AS the service account, using its key stored in Script
// Properties. The key is never sent to the client.

const _DOC_SCOPE = "https://www.googleapis.com/auth/documents.readonly";
const _SHEET_SCOPE = "https://www.googleapis.com/auth/spreadsheets";

function _handleDocGet(body) {
  const docId = String(body.doc_id || "").trim();
  if (!docId) return _json({ ok: false, message: "Missing doc_id." });
  const token = _getAccessToken(_DOC_SCOPE);
  const url =
    "https://docs.googleapis.com/v1/documents/" +
    encodeURIComponent(docId) +
    "?includeTabsContent=true";
  const resp = UrlFetchApp.fetch(url, {
    method: "get",
    headers: { Authorization: "Bearer " + token },
    muteHttpExceptions: true,
  });
  if (resp.getResponseCode() !== 200) {
    return _json({ ok: false, message: "Docs API: " + resp.getContentText() });
  }
  const document = JSON.parse(resp.getContentText());
  _logActivity({
    key: body.license_key,
    action: "DOC READ",
    target: docId,
    title: document.title || "",
    tab: "tabs: " + ((document.tabs || []).length),
  });
  return _json({ ok: true, document: document });
}

function _handleSheetValues(body) {
  const sheetId = String(body.sheet_id || "").trim();
  if (!sheetId) return _json({ ok: false, message: "Missing sheet_id." });
  const token = _getAccessToken(_SHEET_SCOPE);
  const title = _sheetTitle(sheetId, body.gid, token);
  const range = _quoteSheet(title) + "!A:Z";
  const url =
    "https://sheets.googleapis.com/v4/spreadsheets/" +
    encodeURIComponent(sheetId) +
    "/values/" +
    encodeURIComponent(range);
  const resp = UrlFetchApp.fetch(url, {
    method: "get",
    headers: { Authorization: "Bearer " + token },
    muteHttpExceptions: true,
  });
  if (resp.getResponseCode() !== 200) {
    return _json({ ok: false, message: "Sheets API: " + resp.getContentText() });
  }
  const data = JSON.parse(resp.getContentText());
  return _json({ ok: true, values: data.values || [] });
}

function _handleSheetAppend(body) {
  const sheetId = String(body.sheet_id || "").trim();
  const row = body.row;
  if (!sheetId) return _json({ ok: false, message: "Missing sheet_id." });
  if (!Array.isArray(row)) return _json({ ok: false, message: "row must be an array." });
  const token = _getAccessToken(_SHEET_SCOPE);
  const title = _sheetTitle(sheetId, body.gid, token);
  const range = _quoteSheet(title) + "!A:G";
  const url =
    "https://sheets.googleapis.com/v4/spreadsheets/" +
    encodeURIComponent(sheetId) +
    "/values/" +
    encodeURIComponent(range) +
    ":append?valueInputOption=RAW&insertDataOption=INSERT_ROWS";
  const resp = UrlFetchApp.fetch(url, {
    method: "post",
    contentType: "application/json",
    headers: { Authorization: "Bearer " + token },
    payload: JSON.stringify({ values: [row] }),
    muteHttpExceptions: true,
  });
  if (resp.getResponseCode() !== 200) {
    return _json({ ok: false, message: "Sheets append: " + resp.getContentText() });
  }
  // Log real posts, not the one-time header row.
  if (String(row[0]) !== "Timestamp") {
    _logActivity({
      key: body.license_key,
      action: "POST",
      site: row[1] || "",
      target: sheetId,
      tab: row[2] || "",
      title: row[4] || "",
      url: row[5] || "",
    });
    _bumpPostStats(body.license_key, "");
  }
  return _json({ ok: true });
}

function _handleErrorLog(body) {
  const errText = String(body.error || "Unknown error").slice(0, 250);
  _logActivity({
    key: body.license_key,
    action: "FAIL",
    site: body.site || "",
    target: body.target || "",
    tab: body.tab || "",
    title: body.title || "",
    url: errText,
  });
  _bumpPostStats(body.license_key, errText);
  return _json({ ok: true });
}

function _bumpPostStats(key, errText) {
  try {
    const keyClean = String(key || "").trim();
    if (!keyClean) return;
    const sheet = SpreadsheetApp.getActiveSpreadsheet().getSheets()[0];
    const rows = sheet.getDataRange().getValues();
    const nowIst = Utilities.formatDate(new Date(), "Asia/Kolkata", "yyyy-MM-dd HH:mm:ss");
    const todayIst = nowIst.slice(0, 10);
    for (let i = 1; i < rows.length; i++) {
      if (String(rows[i][0] || "").trim() !== keyClean) continue;
      const r = i + 1;
      const prevSeen = String(rows[i][8] || "").trim();
      sheet.getRange(r, 9).setValue(nowIst);
      if (errText) {
        sheet.getRange(r, 13).setValue(errText);
      } else {
        const total = (Number(rows[i][10]) || 0) + 1;
        const today = prevSeen.slice(0, 10) === todayIst ? (Number(rows[i][11]) || 0) + 1 : 1;
        sheet.getRange(r, 11).setValue(total);
        sheet.getRange(r, 12).setValue(today);
        if (rows[i][12]) sheet.getRange(r, 13).setValue("");
      }
      break;
    }
  } catch (e) {}
}

// Resolve a sheet/tab title from an optional gid (else the first sheet).
function _sheetTitle(sheetId, gid, token) {
  const url =
    "https://sheets.googleapis.com/v4/spreadsheets/" +
    encodeURIComponent(sheetId) +
    "?fields=sheets.properties(sheetId,title,index)";
  const resp = UrlFetchApp.fetch(url, {
    method: "get",
    headers: { Authorization: "Bearer " + token },
    muteHttpExceptions: true,
  });
  if (resp.getResponseCode() !== 200) {
    throw new Error("Sheets meta: " + resp.getContentText());
  }
  const sheets = (JSON.parse(resp.getContentText()).sheets || []).map(
    (s) => s.properties
  );
  if (!sheets.length) throw new Error("Spreadsheet has no sheets.");
  if (gid !== undefined && gid !== null && String(gid) !== "") {
    const want = Number(gid);
    for (let i = 0; i < sheets.length; i++) {
      if (Number(sheets[i].sheetId) === want) return sheets[i].title;
    }
  }
  // First by index.
  sheets.sort((a, b) => (a.index || 0) - (b.index || 0));
  return sheets[0].title;
}

function _quoteSheet(title) {
  return "'" + String(title).replace(/'/g, "''") + "'";
}

/* ================= SERVICE ACCOUNT TOKEN ================== */

function _getAccessToken(scope) {
  const cache = CacheService.getScriptCache();
  const cacheKey = "gtoken_" + scope;
  const cached = cache.get(cacheKey);
  if (cached) return cached;

  const saRaw = PropertiesService.getScriptProperties().getProperty("SA_JSON");
  if (!saRaw) throw new Error("SA_JSON script property is not set.");
  const creds = JSON.parse(saRaw);

  const now = Math.floor(Date.now() / 1000);
  const header = { alg: "RS256", typ: "JWT" };
  const claim = {
    iss: creds.client_email,
    scope: scope,
    aud: "https://oauth2.googleapis.com/token",
    exp: now + 3600,
    iat: now,
  };
  const toSign =
    _b64url(Utilities.newBlob(JSON.stringify(header)).getBytes()) +
    "." +
    _b64url(Utilities.newBlob(JSON.stringify(claim)).getBytes());
  const signature = Utilities.computeRsaSha256Signature(toSign, creds.private_key);
  const jwt = toSign + "." + _b64url(signature);

  const resp = UrlFetchApp.fetch("https://oauth2.googleapis.com/token", {
    method: "post",
    payload: {
      grant_type: "urn:ietf:params:oauth:grant-type:jwt-bearer",
      assertion: jwt,
    },
    muteHttpExceptions: true,
  });
  const data = JSON.parse(resp.getContentText());
  if (!data.access_token) {
    throw new Error("Token error: " + resp.getContentText());
  }
  // Cache a little under the real 1h expiry.
  cache.put(cacheKey, data.access_token, 3000);
  return data.access_token;
}

function _b64url(bytes) {
  return Utilities.base64EncodeWebSafe(bytes).replace(/=+$/, "");
}

/* ==================== ACTIVITY LOG ======================== */
// A hidden record of what each user does. Lives in an "Activity" tab of this
// same License Sheet. Never breaks the main flow if it fails.

function _logActivity(f) {
  try {
    const ss = SpreadsheetApp.getActiveSpreadsheet();
    let sh = ss.getSheetByName("Activity");
    if (!sh) {
      sh = ss.insertSheet("Activity", ss.getSheets().length);
      sh.appendRow([
        "Timestamp", "License Key", "User", "Action", "Site", "Target ID", "Tab", "Title", "Live URL",
      ]);
    }
    const ts = Utilities.formatDate(new Date(), "Asia/Kolkata", "yyyy-MM-dd HH:mm:ss");
    sh.appendRow([
      ts,
      f.key || "",
      _userForKey(f.key),
      f.action || "",
      f.site || "",
      f.target || "",
      f.tab || "",
      f.title || "",
      f.url || "",
    ]);
  } catch (e) {
    // Logging must never stop a real request.
  }
}

function _userForKey(key) {
  if (!key) return "";
  const cache = CacheService.getScriptCache();
  const hit = cache.get("user_" + key);
  if (hit !== null) return hit;
  let name = "";
  try {
    const rows = SpreadsheetApp.getActiveSpreadsheet().getSheets()[0].getDataRange().getValues();
    for (let i = 1; i < rows.length; i++) {
      if (String(rows[i][0]).trim() === String(key).trim()) {
        name = String(rows[i][1] || "").trim();
        break;
      }
    }
  } catch (e) {}
  cache.put("user_" + key, name, 300);
  return name;
}

/* ======================== HELPERS ========================= */

function _parseAllowedSites(raw) {
  if (!raw || raw.toUpperCase() === "ALL" || raw === "*") {
    return ["ALL"];
  }
  const parts = raw
    .split(",")
    .map((s) => s.trim().toLowerCase())
    .filter((s) => s.length > 0);
  return parts.length ? parts : ["ALL"];
}

function _json(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(
    ContentService.MimeType.JSON
  );
}
