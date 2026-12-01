"""
Export Chrome cookies for odoo.com using Windows DPAPI decryption.
Works while Chrome is CLOSED. Decrypts the encrypted_value column.

Usage:
    python scripts\export_chrome_cookies.py
"""

import base64, json, os, shutil, sqlite3, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).parent.parent
SESSION_DIR = ROOT / "sessions"
OUTPUT_FILE = SESSION_DIR / "odoo_help.json"
DOMAIN = "odoo.com"

CHROME_LOCAL_STATE = Path(os.path.expandvars(
    r"%LOCALAPPDATA%\Google\Chrome\User Data\Local State"
))
CHROME_COOKIES = Path(os.path.expandvars(
    r"%LOCALAPPDATA%\Google\Chrome\User Data\Default\Network\Cookies"
))


def get_encryption_key() -> bytes:
    """Read Chrome's AES key from Local State (encrypted with DPAPI)."""
    import ctypes, ctypes.wintypes

    with open(CHROME_LOCAL_STATE, "r", encoding="utf-8") as f:
        local_state = json.load(f)

    # Base64-encoded DPAPI-encrypted key
    encrypted_key_b64 = local_state["os_crypt"]["encrypted_key"]
    encrypted_key = base64.b64decode(encrypted_key_b64)

    # Remove "DPAPI" prefix (first 5 bytes)
    encrypted_key = encrypted_key[5:]

    # Decrypt with Windows DPAPI
    class DATA_BLOB(ctypes.Structure):
        _fields_ = [("cbData", ctypes.wintypes.DWORD),
                    ("pbData", ctypes.POINTER(ctypes.c_char))]

    p = ctypes.create_string_buffer(encrypted_key, len(encrypted_key))
    blobin = DATA_BLOB(ctypes.sizeof(p), p)
    blobout = DATA_BLOB()
    retval = ctypes.windll.crypt32.CryptUnprotectData(
        ctypes.byref(blobin), None, None, None, None, 0, ctypes.byref(blobout)
    )
    if not retval:
        raise RuntimeError("DPAPI decryption failed")

    result = ctypes.string_at(blobout.pbData, blobout.cbData)
    ctypes.windll.kernel32.LocalFree(blobout.pbData)
    return result


def decrypt_value(encrypted_value: bytes, key: bytes) -> str:
    """Decrypt a Chrome cookie value using AES-256-GCM."""
    try:
        from Crypto.Cipher import AES  # pycryptodome
    except ImportError:
        try:
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM
            # v10 format: b'v10' + 12-byte nonce + ciphertext
            if encrypted_value[:3] == b"v10" or encrypted_value[:3] == b"v11":
                nonce = encrypted_value[3:15]
                ciphertext = encrypted_value[15:]
                aesgcm = AESGCM(key)
                return aesgcm.decrypt(nonce, ciphertext, None).decode("utf-8")
        except ImportError:
            pass
        # Fallback: Windows DPAPI (older Chrome / no v10 prefix)
        return _dpapi_decrypt_value(encrypted_value)

    # pycryptodome path
    if encrypted_value[:3] in (b"v10", b"v11"):
        nonce = encrypted_value[3:15]
        ciphertext = encrypted_value[15:-16]
        tag = encrypted_value[-16:]
        cipher = AES.new(key, AES.MODE_GCM, nonce=nonce)
        return cipher.decrypt_and_verify(ciphertext, tag).decode("utf-8")

    return _dpapi_decrypt_value(encrypted_value)


def _dpapi_decrypt_value(encrypted_value: bytes) -> str:
    """Fallback: decrypt with DPAPI (old Chrome format)."""
    import ctypes, ctypes.wintypes

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [("cbData", ctypes.wintypes.DWORD),
                    ("pbData", ctypes.POINTER(ctypes.c_char))]

    p = ctypes.create_string_buffer(encrypted_value, len(encrypted_value))
    blobin = DATA_BLOB(ctypes.sizeof(p), p)
    blobout = DATA_BLOB()
    retval = ctypes.windll.crypt32.CryptUnprotectData(
        ctypes.byref(blobin), None, None, None, None, 0, ctypes.byref(blobout)
    )
    if not retval:
        return ""
    result = ctypes.string_at(blobout.pbData, blobout.cbData).decode("utf-8", errors="replace")
    ctypes.windll.kernel32.LocalFree(blobout.pbData)
    return result


