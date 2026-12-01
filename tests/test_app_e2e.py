"""
Full flow through Flask: register, login, download, for each cipher.
"""
import hashlib
import importlib
import io
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

from pypdf import PdfWriter

BE = str(Path(__file__).resolve().parents[1] / "BE")


def load_app(cipher, tmp):
    os.environ.update(
        MASTER_KEY="e2e",
        DB_PATH=f"{tmp}/t.db",
        STORAGE_DIR=f"{tmp}/st",
        RUANG_SIGNING_KEY_ENCRYPTION_KEY="12" * 32,
        BANK_REVIEW_KEY_ENCRYPTION_KEY="34" * 32,
    )
    if cipher:
        os.environ["CIPHER"] = cipher
    else:
        os.environ.pop("CIPHER", None)
    if BE not in sys.path:
        sys.path.insert(0, BE)
    for m in ("Hooks", "DB", "App"):
        sys.modules.pop(m, None)
    return importlib.import_module("App")


def seed_reviewer(mod):
    """Sediakan reviewer dummy agar pendaftaran masuk ke alur persetujuan."""
    with mod.app.app_context():
        conn = mod.db.get_db()
        stamp = mod.iso(mod.now())
        conn.execute(
            "INSERT INTO users (email_lookup,nik_lookup,password_hash,profile,cipher,"
            "account_number,consent_at,created_at,role) VALUES (?,?,?,?,?,?,?,?,?)",
            ("reviewer-email", "reviewer-nik", "unused", b"unused", "aes",
             "880000000000", stamp, stamp, "admin"),
        )
        conn.execute(
            "INSERT INTO admin_keys (admin_id,key_id,public_key_pem,"
            "encrypted_private_key,created_at) VALUES (?,?,?,?,?)",
            (1, "reviewer_dummy", b"dummy", b"dummy", stamp),
        )
        conn.commit()


FORM = dict(full_name="Budi Santoso", nik="3578012345670001", email="budi@mail.com",
            phone="08123456789", date_of_birth="2000-05-01", address="Jl. Raya No. 1 Surabaya",
            password="rahasia123", consent_pdp="true", consent_signature="true")


def make_pdf():
    output = io.BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=250, height=250)
    writer.write(output)
    return output.getvalue()


