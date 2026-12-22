"""Windows DPAPI, current-user scope. Never return stored credentials to a browser."""
import json
import win32crypt
from . import database


def scope(cfg):
    return f"AI_Sentries/{cfg['slot']}/{cfg['host']}:{cfg['port']}".encode()


def save(cfg, user, password, active, auto=False):
    blob = win32crypt.CryptProtectData(
        json.dumps([user, password]).encode(), "AI Sentries", scope(cfg), None, None, 1
    )
    with database.connection(True) as c:
        if active():
            c.execute(
                "INSERT INTO camera_accounts(slot,payload) VALUES (?,?) ON CONFLICT(slot) DO UPDATE SET payload=excluded.payload",
                (cfg["slot"], blob),
            )
            set_startup(c, cfg["slot"], auto)


def set_startup(c, slot, enabled):
    c.execute(
        """INSERT INTO camera_startup(slot,enabled,paused) VALUES(?,?,0)
                ON CONFLICT(slot) DO UPDATE SET enabled=excluded.enabled,paused=0""",
        (slot, enabled),
    )


def pause(c, slot):
    c.execute("UPDATE camera_startup SET paused=1 WHERE slot=? AND enabled=1", (slot,))


def resumed(slot, active):
    with database.connection(True) as c:
        if active():
            c.execute("UPDATE camera_startup SET paused=0 WHERE slot=?", (slot,))


def load(c, cfg):
    row = c.execute(
        "SELECT payload FROM camera_accounts WHERE slot=?", (cfg["slot"],)
    ).fetchone()
    if row is None:
        return None
    try:
        return json.loads(
            win32crypt.CryptUnprotectData(row[0], scope(cfg), None, None, 1)[1]
        )
    except Exception:
        return None


def forget(c, slot):
    c.execute("DELETE FROM camera_accounts WHERE slot=?", (slot,))
