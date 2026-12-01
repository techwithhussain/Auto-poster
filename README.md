# Multi-Site Forum Posting Automation

Automates reading multiple tabs from a **Google Doc** (1 tab = 1 post: Title + Description), posting each to an **Odoo-style forum** via **Playwright** with saved login cookies, and logging every **Live URL** to a **Google Sheet** (with duplicate protection).

---

## 1. Setup Environment

```powershell
cd f:\automation
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
playwright install chromium
```

Copy `.env.example` to `.env` and fill in your credentials:

```powershell
Copy-Item .env.example .env
```

---

## 2. Google Service Account Setup (One-Time)

1. Go to [Google Cloud Console](https://console.cloud.google.com/) and create/select a project.
2. Enable both APIs:
   - **Google Docs API**
   - **Google Sheets API**
3. Go to **IAM & Admin -> Service Accounts -> Create Service Account**.
4. Create a **JSON Key** and save it as `f:\automation\service_account.json`.
5. Open `service_account.json`, copy the `client_email` address (looks like `...@...iam.gserviceaccount.com`), and **Share** both:
   - Your **Google Doc** (Viewer access is enough)
   - Your **Google Sheet** (Editor access required)
   with that `client_email`.

---

## 3. Google Doc Tab Format

Inside each tab of your Google Doc, either use labels:

```text
Title: Your Post Title Here
Description:
Your full post description goes here...
```

or simply put the **Title on the first non-empty line** and the **Description below it**. Both formats are parsed automatically.

---

## 4. Daily Usage

### Step A: Save Login Session Once (Recommended)
```powershell
python main.py --site odoo_help --headed --setup-login
```
*(If a CAPTCHA/human verification appears, complete it once in the browser window and press Enter in the terminal—your cookies are saved to `sessions/odoo_help.json`.)*

### Step B: Dry-Run (Verify Tabs & Form Without Posting)
```powershell
python main.py --site odoo_help --dry-run
```

### Step C: Run Live Posting & Save URLs to Google Sheet
```powershell
python main.py --site odoo_help --delay 3
```

### Using a Different Website or Daily Doc
- Pass a new daily Google Doc / Sheet directly:
  ```powershell
  python main.py --site odoo_help --doc "https://docs.google.com/document/d/..." --sheet "https://docs.google.com/spreadsheets/d/..."
  ```
- Override website URL and login credentials on the fly without editing `sites.yaml`:
  ```powershell
  python main.py --site custom_site --login-url "https://site2.com/web/login" --ask-url "https://site2.com/forum/help-1/ask" --email "me@site2.com" --password "pass"
  ```
- Or add a permanent profile in `sites.yaml` and store credentials in `.env`.

