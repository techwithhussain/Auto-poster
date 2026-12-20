# Raasta 2 — Google key ko server pe le jaana (deploy steps)

Is update ke baad app ke andar koi Google key nahi rahegi. Doc padhna aur Sheet
likhna — dono Apps Script server se honge. Users ko apni Doc/Sheet pehle jaisa hi
`forum-bot@...` email se share rakhna hai, kuch naya nahi karna.

## 1. Apps Script update karo (ek baar)

1. License wali Google Sheet kholo → **Extensions → Apps Script**.
2. Puraana code hata ke, `scripts/license_apps_script.gs` ka **poora naya code** paste karo. Save.
3. **Project Settings (⚙️) → Script properties → Add script property** mein ye daalo:
   - `SA_JSON` = nayi `service_account.json` file ka **poora text** (pura `{ ... }` copy-paste).
   - `API_SECRET` = **abhi mat daalo / khaali chhodo.** (Taaki purane users ki license band na ho. Secret baad mein, sab update ho jayein tab badlenge.)
4. **Deploy → Manage deployments → (pencil ✏️ edit) → Version: New version → Deploy.**
   - Zaroori: *New version* karo, taaki Web App ka **URL wahi rahe**. Naya deployment URL badal dega.

## 2. Server ko test karo (app build karne se pehle)

Apne dev PC (F:\automation) par:

1. `.env` mein temporary ye line add karo: `GOOGLE_REMOTE=1`
   (aur agar `GOOGLE_LOCAL=1` hai to use `#` laga ke band kar do.)
2. App chalao. Kisi Doc + Sheet pe **Test Access** aur ek **test post** karo.
3. Agar dono server ke through chal gaye → server sahi deploy hua. ✅
4. Test ke baad `.env` wapas kar do (`GOOGLE_REMOTE` hata do, `GOOGLE_LOCAL=1` wapas).

Agar error aaye to Apps Script mein **Executions** (left menu) dekho — galti wahan dikhti hai.

## 3. Build aur release

1. Version badhao (version.json + AutoPosterPro.iss → 1.4.25).
2. `python build_installer.py` (ab ye key bundle NAHI karega).
3. Inno Setup se `AutoPosterPro_Setup.exe` banao.
4. `python scripts/make_release_manifest.py 1.4.25 "Server-side Google access"` chalao.
5. GitHub Release `v1.4.25` banao, Setup.exe upload karo, version.json push karo.
6. Users **Check Update** karenge → naya build aayega → Google access server se chalega,
   aur unke atke hue app theek ho jayenge.

## Activity log — aapka chhupa hua control (users ko nahi dikhta)

Naye server code mein ek **Activity log** hai. Jab bhi koi user Doc padhta hai ya
post karta hai, License Sheet mein ek **"Activity"** tab apne aap banti/bharti jati
hai:

`Time | License Key | User | Action | Site | Target ID | Tab | Title | Live URL`

- Users ki app mein iska koi nishaan nahi — sirf aap License Sheet mein dekhoge.
- Kaun, kab, kaunsi site pe, kya (title + live URL) post kar raha hai — sab yahan.
- Kisi ko band karna ho: License tab mein uska **Status = BLOCKED** kar do.

> Note: kyunki content ab server se guzarta hai, apne license terms mein ek line
> rakhna behtar hai ("app usage/content ko server process karta hai") — kानूनी
> suraksha ke liye. Screen pe kuch dikhane ki zaroorat nahi.

## ⚠️ Code badla hai — dobara deploy karo

Activity log jodne ke liye `license_apps_script.gs` badla hai. Isliye:
1. Apps Script mein naya code phir se paste karo (Ctrl+A, delete, paste, Save).
2. **Deploy → Manage deployments → ✏️ Edit → Version: New version → Deploy.**
   (URL wahi rahega.)
Pehli baar DOC READ / POST hone par "Activity" tab khud ban jayegi.

## Abhi kya server pe gaya, kya baaki hai

- ✅ Google Doc padhna (posting ke liye)
- ✅ Google Sheet padhna (duplicate check) aur likhna (live URL)
- ⏳ **Verify Links** aur **Index boost** abhi server pe nahi — wo agle update mein.
  (Posting poori tarah server se chalti hai.)

## Baad mein (sab users update ho jayein tab)

- Apps Script mein `API_SECRET` ek naya lamba secret daalo, aur app ke `.env` /
  `DEFAULT_LICENSE_API_SECRET` mein wahi set karke ek aur build do. Isse purana
  public secret bhi bekaar ho jayega.
