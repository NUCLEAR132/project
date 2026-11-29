from login_pass import enc
from database import get_db

DEFAULT_PASSWORD_HASH = "0.0080715744432558590.00680735194009530250.0079743265583973550.0092385490615579120.00466789847320820"

_state = {"authenticated": False}


def _hash(password):
    return enc(password, 10283)


def _stored_hash():
    try:
        conn = get_db()
        row = conn.execute("SELECT value FROM settings WHERE key = 'admin_password_hash'").fetchone()
        conn.close()
        if row and row["value"]:
            return row["value"]
    except Exception:
        pass
    return DEFAULT_PASSWORD_HASH


def is_authenticated():
    return _state["authenticated"]


def login(password):
    if not password:
        return False
    if _hash(password) == _stored_hash():
        _state["authenticated"] = True
        return True
    return False


def logout():
    _state["authenticated"] = False


def change_password(old_password, new_password):
    if not old_password or not new_password:
        return False
    if _hash(old_password) != _stored_hash():
        return False
    conn = get_db()
    conn.execute(
        "INSERT OR REPLACE INTO settings (key, value) VALUES ('admin_password_hash', ?)",
        (_hash(new_password),),
    )
    conn.commit()
    conn.close()
    return True
