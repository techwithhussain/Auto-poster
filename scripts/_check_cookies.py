import sqlite3, shutil, tempfile, os, json
from pathlib import Path

cookie_db = Path(os.path.expandvars(r'%LOCALAPPDATA%\Google\Chrome\User Data\Default\Network\Cookies'))
with tempfile.NamedTemporaryFile(suffix='.db', delete=False) as tmp:
    tmp_path = Path(tmp.name)
shutil.copy2(str(cookie_db), str(tmp_path))
conn = sqlite3.connect(f'file:{tmp_path}?mode=ro&immutable=1', uri=True)
cur = conn.cursor()
cur.execute("SELECT name, value, encrypted_value, host_key, path, is_secure, expires_utc FROM cookies WHERE host_key LIKE '%odoo.com%'")
rows = cur.fetchall()
conn.close()
Path(tmp_path).unlink(missing_ok=True)

print(f"Total cookies: {len(rows)}")
for r in rows[:5]:
    print(f"  name={r[0]!r:30s} value_len={len(r[1])} enc_len={len(r[2])} host={r[3]}")

