====================================================
  QUIZLET AUTO POSTER - Employee Guide (Hinglish)
====================================================

YEH TOOL KYA KARTA HAI?
------------------------
Yeh tool automatically Google Doc se content padta hai
aur Quizlet pe study guides post karta hai.
Phir live URLs Google Sheet mein save karta hai.


====================================================
  ROZNANA KA KAAM (Posting Karna)
====================================================

STEP 1: START_KARO.bat double-click karo
         (Yeh sabse important file hai)

STEP 2: Chrome apne aap khulega
         Quizlet.com pe apne account se LOGIN karo

STEP 3: Yahan wapas aao → ENTER dabao

STEP 4: Script apne aap sab kuch karti rahegi
         Screen pe sab dikh raha hoga

STEP 5: "SAB POSTS HO GAYE!" dikhega jab sab done ho


====================================================
  GOOGLE DOC YA SHEET CHANGE KARNA
====================================================

Jab naya employee setup karna ho ya
naya Google Doc/Sheet use karna ho:

STEP 1: SETTINGS_CHANGE_KARO.bat double-click karo

STEP 2: Notepad mein yeh 2 lines dikhenge:
         GOOGLE_DOC_ID=xxxxxxxxxxxxx
         GOOGLE_SHEET_ID=xxxxxxxxxxxxx

STEP 3: ID kaise nikale?
-------------------------------------------------
Google Doc ka ID:
Link: https://docs.google.com/document/d/[ID YAHAN HAI]/edit
Example: 13BhjMkAt3mCi-E_5ODkbEq5xfA4pgXDfSOxiTtZHBrg

Google Sheet ka ID:
Link: https://docs.google.com/spreadsheets/d/[ID YAHAN HAI]/edit
Example: 1SPwnjQ2TcI4qnZl9YZSIN4XwvSs55BxF1-xHw7T3KzY
-------------------------------------------------

STEP 4: Purani ID hata kar nayi ID daalo

STEP 5: File → Save (Ctrl+S) → Notepad band karo

STEP 6: Ab START_KARO.bat chalao


====================================================
  ZARURI YAAD RAKHO
====================================================

✓ Pehle Google Doc/Sheet mein yeh email ko
  EDITOR access dena zaroori hai:
  forum-bot@automation-new-516305.iam.gserviceaccount.com

  Kaise dein:
  1. Google Doc/Sheet kholo
  2. Share button click karo (upar dahine)
  3. Upar email paste karo
  4. "Editor" select karo
  5. Send karo

✓ service_account.json file ko kabhi delete mat karo
  (Yeh Google ki permission file hai)

✓ Quizlet pe agar "Press & Hold" aaye:
  Chrome mein woh button press karo aur hold karo
  Script 30 second automatically wait karegi


====================================================
  BEECH MEIN ROKNA
====================================================

Ctrl+C dabao → Y dabao → Script ruk jayegi

DOBARA CHALAO: START_KARO.bat phir se double-click karo
Jo posts ho chuke the woh SKIP honge - duplicate nahi hoga!


====================================================
  CMD KYA HOTA HAI?
====================================================

CMD = Command Prompt = Woh black screen
Aapko CMD directly use NAHI karna - 
.bat files automatically CMD use karti hain
Aap sirf double-click karo, baaki sab automatic!


====================================================
  PROBLEM AAYE TOH
====================================================

Problem: Chrome connect nahi hua
Hal    : START_KARO.bat dobara chalao

Problem: "Not logged in"
Hal    : Chrome mein Quizlet login karo, phir Enter dabao

Problem: Posting fail ho rahi hai
Hal    : Script dobara chalao - khud retry karegi

Problem: Kuch aur
Hal    : Manager ko screenshot bhejo


====================================================
  FILES KA MATLAB
====================================================

START_KARO.bat          = MAIN FILE - isi se sab kuch hota hai
SETTINGS_CHANGE_KARO.bat = Doc/Sheet ID change karna
HELP_MENU.bat           = Help aur shortcuts
README_GUIDE.txt        = Yeh file (poori guide)
service_account.json    = Google permission - KABHI MAT HATAO
.env                    = Settings file - sirf SETTINGS_CHANGE se badlo

====================================================

