import sqlite3

from flask import current_app, g

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    email_lookup   TEXT UNIQUE NOT NULL,  -- HMAC(email), untuk login tanpa menyimpan email polos sebagai kunci
    nik_lookup     TEXT UNIQUE NOT NULL,  -- HMAC(NIK), untuk cek duplikat
    password_hash  TEXT NOT NULL,
    profile        BLOB NOT NULL,         -- JSON data pribadi yang dilindungi hooks.protect
    cipher         TEXT NOT NULL DEFAULT 'none',
    account_number TEXT UNIQUE NOT NULL,
    balance        INTEGER NOT NULL DEFAULT 0,
    consent_at     TEXT NOT NULL,         -- persetujuan pemrosesan data (UU PDP / GDPR)
    created_at     TEXT NOT NULL,
    role           TEXT NOT NULL DEFAULT 'customer'
);

CREATE TABLE IF NOT EXISTS documents (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER NOT NULL REFERENCES users(id),
    kind          TEXT NOT NULL,          -- ktp | supporting_doc | selfie_video
    original_name TEXT NOT NULL,
    mime          TEXT NOT NULL,
    path          TEXT NOT NULL,
    size          INTEGER NOT NULL,       -- ukuran file asli (plaintext)
    sha256        TEXT NOT NULL,          -- hash file asli, untuk cek integritas saat diunduh
    cipher        TEXT NOT NULL DEFAULT 'none',
    signature_status TEXT NOT NULL DEFAULT 'not_signed',
    created_at    TEXT NOT NULL,
    UNIQUE (user_id, kind)
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id),
    expires_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS admin_keys (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    admin_id              INTEGER NOT NULL REFERENCES users(id),
    key_id                TEXT UNIQUE NOT NULL,
    public_key_pem        BLOB NOT NULL,
    encrypted_private_key BLOB NOT NULL,
    algorithm             TEXT NOT NULL DEFAULT 'RSA-OAEP-SHA256',
    active                INTEGER NOT NULL DEFAULT 1,
    created_at            TEXT NOT NULL,
    UNIQUE (admin_id, key_id)
);

CREATE TABLE IF NOT EXISTS user_keys (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id               INTEGER NOT NULL REFERENCES users(id),
    key_id                TEXT UNIQUE NOT NULL,
    public_key_pem        BLOB NOT NULL,
    certificate_pem       BLOB NOT NULL,
    encrypted_private_key BLOB NOT NULL,
    algorithm             TEXT NOT NULL DEFAULT 'RSA-PKCS1v15-SHA256',
    active                INTEGER NOT NULL DEFAULT 1,
    created_at            TEXT NOT NULL,
    UNIQUE (user_id, key_id)
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_user_keys_one_active
    ON user_keys(user_id) WHERE active=1;

CREATE TABLE IF NOT EXISTS account_applications (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id             INTEGER NOT NULL UNIQUE REFERENCES users(id),
    status              TEXT NOT NULL CHECK (status IN (
                            'pending_key_delivery', 'pending_review', 'approved', 'rejected'
                        )),
    submitted_at        TEXT NOT NULL,
    signature_consent_at TEXT,
    requested_at        TEXT,
    reviewed_by         INTEGER REFERENCES users(id),
    reviewed_at         TEXT,
    decision_reason     TEXT,
    admin_key_id        INTEGER REFERENCES admin_keys(id),
    wrapped_dek         BLOB,
    package_imported_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_applications_status_submitted
    ON account_applications(status, submitted_at);

CREATE TABLE IF NOT EXISTS application_review_documents (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id INTEGER NOT NULL REFERENCES account_applications(id) ON DELETE CASCADE,
    kind           TEXT NOT NULL,
    original_name  TEXT NOT NULL,
    mime           TEXT NOT NULL,
    path           TEXT NOT NULL,
    size           INTEGER NOT NULL,
    sha256         TEXT NOT NULL,
    created_at     TEXT NOT NULL,
    UNIQUE (application_id, kind)
);

CREATE TABLE IF NOT EXISTS application_audit (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id INTEGER REFERENCES account_applications(id),
    actor_id       INTEGER REFERENCES users(id),
    action         TEXT NOT NULL,
    document_kind  TEXT,
    outcome        TEXT NOT NULL,
    created_at     TEXT NOT NULL,
    detail         TEXT
);
"""


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DB_PATH"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(_exc=None):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def init_db(app):
    app.teardown_appcontext(close_db)
    with app.app_context():
        conn = get_db()
        conn.executescript(SCHEMA)
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(users)")}
        if "role" not in columns:
            conn.execute(
                "ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'customer'"
            )
        app_columns = {row["name"] for row in conn.execute("PRAGMA table_info(account_applications)")}
        if "signature_consent_at" not in app_columns:
            conn.execute(
                "ALTER TABLE account_applications ADD COLUMN signature_consent_at TEXT"
            )
        document_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(documents)")
        }
        if "signature_status" not in document_columns:
            conn.execute(
                "ALTER TABLE documents ADD COLUMN signature_status "
                "TEXT NOT NULL DEFAULT 'not_signed'"
            )
        if "requested_at" not in app_columns:
            conn.execute("ALTER TABLE account_applications ADD COLUMN requested_at TEXT")
        conn.execute("UPDATE account_applications SET requested_at=submitted_at "
                     "WHERE wrapped_dek IS NOT NULL AND requested_at IS NULL")
        conn.commit()