class E2E(unittest.TestCase):
    def run_cipher(self, cipher):
        with tempfile.TemporaryDirectory() as tmp:
            mod = load_app(cipher, tmp)
            app = mod.app
            seed_reviewer(mod)
            c = app.test_client()
            files = {"ktp": os.urandom(5000), "supporting_doc": make_pdf(),
                     "selfie_video": os.urandom(400000)}
            names = {"ktp": "ktp.jpg", "supporting_doc": "slip.pdf", "selfie_video": "v.mp4"}
            data = dict(FORM, **{k: (io.BytesIO(v), names[k]) for k, v in files.items()})
            r = c.post("/api/register", data=data, content_type="multipart/form-data")
            self.assertEqual(r.status_code, 201, r.json)
            self.assertTrue(r.json["signing_key_created"])
            self.assertEqual(r.json["signed_documents"], ["supporting_doc"])
            tok = c.post("/api/login", json={"email": "budi@mail.com", "password": "rahasia123"}).json["token"]
            h = {"Authorization": f"Bearer {tok}"}
            self.assertEqual(c.get("/api/me/application", headers=h).json["status"], "pending_request")
            self.assertEqual(c.get("/api/me", headers=h).status_code, 403)
            with app.app_context():
                conn = mod.db.get_db()
                conn.execute("UPDATE account_applications SET status='approved' WHERE user_id=2")
                conn.commit()
            me = c.get("/api/me", headers=h).json
            self.assertEqual(me["profile"]["nik"], FORM["nik"])
            for k, v in files.items():
                got = c.get(f"/api/me/documents/{k}", headers=h).data
                if k == "supporting_doc":
                    self.assertIn(b"/adbe.pkcs7.detached", got)
                    result = c.get(
                        f"/api/me/documents/{k}/verify", headers=h
                    )
                    self.assertEqual(result.json["status"], "VALID")
                else:
                    self.assertEqual(
                        hashlib.sha256(got).digest(),
                        hashlib.sha256(v).digest(),
                        k,
                    )
            # no token means 401
            self.assertEqual(c.get("/api/me").status_code, 401)
            # nothing readable in DB or storage
            conn = sqlite3.connect(f"{tmp}/t.db")
            raw_db = conn.execute("SELECT profile FROM users WHERE role='customer'").fetchone()[0]
            conn.close()
            self.assertNotIn(b"3578012345670001", raw_db)
            self.assertNotIn(b"Budi", raw_db)
            for p in Path(f"{tmp}/st").rglob("*.bin"):
                for k, v in files.items():
                    self.assertNotIn(v[:64], p.read_bytes())
            # a damaged file gives an error, not wrong data
            p = next(Path(f"{tmp}/st").rglob("*.bin"))
            b = bytearray(p.read_bytes()); b[40] ^= 1; p.write_bytes(bytes(b))
            codes = {c.get(f"/api/me/documents/{k}", headers=h).status_code for k in files}
            self.assertIn(500, codes)

    def test_default_policy(self):
        # each data type uses its own cipher (check blob and DB column)
        import ciphers
        with tempfile.TemporaryDirectory() as tmp:
            mod = load_app(None, tmp)
            seed_reviewer(mod)
            c = mod.app.test_client()
            files = {"ktp": (io.BytesIO(os.urandom(2000)), "k.jpg"),
                     "supporting_doc": (io.BytesIO(make_pdf()), "s.pdf"),
                     "selfie_video": (io.BytesIO(os.urandom(2000)), "v.mp4")}
            r = c.post("/api/register", data=dict(FORM, **files), content_type="multipart/form-data")
            self.assertEqual(r.status_code, 201, r.json)
            conn = sqlite3.connect(f"{tmp}/t.db")
            expected = {"ktp": "des", "supporting_doc": "rc4", "selfie_video": "aes"}
            for kind, path, cipher in conn.execute("SELECT kind, path, cipher FROM documents"):
                blob_id = Path(path).read_bytes()[2]
                self.assertEqual(ciphers._BY_ID[blob_id].name, expected[kind], kind)
                self.assertEqual(cipher, expected[kind], kind)
            profile_blob, cipher = conn.execute("SELECT profile, cipher FROM users WHERE role='customer'").fetchone()
            self.assertEqual((ciphers._BY_ID[profile_blob[2]].name, cipher), ("aes", "aes"))
            conn.close()

    def test_customer_signing_and_admin_review_verification(self):
        with tempfile.TemporaryDirectory() as tmp:
            mod = load_app("aes", tmp)
            app = mod.app
            seed_reviewer(mod)
            with app.app_context():
                reviewer_public, reviewer_private = mod.key_management.generate_admin_keypair(
                    1, "reviewer_dummy"
                )
                db_conn = mod.db.get_db()
                db_conn.execute(
                    "UPDATE admin_keys SET public_key_pem=?,encrypted_private_key=? "
                    "WHERE id=1",
                    (reviewer_public, reviewer_private),
                )
                db_conn.commit()

            client = app.test_client()
            pdf_data = make_pdf()
            data = dict(
                FORM,
                ktp=(io.BytesIO(pdf_data), "ktp.pdf"),
                supporting_doc=(io.BytesIO(pdf_data), "supporting.pdf"),
                selfie_video=(io.BytesIO(b"selfie-video"), "video.mp4"),
            )
            response = client.post(
                "/api/register", data=data, content_type="multipart/form-data"
            )
            self.assertEqual(response.status_code, 201, response.json)
            self.assertEqual(
                set(response.json["signed_documents"]),
                {"ktp", "supporting_doc"},
            )
            customer_token = client.post(
                "/api/login",
                json={"email": "budi@mail.com", "password": "rahasia123"},
            ).json["token"]
            customer_headers = {"Authorization": f"Bearer {customer_token}"}

            key_response = client.get("/api/me/keys", headers=customer_headers)
            self.assertEqual(key_response.status_code, 200, key_response.json)
            self.assertTrue(key_response.json["has_key"])
            self.assertFalse(any("private" in key for key in key_response.json))
            result = client.get(
                "/api/me/documents/supporting_doc/verify",
                headers=customer_headers,
            )
            self.assertEqual(result.status_code, 200, result.json)
            self.assertEqual(result.json["status"], "VALID")
            ktp_result = client.get(
                "/api/me/documents/ktp/verify", headers=customer_headers
            )
            self.assertEqual(ktp_result.json["status"], "VALID")
            download = client.get(
                "/api/me/documents/supporting_doc", headers=customer_headers
            )
            self.assertEqual(download.status_code, 200)
            self.assertIn(b"/adbe.pkcs7.detached", download.data)
            with app.app_context():
                db_conn = mod.db.get_db()
                encrypted_private = db_conn.execute(
                    "SELECT encrypted_private_key FROM user_keys WHERE user_id=2"
                ).fetchone()[0]
                stored_path = db_conn.execute(
                    "SELECT path FROM documents WHERE user_id=2 AND kind='supporting_doc'"
                ).fetchone()[0]
                signature_status = db_conn.execute(
                    "SELECT signature_status FROM documents "
                    "WHERE user_id=2 AND kind='supporting_doc'"
                ).fetchone()[0]
                actions = {
                    row["action"] for row in db_conn.execute(
                        "SELECT action FROM application_audit WHERE actor_id=2"
                    )
                }
                signature_consent_at, submitted_at = db_conn.execute(
                    "SELECT signature_consent_at,submitted_at "
                    "FROM account_applications WHERE user_id=2"
                ).fetchone()
            self.assertNotIn(b"PRIVATE KEY", encrypted_private)
            self.assertNotIn(b"/adbe.pkcs7.detached", Path(stored_path).read_bytes())
            self.assertEqual(signature_status, "signed")
            self.assertTrue({
                "signing_key_generated", "document_signed",
                "document_signature_verified",
            }.issubset(actions))
            self.assertEqual(signature_consent_at, submitted_at)

            signed_pdf = download.data
            with app.app_context():
                db_conn = mod.db.get_db()
                application = db_conn.execute(
                    "SELECT id FROM account_applications WHERE user_id=2"
                ).fetchone()
                dek = mod.key_management.new_dek()
                wrapped_dek = mod.key_management.wrap_dek(reviewer_public, dek)
                db_conn.execute(
                    "UPDATE account_applications SET status='pending_review',"
                    "package_imported_at=?,wrapped_dek=? WHERE id=?",
                    (mod.iso(mod.now()), wrapped_dek, application["id"]),
                )
                review_path = Path(tmp) / "st" / "review.pdf.bin"
                review_path.parent.mkdir(parents=True, exist_ok=True)
                encrypted_review = mod.key_management.encrypt_review_document(
                    dek, signed_pdf, application_id=application["id"],
                    user_id=2, kind="supporting_doc",
                )
                review_path.write_bytes(encrypted_review)
                db_conn.execute(
                    "INSERT INTO application_review_documents "
                    "(application_id,kind,original_name,mime,path,size,sha256,created_at) "
                    "VALUES (?,?,?,?,?,?,?,?)",
                    (application["id"], "supporting_doc", "supporting.pdf",
                     "application/pdf", str(review_path), len(signed_pdf),
                     hashlib.sha256(signed_pdf).hexdigest(), mod.iso(mod.now())),
                )
                admin_token = "admin-review-token"
                db_conn.execute(
                    "INSERT INTO sessions (token_hash,user_id,expires_at) VALUES (?,?,?)",
                    (hashlib.sha256(admin_token.encode()).hexdigest(), 1,
                     mod.iso(mod.now() + mod.timedelta(hours=1))),
                )
                db_conn.commit()

            blocked_sign = client.post(
                "/api/me/documents/supporting_doc/sign",
                headers=customer_headers,
            )
            self.assertEqual(blocked_sign.status_code, 409, blocked_sign.json)
            admin_result = client.get(
                f"/api/admin/applications/{application['id']}"
                "/documents/supporting_doc/verify",
                headers={"Authorization": f"Bearer {admin_token}"},
            )
            self.assertEqual(admin_result.status_code, 200, admin_result.json)
            self.assertEqual(admin_result.json["status"], "VALID")

    def test_registration_requires_explicit_signature_consent(self):
        with tempfile.TemporaryDirectory() as tmp:
            mod = load_app("aes", tmp)
            seed_reviewer(mod)
            client = mod.app.test_client()
            form = dict(FORM)
            del form["consent_signature"]
            data = dict(
                form,
                ktp=(io.BytesIO(make_pdf()), "ktp.pdf"),
                supporting_doc=(io.BytesIO(make_pdf()), "supporting.pdf"),
                selfie_video=(io.BytesIO(b"selfie-video"), "video.mp4"),
            )
            response = client.post(
                "/api/register", data=data, content_type="multipart/form-data"
            )
            self.assertEqual(response.status_code, 422, response.json)
            self.assertIn("consent_signature", response.json["fields"])
            with mod.app.app_context():
                conn = mod.db.get_db()
                self.assertEqual(
                    conn.execute(
                        "SELECT COUNT(*) FROM users WHERE role='customer'"
                    ).fetchone()[0],
                    0,
                )

    def test_registration_rejects_invalid_pdf_without_partial_account(self):
        with tempfile.TemporaryDirectory() as tmp:
            mod = load_app("aes", tmp)
            seed_reviewer(mod)
            client = mod.app.test_client()
            data = dict(
                FORM,
                ktp=(io.BytesIO(b"not a PDF"), "ktp.pdf"),
                supporting_doc=(io.BytesIO(make_pdf()), "supporting.pdf"),
                selfie_video=(io.BytesIO(b"selfie-video"), "video.mp4"),
            )
            response = client.post(
                "/api/register", data=data, content_type="multipart/form-data"
            )
            self.assertEqual(response.status_code, 422, response.json)
            with mod.app.app_context():
                conn = mod.db.get_db()
                self.assertEqual(
                    conn.execute(
                        "SELECT COUNT(*) FROM users WHERE role='customer'"
                    ).fetchone()[0],
                    0,
                )
                self.assertEqual(
                    conn.execute("SELECT COUNT(*) FROM user_keys").fetchone()[0],
                    0,
                )

    def test_layered(self): self.run_cipher("layered")
    def test_aes(self): self.run_cipher("aes")
    def test_des(self): self.run_cipher("des")
    def test_rc4(self): self.run_cipher("rc4")


if __name__ == "__main__":
    unittest.main()
