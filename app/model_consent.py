"""Bind an affirmative choice to the recipient displayed on the user's screen."""
from . import llm
from .errors import ApiError


def allowed(db, uid):
    return db.execute(
        "SELECT 1 FROM model_consents WHERE uid=? AND provider=?", (uid, llm.provider())
    ).fetchone() is not None


def update(db, uid, enabled, displayed_provider):
    if enabled:
        if displayed_provider != llm.provider():
            raise ApiError(409, "PROVIDER_CHANGED", "AI 제공자를 확인한 뒤 다시 동의해 주세요.")
        change = db.execute(
            """INSERT INTO model_consents(uid,provider) VALUES(?,?)
            ON CONFLICT(uid) DO UPDATE SET provider=excluded.provider
            WHERE model_consents.provider<>excluded.provider""", (uid, displayed_provider)
        )
    else:
        change = db.execute("DELETE FROM model_consents WHERE uid=?", (uid,))
    # Retire legacy permission for requests served by older deployments.
    db.execute("UPDATE preferences SET consent=0 WHERE uid=? AND consent<>0", (uid,))
    if change.rowcount:
        db.execute("UPDATE cycles SET scan='{}' WHERE uid=?", (uid,))
        db.execute("UPDATE preferences SET profile_version=profile_version+1 WHERE uid=?", (uid,))
