"""Provision the single bank-review admin used by the class prototype.

Required environment values:
  ADMIN_EMAIL
  ADMIN_PASSWORD
  BANK_REVIEW_KEY_ENCRYPTION_KEY (64 hex characters)
  MASTER_KEY and LOOKUP_KEY (as used by the existing project)
"""
import json
import os
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import App as application  # noqa: E402
import DB as db  # noqa: E402
import Hooks as hooks  # noqa: E402
import key_management  # noqa: E402
from werkzeug.security import generate_password_hash  # noqa: E402


def main():
    email = os.environ.get("ADMIN_EMAIL", "").strip().lower()
    password = os.environ.get("ADMIN_PASSWORD", "")
    name = os.environ.get("ADMIN_NAME", "Bank Review Admin").strip()
    if not email or not password:
        raise SystemExit("Set ADMIN_EMAIL and ADMIN_PASSWORD before provisioning.")
    if len(password) < 12:
        raise SystemExit("ADMIN_PASSWORD must be at least 12 characters.")

    with application.app.app_context():
        conn = db.get_db()
        if conn.execute(
            "SELECT 1 FROM users WHERE email_lookup=?",
            (application.lookup_hash(email),),
        ).fetchone():
            raise SystemExit("An account already uses ADMIN_EMAIL; choose another address.")

        stamp = application.iso(application.now())
        cursor = conn.execute(
            "INSERT INTO users (email_lookup, nik_lookup, password_hash, profile, cipher, "
            "account_number, balance, consent_at, created_at, role) "
            "VALUES (?,?,?,?,?,?,?,?,?,'admin')",
            (
                application.lookup_hash(email),
                application.lookup_hash(f"bank-admin:{email}"),
                generate_password_hash(password),
                b"",
                hooks.cipher_for("profile"),
                application.new_account_number(conn),
                0,
                stamp,
                stamp,
            ),
        )
        admin_id = cursor.lastrowid
        profile = json.dumps({"full_name": name, "email": email}).encode()
        conn.execute(
            "UPDATE users SET profile=? WHERE id=?",
            (hooks.protect(profile, user_id=admin_id, purpose="profile"), admin_id),
        )
        key_id = secrets.token_urlsafe(18)
        public_pem, encrypted_private = key_management.generate_admin_keypair(
            admin_id, key_id
        )
        conn.execute(
            "INSERT INTO admin_keys (admin_id,key_id,public_key_pem,"
            "encrypted_private_key,algorithm,active,created_at) "
            "VALUES (?,?,?,?,?,1,?)",
            (admin_id, key_id, public_pem, encrypted_private, "RSA-OAEP-SHA256", stamp),
        )
        conn.commit()
        print(f"Provisioned admin user id {admin_id} with reviewer key id {key_id}.")


if __name__ == "__main__":
    main()
