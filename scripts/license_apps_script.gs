/**
 * AutoPoster Pro — Google Apps Script License API
 *
 * Setup (1 minute):
 * 1. Open your "Auto Poster License" Google Sheet.
 * 2. Go to Extensions -> Apps Script.
 * 3. Paste this entire file and Save.
 * 4. Click Deploy -> New deployment -> Type: Web app.
 *    - Execute as: Me
 *    - Who has access: Anyone
 * 5. Copy the Web App URL and paste it in .env as LICENSE_API_URL=...
 *    (or set DEFAULT_LICENSE_API_URL in src/license_manager.py).
 */

const API_SECRET = "AUTOPOSTER_PRO_2026_SECRET";

function doGet() {
  return _json({ ok: true, service: "AutoPoster Pro License API" });
}

function doPost(e) {
  try {
    const body = JSON.parse((e && e.postData && e.postData.contents) || "{}");
    if (body.secret !== API_SECRET) {
      return _json({ valid: false, message: "Unauthorized API request." });
    }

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

    // Ensure Column G header ("Allowed Sites") exists
    if (String(rows[0][6] || "").trim() === "") {
      sheet.getRange(1, 7).setValue("Allowed Sites");
    }

    const todayIst = Utilities.formatDate(new Date(), "Asia/Kolkata", "yyyy-MM-dd");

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

      const allowedSites = _parseAllowedSites(rawAllowed);

      return _json({
        valid: true,
        message: "Active (" + userName + ")",
        user_name: userName,
        expires_at: expiryStr,
        allowed_sites: allowedSites,
      });
    }

    return _json({ valid: false, message: "Invalid License Key." });
  } catch (err) {
    return _json({ valid: false, message: "License API error: " + String(err) });
  }
}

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

