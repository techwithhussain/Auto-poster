import base64, json, os, shutil, sqlite3, sys, tempfile, ctypes, ctypes.wintypes
from pathlib import Path

# Get AES key
local_state_path = Path(os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\User Data\Local State"))
with open(local_state_path, "r", encoding="utf-8") as f:
    local_state = json.load(f)

encrypted_key_b64 = local_state["os_crypt"]["encrypted_key"]
encrypted_key = base64.b64decode(encrypted_key_b64)[5:]  # strip "DPAPI" prefix

class DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", ctypes.wintypes.DWORD),
                ("pbData", ctypes.POINTER(ctypes.c_char))]

p = ctypes.create_string_buffer(encrypted_key, len(encrypted_key))
blobin  = DATA_BLOB(ctypes.sizeof(p), p)
blobout = DATA_BLOB()
ctypes.windll.crypt32.CryptUnprotectData(ctypes.byref(blobin), None, None, None, None, 0, ctypes.byref(blobout))
key = ctypes.string_at(blobout.pbData, blobout.cbData)
ctypes.windll.kernel32.LocalFree(blobout.pbData)
print(f"Key length: {len(key)} bytes")

# Read one cookie
cookie_db = Path(os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\User Data\Default\Network\Cookies"))
with tempfile.NamedTemporaryFile(suffix='.db', delete=False) as tmp:
    tmp_path = Path(tmp.name)
shutil.copy2(str(cookie_db), str(tmp_path))

conn = sqlite3.connect(f"file:{tmp_path}?mode=ro&immutable=1", uri=True)
cur = conn.cursor()
cur.execute("SELECT name, value, encrypted_value FROM cookies WHERE host_key LIKE '%odoo.com%' AND name='session_id'")
row = cur.fetchone()
conn.close()
tmp_path.unlink(missing_ok=True)

if not row:
    print("No session_id cookie found!")
    sys.exit(1)

name, value, enc = row
print(f"name={name!r} value={value!r} enc_len={len(enc)}")
print(f"enc prefix: {enc[:5]}")

# Try decrypt
try:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    prefix = enc[:3]
    print(f"Prefix bytes: {prefix}")
    if prefix in (b'v10', b'v11'):
        nonce = enc[3:15]
        ciphertext = enc[15:]
        aesgcm = AESGCM(key)
        decrypted = aesgcm.decrypt(nonce, ciphertext, None)
        print(f"Decrypted OK: {decrypted[:40]}...")
    else:
        print("No v10/v11 prefix — trying DPAPI direct decrypt")
except Exception as e:
    print(f"Decryption error: {e}")