def main():
    SESSION_DIR.mkdir(exist_ok=True)
    print(f"=== Chrome Cookie Exporter for {DOMAIN} ===\n")

    # Get AES key
    print("[1/3] Reading Chrome encryption key ...")
    try:
        key = get_encryption_key()
        print(f"      Key OK ({len(key)} bytes)")
    except Exception as e:
        print(f"      [!] Key read failed: {e}")
        print("      Make sure Chrome is CLOSED and you're on Windows")
        sys.exit(1)

    # Copy cookie DB
    print("[2/3] Reading Chrome cookie database ...")
    if not CHROME_COOKIES.exists():
        print(f"      [!] Cookie DB not found: {CHROME_COOKIES}")
        sys.exit(1)

    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tmp:
        tmp_path = Path(tmp.name)
    try:
        shutil.copy2(str(CHROME_COOKIES), str(tmp_path))
    except PermissionError:
        tmp_path.unlink(missing_ok=True)
        print("      [!] Permission denied — Chrome must be CLOSED completely")
        print("          Run: taskkill /f /im chrome.exe  (then try again)")
        sys.exit(1)

    conn = sqlite3.connect(f"file:{tmp_path}?mode=ro&immutable=1", uri=True)
    cur  = conn.cursor()
    cur.execute(
        "SELECT name, value, encrypted_value, host_key, path, is_secure, expires_utc "
        "FROM cookies WHERE host_key LIKE ?",
        (f"%{DOMAIN}%",)
    )
    rows = cur.fetchall()
    conn.close()
    tmp_path.unlink(missing_ok=True)

    print(f"      Found {len(rows)} cookie rows for {DOMAIN}")
    if not rows:
        print("      [!] No cookies — make sure you're logged in to odoo.com in Chrome before closing it")
        sys.exit(1)

    # Decrypt and build storage_state
    print("[3/3] Decrypting cookies ...")
    pw_cookies = []
    decrypted_count = 0
    for name, value, encrypted_value, host_key, path, is_secure, expires_utc in rows:
        # Try plain value first, then decrypt
        if value:
            cookie_value = value
        elif encrypted_value:
            try:
                cookie_value = decrypt_value(encrypted_value, key)
                decrypted_count += 1
            except Exception:
                cookie_value = ""
        else:
            cookie_value = ""

        expires_unix = int((expires_utc / 1_000_000) - 11644473600) if expires_utc else -1
        domain = host_key if host_key.startswith(".") else host_key

        pw_cookies.append({
            "name":     name,
            "value":    cookie_value,
            "domain":   domain,
            "path":     path or "/",
            "expires":  expires_unix,
            "httpOnly": False,
            "secure":   bool(is_secure),
            "sameSite": "Lax",
        })

    storage_state = {"cookies": pw_cookies, "origins": []}

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(storage_state, f, indent=2)

    # Show key cookies (non-sensitive names)
    key_cookies = [c["name"] for c in pw_cookies if c["value"]]
    print(f"      Decrypted {decrypted_count}/{len(rows)} cookies")
    print(f"      Cookies with values: {key_cookies}")

    has_session = any(c["name"] == "session_id" and c["value"] for c in pw_cookies)
    if has_session:
        print(f"\n[OK] ✓ session_id found — login session captured!")
    else:
        print(f"\n[WARN] session_id empty — you may need to log in to odoo.com in Chrome first")

    print(f"      Saved → {OUTPUT_FILE}\n")
    print("Next step — dry-run test:")
    print("  .venv\\Scripts\\python.exe scripts\\post_with_chrome.py --dry-run --limit 2")


if __name__ == "__main__":
    main()
