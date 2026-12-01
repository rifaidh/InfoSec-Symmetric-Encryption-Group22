import hashlib
import hmac
import io
import json
import mimetypes
import os
import re
import secrets
import sqlite3
from datetime import date, datetime, timedelta, timezone
from functools import wraps
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, g, jsonify, render_template, request, send_file
from werkzeug.security import check_password_hash, generate_password_hash

import ciphers
import DB as db
import Hooks as hooks
import key_management
import pdf_signing

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR.parent / ".env")
STORAGE_DIR = Path(os.environ.get("STORAGE_DIR", BASE_DIR / "storage"))
LOOKUP_KEY = os.environ.get("LOOKUP_KEY", "dev-only-change-me").encode()
BANK_REVIEW_WHATSAPP = os.environ.get("BANK_REVIEW_WHATSAPP", "6285718899160").strip()
SESSION_HOURS = 24

ALLOWED_FILES = {
    "ktp": {".jpg", ".jpeg", ".png", ".pdf"},
    "supporting_doc": {".pdf", ".doc", ".docx", ".xls", ".xlsx"},
    "selfie_video": {".mp4", ".webm", ".mov"},
}
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PHONE_RE = re.compile(r"^(\+62|62|0)8\d{8,12}$")

app = Flask(
    __name__,
    template_folder=str(BASE_DIR.parent / "FE" / "templates"),
    static_folder=str(BASE_DIR.parent / "FE" / "static"),
)
app.config["MAX_CONTENT_LENGTH"] = 60 * 1024 * 1024
app.config["DB_PATH"] = os.environ.get("DB_PATH", str(BASE_DIR / "mbanking.db"))
db.init_db(app)


# ---------- helpers ----------
def now():
    return datetime.now(timezone.utc)


def iso(dt):
    return dt.isoformat(timespec="seconds")


def lookup_hash(value: str) -> str:
    return hmac.new(LOOKUP_KEY, value.encode(), hashlib.sha256).hexdigest()


def err(message, status, **extra):
    return jsonify({"error": message, **extra}), status


@app.errorhandler(ciphers.IntegrityError)
def integrity_failed(_e):
    return err("Integrity check failed (data corrupted or modified)", 500)


def require_auth(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        header = request.headers.get("Authorization", "")
        if not header.startswith("Bearer "):
            return err("Token tidak ada", 401)
        token_hash = hashlib.sha256(header[7:].encode()).hexdigest()
        row = db.get_db().execute(
            "SELECT s.user_id, u.role FROM sessions s "
            "JOIN users u ON u.id=s.user_id "
            "WHERE s.token_hash=? AND s.expires_at>?",
            (token_hash, iso(now())),
        ).fetchone()
        if not row:
            return err("Sesi tidak valid atau sudah habis", 401)
        g.user_id, g.role, g.token_hash = row["user_id"], row["role"], token_hash
        return fn(*args, **kwargs)

    return wrapper


def require_role(role):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if getattr(g, "role", None) != role:
                return err("Akses tidak diizinkan", 403)
            return fn(*args, **kwargs)
        return wrapper
    return decorator


def require_active_customer(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if getattr(g, "role", None) != "customer":
            return err("Endpoint ini hanya untuk nasabah aktif", 403)
        row = db.get_db().execute(
            "SELECT status FROM account_applications WHERE user_id=?",
            (g.user_id,),
        ).fetchone()
        if row and row["status"] != "approved":
            return err("Akun belum aktif", 403, application_status=row["status"])
        return fn(*args, **kwargs)
    return wrapper


def audit_application(conn, application_id, actor_id, action, outcome,
                      document_kind=None, detail=None):
    conn.execute(
        "INSERT INTO application_audit "
        "(application_id,actor_id,action,document_kind,outcome,created_at,detail) "
        "VALUES (?,?,?,?,?,?,?)",
        (application_id, actor_id, action, document_kind, outcome, iso(now()), detail),
    )


def audit_customer_security(conn, user_id, action, outcome, document_kind=None,
                            detail=None):
    application = conn.execute(
        "SELECT id FROM account_applications WHERE user_id=?", (user_id,)
    ).fetchone()
    audit_application(
        conn, application["id"] if application else None, user_id, action,
        outcome, document_kind, detail[:500] if detail else None,
    )


def active_user_signing_key(conn, user_id):
    return conn.execute(
        "SELECT * FROM user_keys WHERE user_id=? AND active=1 ORDER BY id DESC LIMIT 1",
        (user_id,),
    ).fetchone()


def public_signing_key_info(row):
    metadata = pdf_signing.certificate_metadata(row["certificate_pem"])
    return {
        "has_key": True,
        "key_id": row["key_id"],
        "algorithm": row["algorithm"],
        "created_at": row["created_at"],
        "subject": metadata["subject"],
        "expires_at": metadata["expires_at"],
        "fingerprint_sha256": metadata["fingerprint_sha256"],
        "public_key_pem": row["public_key_pem"].decode("ascii"),
        "certificate_pem": row["certificate_pem"].decode("ascii"),
    }


def validate_registration(form, files):
    e = {}
    d = {k: form.get(k, "").strip() for k in
         ("full_name", "nik", "email", "phone", "date_of_birth", "address")}

    if len(d["full_name"]) < 3:
        e["full_name"] = "Minimal 3 karakter"
    if not re.fullmatch(r"\d{16}", d["nik"]):
        e["nik"] = "NIK harus 16 digit angka"
    if not EMAIL_RE.match(d["email"]):
        e["email"] = "Format email tidak valid"
    if not PHONE_RE.match(d["phone"]):
        e["phone"] = "Nomor HP Indonesia tidak valid (contoh 08123456789)"
    if len(d["address"]) < 10:
        e["address"] = "Alamat terlalu pendek"
    try:
        dob = date.fromisoformat(d["date_of_birth"])
        t = date.today()
        age = t.year - dob.year - ((t.month, t.day) < (dob.month, dob.day))
        if age < 17:
            e["date_of_birth"] = "Usia minimal 17 tahun"
    except ValueError:
        e["date_of_birth"] = "Format harus YYYY-MM-DD"

    password = form.get("password", "")
    if len(password) < 8:
        e["password"] = "Minimal 8 karakter"
    if form.get("consent_pdp", "").lower() not in ("true", "1", "on", "yes"):
        e["consent_pdp"] = "Persetujuan pemrosesan data pribadi wajib"
    if form.get("consent_signature", "").lower() not in ("true", "1", "on", "yes"):
        e["consent_signature"] = "Persetujuan tanda tangan digital wajib"

    uploads = {}
    for kind, exts in ALLOWED_FILES.items():
        f = files.get(kind)
        if not f or not f.filename:
            e[kind] = "File wajib diunggah"
            continue
        ext = Path(f.filename).suffix.lower()
        if ext not in exts:
            e[kind] = f"Ekstensi harus salah satu dari {sorted(exts)}"
            continue
        data = f.read()
        if not data:
            e[kind] = "File kosong"
            continue
        uploads[kind] = (Path(f.filename).name, data)
    return d, password, uploads, e


def new_account_number(conn):
    while True:
        number = "88" + "".join(str(secrets.randbelow(10)) for _ in range(10))
        if not conn.execute("SELECT 1 FROM users WHERE account_number=?", (number,)).fetchone():
            return number


# ---------- routes ----------
@app.get("/")
def index():
    return render_template("index.html")


@app.get("/admin")
def admin_page():
    return render_template("admin.html")


@app.get("/api/health")
def health():
    return jsonify({"status": "ok"})


@app.post("/api/register")
def register():
    """multipart/form-data: data pribadi + 3 file (ktp, supporting_doc, selfie_video)."""
    d, password, uploads, errors = validate_registration(request.form, request.files)
    if errors:
        return err("Validasi gagal", 422, fields=errors)

    conn = db.get_db()
    reviewer = conn.execute(
        "SELECT id, key_id, public_key_pem FROM admin_keys "
        "WHERE active=1 ORDER BY id LIMIT 1"
    ).fetchone()
    if not reviewer:
        return err("Pendaftaran belum tersedia: admin bank belum diprovisikan", 503)

    email_h, nik_h = lookup_hash(d["email"].lower()), lookup_hash(d["nik"])
    if conn.execute("SELECT 1 FROM users WHERE email_lookup=? OR nik_lookup=?",
                    (email_h, nik_h)).fetchone():
        return err("Email atau NIK sudah terdaftar", 409)

    written = []
    try:
        ts = iso(now())
        cur = conn.execute(
            "INSERT INTO users (email_lookup, nik_lookup, password_hash, profile, cipher,"
            " account_number, consent_at, created_at, role) VALUES (?,?,?,?,?,?,?,?,?)",
            (email_h, nik_h, generate_password_hash(password), b"", hooks.cipher_for("profile"),
             new_account_number(conn), ts, ts, "customer"),
        )
        uid = cur.lastrowid
        profile = json.dumps({**d, "email": d["email"].lower()}).encode()
        conn.execute("UPDATE users SET profile=? WHERE id=?",
                     (hooks.protect(profile, user_id=uid, purpose="profile"), uid))

        app_cursor = conn.execute(
            "INSERT INTO account_applications "
            "(user_id,status,submitted_at,signature_consent_at,admin_key_id) "
            "VALUES (?,?,?,?,?)",
            (uid, "pending_key_delivery", ts, ts, reviewer["id"]),
        )
        application_id = app_cursor.lastrowid

        key_id, public_pem, certificate_pem, encrypted_private_key = (
            pdf_signing.generate_user_keypair(
                uid, d["full_name"], d["email"].lower()
            )
        )
        conn.execute(
            "INSERT INTO user_keys "
            "(user_id,key_id,public_key_pem,certificate_pem,encrypted_private_key,"
            "algorithm,created_at) VALUES (?,?,?,?,?,?,?)",
            (uid, key_id, public_pem, certificate_pem, encrypted_private_key,
             pdf_signing.ALGORITHM, ts),
        )
        private_key = pdf_signing.load_user_private_key(
            encrypted_private_key, uid, key_id
        )

        user_dir = STORAGE_DIR / str(uid)
        user_dir.mkdir(parents=True, exist_ok=True)
        signed_documents = []
        for kind, (name, data) in uploads.items():
            if kind in ("ktp", "supporting_doc") and Path(name).suffix.lower() == ".pdf":
                data = pdf_signing.sign_pdf(data, private_key, certificate_pem)
                uploads[kind] = (name, data)
                signed_documents.append(kind)
            path = user_dir / f"{secrets.token_hex(16)}.bin"
            path.write_bytes(hooks.protect(data, user_id=uid, purpose=kind))
            written.append(path)
            conn.execute(
                "INSERT INTO documents (user_id, kind, original_name, mime, path, size,"
                " sha256, cipher, signature_status, created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (uid, kind, name, mimetypes.guess_type(name)[0] or "application/octet-stream",
                 str(path), len(data), hashlib.sha256(data).hexdigest(),
                 hooks.cipher_for(kind),
                 "signed" if kind in signed_documents else "not_signed", ts),
            )
        audit_application(
            conn, application_id, uid, "signing_key_generated", "success",
            detail="during_registration",
        )
        for kind in signed_documents:
            audit_application(
                conn, application_id, uid, "document_signed", "success", kind,
                detail="during_registration",
            )
        audit_application(conn, application_id, uid, "application_submitted", "success")
        conn.commit()
    except pdf_signing.PDFSigningError as exc:
        conn.rollback()
        for path in written:
            path.unlink(missing_ok=True)
        status = 503 if isinstance(exc, pdf_signing.SigningConfigurationError) else 422
        return err(str(exc), status)
    except Exception:
        conn.rollback()
        for p in written:
            p.unlink(missing_ok=True)
        raise

    signing_summary = (
        f"{len(signed_documents)} dokumen PDF ditandatangani."
        if signed_documents
        else "Tidak ada file PDF yang dapat ditandatangani; file non-PDF tidak ditandatangani."
    )
    return jsonify({
        "message": (
            "Pendaftaran diterima. Key pair tanda tangan dibuat otomatis. "
            + signing_summary
        ),
        "application_id": application_id,
        "status": "pending_request",
        "signing_key_created": True,
        "signed_documents": signed_documents,
    }), 201


@app.post("/api/login")
def login():
    body = request.get_json(silent=True) or {}
    email, password = str(body.get("email", "")).lower(), str(body.get("password", ""))
    conn = db.get_db()
    user = conn.execute("SELECT id, password_hash, role FROM users WHERE email_lookup=?",
                        (lookup_hash(email),)).fetchone()
    if not user or not check_password_hash(user["password_hash"], password):
        return err("Email atau password salah", 401)

    token = secrets.token_urlsafe(32)
    conn.execute("INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (?,?,?)",
                 (hashlib.sha256(token.encode()).hexdigest(), user["id"],
                  iso(now() + timedelta(hours=SESSION_HOURS))))
    application = conn.execute(
        "SELECT status,requested_at FROM account_applications WHERE user_id=?", (user["id"],)
    ).fetchone()
    conn.commit()
    return jsonify({
        "token": token,
        "expires_in_hours": SESSION_HOURS,
        "role": user["role"],
        "application_status": ("pending_request" if application and application["status"] == "pending_key_delivery" and not application["requested_at"] else application["status"]) if application else "approved",
    })


@app.get("/api/session")
@require_auth
def session_info():
    application = db.get_db().execute(
        "SELECT status,requested_at FROM account_applications WHERE user_id=?", (g.user_id,)
    ).fetchone()
    return jsonify({
        "role": g.role,
        "application_status": ("pending_request" if application and application["status"] == "pending_key_delivery" and not application["requested_at"] else application["status"]) if application else "approved",
    })


@app.post("/api/logout")
@require_auth
def logout():
    conn = db.get_db()
    conn.execute("DELETE FROM sessions WHERE token_hash=?", (g.token_hash,))
    conn.commit()
    return jsonify({"message": "Logout berhasil"})


@app.get("/api/me/application")
@require_auth
@require_role("customer")
def my_application():
    conn = db.get_db()
    row = conn.execute(
        "SELECT a.id,a.status,a.requested_at,a.wrapped_dek,a.submitted_at,a.reviewed_at,a.decision_reason,u.profile "
        "FROM account_applications a JOIN users u ON u.id=a.user_id WHERE a.user_id=?",
        (g.user_id,),
    ).fetchone()
    documents = conn.execute(
        "SELECT kind,original_name,mime,size,signature_status "
        "FROM documents WHERE user_id=? ORDER BY kind",
        (g.user_id,),
    ).fetchall()
    if not row:
        user = conn.execute(
            "SELECT account_number FROM users WHERE id=?", (g.user_id,)
        ).fetchone()
        return jsonify({
            "status": "approved",
            "account_number": user["account_number"],
            "documents": [dict(doc) for doc in documents],
        })
    result = dict(row)
    result.pop("wrapped_dek")
    result.pop("profile")
    profile = json.loads(hooks.unprotect(row["profile"], user_id=g.user_id, purpose="profile"))
    result["applicant_name"] = profile["full_name"]
    result["documents"] = [dict(doc) for doc in documents]
    result["key_package_ready"] = bool(row["wrapped_dek"])
    result["review_whatsapp"] = BANK_REVIEW_WHATSAPP if re.fullmatch(r"[1-9]\d{7,14}", BANK_REVIEW_WHATSAPP) else ""
    if row["status"] == "pending_key_delivery" and not row["requested_at"]:
        result["status"] = "pending_request"
    if row["status"] == "approved":
        user = db.get_db().execute(
            "SELECT account_number FROM users WHERE id=?", (g.user_id,)
        ).fetchone()
        result["account_number"] = user["account_number"]
    return jsonify(result)


@app.post("/api/admin/applications/<int:application_id>/request-access")
@require_auth
@require_role("admin")
def request_application_access(application_id):
    conn = db.get_db()
    row = conn.execute(
        "SELECT a.status,a.requested_at FROM account_applications a "
        "JOIN admin_keys k ON k.id=a.admin_key_id "
        "WHERE a.id=? AND k.admin_id=? AND k.active=1",
        (application_id, g.user_id),
    ).fetchone()
    if not row:
        return err("Aplikasi tidak ditemukan", 404)
    if row["status"] != "pending_key_delivery" or row["requested_at"]:
        return err("Permintaan akses sudah dibuat atau aplikasi telah diproses", 409)
    conn.execute("UPDATE account_applications SET requested_at=? WHERE id=?",
                 (iso(now()), application_id))
    audit_application(conn, application_id, g.user_id, "review_access_requested", "success")
    conn.commit()
    return jsonify({"status": "pending_key_delivery", "message": "Permintaan akses dikirim ke halaman applicant"})


@app.get("/api/me/application/review-material")
@require_auth
@require_role("customer")
def review_material():
    conn = db.get_db()
    row = conn.execute(
        "SELECT a.id,a.status,a.requested_at,a.wrapped_dek,k.key_id,k.public_key_pem "
        "FROM account_applications a JOIN admin_keys k ON k.id=a.admin_key_id "
        "WHERE a.user_id=? AND k.active=1", (g.user_id,),
    ).fetchone()
    if not row or row["status"] != "pending_key_delivery" or not row["requested_at"] or row["wrapped_dek"]:
        return err("Permintaan akses belum siap", 409)
    docs = conn.execute("SELECT kind,original_name,mime,size FROM documents WHERE user_id=?",
                        (g.user_id,)).fetchall()
    return jsonify({"application_id": row["id"], "user_id": g.user_id,
                    "key_id": row["key_id"], "public_key_pem": row["public_key_pem"].decode(),
                    "documents": [dict(doc) for doc in docs]})


@app.get("/api/me/application/review-material/<kind>")
@require_auth
@require_role("customer")
def review_original(kind):
    conn = db.get_db()
    row = conn.execute(
        "SELECT a.status,a.requested_at,a.wrapped_dek,d.path,d.sha256 "
        "FROM account_applications a JOIN documents d ON d.user_id=a.user_id "
        "WHERE a.user_id=? AND d.kind=?", (g.user_id, kind),
    ).fetchone()
    if not row or row["status"] != "pending_key_delivery" or not row["requested_at"] or row["wrapped_dek"]:
        return err("Dokumen tidak tersedia untuk pembagian", 403)
    data = hooks.unprotect(_stored_file(row["path"]).read_bytes(), user_id=g.user_id, purpose=kind)
    if not hmac.compare_digest(hashlib.sha256(data).hexdigest(), row["sha256"]):
        return err("Integritas dokumen gagal", 500)
    return send_file(io.BytesIO(data), mimetype="application/octet-stream",
                     as_attachment=True, download_name="review-original.bin")


@app.post("/api/me/application/grant-access")
@require_auth
@require_role("customer")
def grant_application_access():
    conn = db.get_db()
    row = conn.execute(
        "SELECT id,status,requested_at,wrapped_dek FROM account_applications WHERE user_id=?",
        (g.user_id,),
    ).fetchone()
    if not row or row["status"] != "pending_key_delivery" or not row["requested_at"] or row["wrapped_dek"]:
        return err("Permintaan akses tidak tersedia atau sudah dipenuhi", 409)
    import base64
    try:
        wrapped = base64.b64decode(request.form["wrapped_dek"], validate=True)
    except (KeyError, ValueError):
        return err("Kunci terbungkus tidak valid", 400)
    if len(wrapped) != 384:
        return err("Ukuran kunci terbungkus tidak valid", 400)
    docs = conn.execute("SELECT kind,original_name,mime,size,sha256 FROM documents "
                        "WHERE user_id=?", (g.user_id,)).fetchall()
    if len(docs) != 3 or set(request.files) != {d["kind"] for d in docs}:
        return err("Tiga salinan dokumen terenkripsi wajib dikirim", 400)
    written = []
    try:
        review_dir = STORAGE_DIR / "review" / str(row["id"])
        review_dir.mkdir(parents=True, exist_ok=True)
        for doc in docs:
            encrypted = request.files[doc["kind"]].read()
            if not encrypted.startswith(key_management.REVIEW_MAGIC) or len(encrypted) < 33 or len(encrypted) > 60 * 1024 * 1024:
                raise ValueError("Format salinan terenkripsi tidak valid")
            review_path = review_dir / f"{secrets.token_hex(16)}.bin"
            review_path.write_bytes(encrypted)
            written.append(review_path)
            conn.execute("INSERT INTO application_review_documents "
                         "(application_id,kind,original_name,mime,path,size,sha256,created_at) "
                         "VALUES (?,?,?,?,?,?,?,?)",
                         (row["id"], doc["kind"], doc["original_name"], doc["mime"],
                          str(review_path), doc["size"], doc["sha256"], iso(now())))
        conn.execute("UPDATE account_applications SET wrapped_dek=? WHERE id=? AND wrapped_dek IS NULL",
                     (wrapped, row["id"]))
        audit_application(conn, row["id"], g.user_id, "review_access_granted", "success")
        conn.commit()
    except (ValueError, OSError, sqlite3.IntegrityError):
        conn.rollback()
        for path in written:
            path.unlink(missing_ok=True)
        return err("Gagal menyimpan salinan dokumen review", 400)
    return jsonify({"status": "pending_key_delivery",
                    "message": "Paket kunci siap dikirim ke WhatsApp admin."})


@app.get("/api/me/application/key-package")
@require_auth
@require_role("customer")
def download_my_key_package():
    conn = db.get_db()
    row = conn.execute(
        "SELECT a.id,a.status,a.wrapped_dek,k.key_id "
        "FROM account_applications a JOIN admin_keys k ON k.id=a.admin_key_id "
        "WHERE a.user_id=?",
        (g.user_id,),
    ).fetchone()
    if not row or row["status"] not in ("pending_key_delivery", "pending_review"):
        return err("Paket kunci tidak tersedia", 404)
    if not row["wrapped_dek"]:
        return err("Setujui permintaan admin dahulu untuk membuat paket kunci", 409)
    package = key_management.make_key_package(
        row["id"], row["key_id"], row["wrapped_dek"]
    )
    audit_application(conn, row["id"], g.user_id, "key_package_exported", "success")
    conn.commit()
    return send_file(
        io.BytesIO(package),
        mimetype="application/json",
        as_attachment=True,
        download_name=f"ruang-application-{row['id']}-key-package.json",
    )


@app.get("/api/admin/applications")
@require_auth
@require_role("admin")
def admin_applications():
    rows = db.get_db().execute(
        "SELECT a.id,a.user_id,a.status,a.requested_at,a.submitted_at,u.profile "
        "FROM account_applications a JOIN users u ON u.id=a.user_id "
        "WHERE a.status IN ('pending_key_delivery','pending_review') "
        "ORDER BY a.submitted_at"
    ).fetchall()
    applications = []
    for row in rows:
        profile = json.loads(hooks.unprotect(
            row["profile"], user_id=row["user_id"], purpose="profile"
        ))
        applications.append({
            "id": row["id"],
            "status": "pending_request" if row["status"] == "pending_key_delivery" and not row["requested_at"] else row["status"],
            "submitted_at": row["submitted_at"],
            "full_name": profile.get("full_name", "Pemohon"),
            "email": profile.get("email", ""),
        })
    return jsonify({"applications": applications})


@app.get("/api/admin/applications/<int:application_id>")
@require_auth
@require_role("admin")
def admin_application_detail(application_id):
    conn = db.get_db()
    row = conn.execute(
        "SELECT a.*,u.id AS customer_id,u.profile "
        "FROM account_applications a JOIN users u ON u.id=a.user_id "
        "WHERE a.id=?",
        (application_id,),
    ).fetchone()
    if not row:
        return err("Aplikasi tidak ditemukan", 404)
    profile = json.loads(hooks.unprotect(
        row["profile"], user_id=row["customer_id"], purpose="profile"
    ))
    if row["status"] != "pending_review" or not row["package_imported_at"]:
        profile = {"full_name": profile.get("full_name"), "email": profile.get("email")}
    docs = conn.execute(
        "SELECT kind,original_name,mime,size FROM application_review_documents "
        "WHERE application_id=? ORDER BY kind",
        (application_id,),
    ).fetchall()
    return jsonify({
        "application": {
            "id": row["id"],
            "status": ("pending_request" if row["status"] == "pending_key_delivery"
                       and not row["requested_at"] else row["status"]),
            "submitted_at": row["submitted_at"],
            "reviewed_at": row["reviewed_at"],
            "decision_reason": row["decision_reason"],
            "requested_at": row["requested_at"],
        },
        "applicant": profile,
        "documents": [dict(doc) for doc in docs],
    })


@app.post("/api/admin/applications/<int:application_id>/key-package/import")
@require_auth
@require_role("admin")
def import_application_key_package(application_id):
    upload = request.files.get("package")
    body = request.get_json(silent=True) if request.is_json else None
    text_package = body.get("package_text") if isinstance(body, dict) else None
    if not upload and not isinstance(text_package, str):
        return err("Tempel teks paket kunci dari WhatsApp atau pilih file JSON", 400)
    try:
        package = key_management.parse_key_package(
            upload.stream.read(key_management.MAX_PACKAGE_BYTES + 1) if upload else
            text_package.strip().encode("utf-8")
        )
    except key_management.KeyManagementError:
        return err("Format paket kunci tidak valid", 400)
    if package["application_id"] != application_id:
        return err("Paket tidak cocok dengan aplikasi yang dipilih", 400)

    conn = db.get_db()
    row = conn.execute(
        "SELECT a.status,a.wrapped_dek,a.admin_key_id,k.key_id "
        "FROM account_applications a JOIN admin_keys k ON k.id=a.admin_key_id "
        "WHERE a.id=? AND k.admin_id=? AND k.active=1",
        (application_id, g.user_id),
    ).fetchone()
    if not row:
        return err("Aplikasi atau kunci reviewer tidak ditemukan", 404)
    if row["status"] != "pending_key_delivery":
        return err("Aplikasi tidak menunggu paket kunci", 409)
    if package["key_id"] != row["key_id"] or not hmac.compare_digest(
        package["wrapped_dek"], row["wrapped_dek"] or b""
    ):
        audit_application(conn, application_id, g.user_id,
                          "key_package_imported", "rejected")
        conn.commit()
        return err("Paket tidak sesuai dengan kunci reviewer atau aplikasi", 400)

    stamp = iso(now())
    conn.execute(
        "UPDATE account_applications SET status='pending_review',package_imported_at=? "
        "WHERE id=? AND status='pending_key_delivery'",
        (stamp, application_id),
    )
    audit_application(conn, application_id, g.user_id,
                      "key_package_imported", "success")
    conn.commit()
    return jsonify({"message": "Paket valid; aplikasi siap ditinjau",
                    "status": "pending_review"})


def _stored_file(path_value):
    path = Path(path_value).resolve()
    root = STORAGE_DIR.resolve()
    if not path.is_relative_to(root):
        raise ValueError("Stored file path is outside configured storage")
    return path


@app.get("/api/admin/applications/<int:application_id>/documents/<kind>")
@require_auth
@require_role("admin")
def admin_review_document(application_id, kind):
    conn = db.get_db()
    row = conn.execute(
        "SELECT a.status,a.user_id,a.admin_key_id,a.wrapped_dek,a.package_imported_at,"
        "k.admin_id,k.key_id,k.encrypted_private_key,k.active,"
        "d.original_name,d.mime,d.path,d.sha256 "
        "FROM account_applications a "
        "JOIN admin_keys k ON k.id=a.admin_key_id "
        "JOIN application_review_documents d ON d.application_id=a.id "
        "WHERE a.id=? AND d.kind=?",
        (application_id, kind),
    ).fetchone()
    if not row:
        return err("Dokumen aplikasi tidak ditemukan", 404)
    if row["admin_id"] != g.user_id or not row["active"]:
        return err("Akses tidak diizinkan", 403)
    if row["status"] != "pending_review" or not row["package_imported_at"]:
        return err("Dokumen belum dapat ditinjau", 403)
    try:
        private_key = key_management.load_admin_private_key(
            row["encrypted_private_key"], g.user_id, row["key_id"]
        )
        dek = key_management.unwrap_dek(private_key, row["wrapped_dek"])
        ciphertext = _stored_file(row["path"]).read_bytes()
        plaintext = key_management.decrypt_review_document(
            dek, ciphertext, application_id=application_id,
            user_id=row["user_id"], kind=kind
        )
    except (OSError, ValueError, key_management.KeyManagementError):
        audit_application(conn, application_id, g.user_id,
                          "review_document_opened", "failed", kind)
        conn.commit()
        return err("Dokumen gagal dibuka atau integritasnya tidak valid", 500)
    if not hmac.compare_digest(hashlib.sha256(plaintext).hexdigest(), row["sha256"]):
        audit_application(conn, application_id, g.user_id,
                          "review_document_opened", "failed", kind)
        conn.commit()
        return err("Integritas dokumen gagal diverifikasi", 500)
    audit_application(conn, application_id, g.user_id,
                      "review_document_opened", "success", kind)
    conn.commit()
    return send_file(
        io.BytesIO(plaintext),
        mimetype=row["mime"],
        as_attachment=True,
        download_name=row["original_name"],
    )


@app.post("/api/admin/applications/<int:application_id>/decision")
@require_auth
@require_role("admin")
def decide_application(application_id):
    body = request.get_json(silent=True) or {}
    decision = body.get("decision")
    reason = str(body.get("reason", "")).strip()
    if decision not in ("approve", "reject"):
        return err("Keputusan harus approve atau reject", 422)
    if decision == "reject" and not reason:
        return err("Alasan penolakan wajib diisi", 422)
    if len(reason) > 500:
        return err("Alasan maksimal 500 karakter", 422)

    conn = db.get_db()
    row = conn.execute(
        "SELECT a.id,a.status,a.package_imported_at "
        "FROM account_applications a JOIN admin_keys k ON k.id=a.admin_key_id "
        "WHERE a.id=? AND k.admin_id=?",
        (application_id, g.user_id),
    ).fetchone()
    if not row:
        return err("Aplikasi tidak ditemukan", 404)
    if row["status"] != "pending_review" or not row["package_imported_at"]:
        return err("Aplikasi belum siap diputuskan", 409)

    files = conn.execute(
        "SELECT path FROM application_review_documents WHERE application_id=?",
        (application_id,),
    ).fetchall()
    status = "approved" if decision == "approve" else "rejected"
    conn.execute(
        "UPDATE account_applications SET status=?,reviewed_by=?,reviewed_at=?,"
        "decision_reason=?,wrapped_dek=NULL,package_imported_at=NULL WHERE id=?",
        (status, g.user_id, iso(now()), reason if decision == "reject" else None,
         application_id),
    )
    conn.execute(
        "DELETE FROM application_review_documents WHERE application_id=?",
        (application_id,),
    )
    audit_application(conn, application_id, g.user_id,
                      f"application_{decision}d", "success",
                      detail=reason[:500] if decision == "reject" else None)
    conn.commit()
    for item in files:
        try:
            _stored_file(item["path"]).unlink(missing_ok=True)
        except (OSError, ValueError):
            app.logger.exception("Could not remove temporary review file")
    return jsonify({
        "message": "Aplikasi disetujui" if decision == "approve" else "Aplikasi ditolak",
        "status": status,
    })


@app.get("/api/me")
@require_auth
@require_active_customer
def me():
    conn = db.get_db()
    u = conn.execute("SELECT * FROM users WHERE id=?", (g.user_id,)).fetchone()
    profile = json.loads(hooks.unprotect(u["profile"], user_id=u["id"], purpose="profile"))
    docs = conn.execute("SELECT kind, original_name, mime, size, signature_status, created_at "
                        "FROM documents WHERE user_id=?", (g.user_id,)).fetchall()
    return jsonify({
        "profile": profile,
        "account": {"number": u["account_number"], "balance": u["balance"]},
        "consent_at": u["consent_at"],
        "documents": [dict(r) for r in docs],
    })


@app.get("/api/me/documents/<kind>")
@require_auth
@require_role("customer")
def download_document(kind):
    # Query selalu dibatasi user_id dari sesi: user hanya bisa mengambil file miliknya.
    row = db.get_db().execute("SELECT * FROM documents WHERE user_id=? AND kind=?",
                              (g.user_id, kind)).fetchone()
    if not row:
        return err("Dokumen tidak ditemukan", 404)
    data = hooks.unprotect(Path(row["path"]).read_bytes(), user_id=g.user_id, purpose=kind)
    if hashlib.sha256(data).hexdigest() != row["sha256"]:
        return err("Integritas file gagal diverifikasi", 500)
    return send_file(io.BytesIO(data), mimetype=row["mime"],
                     as_attachment=True, download_name=row["original_name"])


@app.get("/api/me/keys")
@require_auth
@require_role("customer")
def my_signing_key():
    row = active_user_signing_key(db.get_db(), g.user_id)
    if not row:
        return jsonify({"has_key": False})
    return jsonify(public_signing_key_info(row))


@app.post("/api/me/keys/generate")
@require_auth
@require_role("customer")
def generate_my_signing_key():
    conn = db.get_db()
    existing = active_user_signing_key(conn, g.user_id)
    if existing:
        return jsonify(public_signing_key_info(existing))

    user = conn.execute(
        "SELECT profile FROM users WHERE id=?", (g.user_id,)
    ).fetchone()
    profile = json.loads(
        hooks.unprotect(user["profile"], user_id=g.user_id, purpose="profile")
    )
    try:
        key_id, public_pem, certificate_pem, encrypted_private_key = (
            pdf_signing.generate_user_keypair(
                g.user_id, profile["full_name"], profile["email"]
            )
        )
    except pdf_signing.PDFSigningError as exc:
        return err(str(exc), 503)

    stamp = iso(now())
    try:
        cursor = conn.execute(
            "INSERT INTO user_keys "
            "(user_id,key_id,public_key_pem,certificate_pem,encrypted_private_key,"
            "algorithm,created_at) VALUES (?,?,?,?,?,?,?)",
            (g.user_id, key_id, public_pem, certificate_pem, encrypted_private_key,
             pdf_signing.ALGORITHM, stamp),
        )
        audit_customer_security(
            conn, g.user_id, "signing_key_generated", "success"
        )
        conn.commit()
    except sqlite3.IntegrityError:
        conn.rollback()
        existing = active_user_signing_key(conn, g.user_id)
        if existing:
            return jsonify(public_signing_key_info(existing))
        raise
    row = conn.execute(
        "SELECT * FROM user_keys WHERE id=?", (cursor.lastrowid,)
    ).fetchone()
    return jsonify(public_signing_key_info(row)), 201


@app.post("/api/me/documents/<kind>/sign")
@require_auth
@require_role("customer")
def sign_my_document(kind):
    if kind not in ("ktp", "supporting_doc"):
        return err("Hanya KTP atau dokumen pendukung PDF yang dapat ditandatangani", 400)
    conn = db.get_db()
    row = conn.execute(
        "SELECT * FROM documents WHERE user_id=? AND kind=?",
        (g.user_id, kind),
    ).fetchone()
    if not row:
        return err("Dokumen tidak ditemukan", 404)
    if Path(row["original_name"]).suffix.lower() != ".pdf":
        return err("Dokumen yang dipilih bukan PDF", 415)
    application = conn.execute(
        "SELECT wrapped_dek FROM account_applications WHERE user_id=?",
        (g.user_id,),
    ).fetchone()
    if application and application["wrapped_dek"]:
        return err("Dokumen review sudah dibagikan; tanda tangan baru tidak dapat diterapkan", 409)
    signing_key = active_user_signing_key(conn, g.user_id)
    if not signing_key:
        return err("Buat key pair tanda tangan sebelum menandatangani PDF", 409)

    try:
        original = hooks.unprotect(
            _stored_file(row["path"]).read_bytes(), user_id=g.user_id, purpose=kind
        )
        private_key = pdf_signing.load_user_private_key(
            signing_key["encrypted_private_key"], g.user_id, signing_key["key_id"]
        )
        signed = pdf_signing.sign_pdf(
            original, private_key, signing_key["certificate_pem"]
        )
    except (OSError, ValueError, ciphers.IntegrityError) as exc:
        if isinstance(exc, pdf_signing.SigningConfigurationError):
            return err(str(exc), 503)
        return err(str(exc), 422)

    new_path = STORAGE_DIR / str(g.user_id) / f"{secrets.token_hex(16)}.bin"
    old_path = row["path"]
    try:
        new_path.write_bytes(
            hooks.protect(signed, user_id=g.user_id, purpose=kind)
        )
        conn.execute(
            "UPDATE documents SET path=?,size=?,sha256=?,mime='application/pdf',"
            "signature_status='signed' "
            "WHERE user_id=? AND kind=?",
            (str(new_path), len(signed), hashlib.sha256(signed).hexdigest(),
             g.user_id, kind),
        )
        audit_customer_security(
            conn, g.user_id, "document_signed", "success", kind
        )
        conn.commit()
    except Exception:
        conn.rollback()
        new_path.unlink(missing_ok=True)
        raise
    try:
        _stored_file(old_path).unlink(missing_ok=True)
    except (OSError, ValueError):
        app.logger.exception("Could not remove previous encrypted customer document")
    return jsonify({
        "status": "SIGNED",
        "message": "PDF berhasil ditandatangani dan disimpan terenkripsi",
        "key_id": signing_key["key_id"],
        "size": len(signed),
    })


@app.get("/api/me/documents/<kind>/verify")
@require_auth
@require_role("customer")
def verify_my_document(kind):
    if kind not in ("ktp", "supporting_doc"):
        return err("Hanya KTP atau dokumen pendukung PDF yang dapat diverifikasi", 400)
    conn = db.get_db()
    row = conn.execute(
        "SELECT * FROM documents WHERE user_id=? AND kind=?",
        (g.user_id, kind),
    ).fetchone()
    if not row:
        return err("Dokumen tidak ditemukan", 404)
    if Path(row["original_name"]).suffix.lower() != ".pdf":
        return err("Dokumen yang dipilih bukan PDF", 415)
    try:
        data = hooks.unprotect(
            _stored_file(row["path"]).read_bytes(), user_id=g.user_id, purpose=kind
        )
    except (OSError, ValueError, ciphers.IntegrityError) as exc:
        audit_customer_security(
            conn, g.user_id, "document_signature_verified", "failed", kind,
            "Stored document integrity check failed",
        )
        conn.commit()
        return err(str(exc), 500)
    if not hmac.compare_digest(hashlib.sha256(data).hexdigest(), row["sha256"]):
        result = {"status": "INVALID", "reason": "Stored document integrity check failed"}
    else:
        signing_key = active_user_signing_key(conn, g.user_id)
        result = pdf_signing.verify_pdf(
            data, signing_key["public_key_pem"] if signing_key else None
        )
    audit_customer_security(
        conn, g.user_id, "document_signature_verified",
        "success" if result["status"] == "VALID" else "failed",
        kind, result.get("reason"),
    )
    conn.commit()
    return jsonify(result)


@app.get("/api/admin/applications/<int:application_id>/documents/<kind>/verify")
@require_auth
@require_role("admin")
def verify_admin_review_document(application_id, kind):
    if kind not in ("ktp", "supporting_doc"):
        return err("Hanya KTP atau dokumen pendukung PDF yang dapat diverifikasi", 400)
    conn = db.get_db()
    row = conn.execute(
        "SELECT a.status,a.user_id,a.wrapped_dek,a.package_imported_at,"
        "k.admin_id,k.key_id,k.encrypted_private_key,k.active,"
        "d.original_name,d.path,d.sha256 "
        "FROM account_applications a "
        "JOIN admin_keys k ON k.id=a.admin_key_id "
        "JOIN application_review_documents d ON d.application_id=a.id "
        "WHERE a.id=? AND d.kind=?",
        (application_id, kind),
    ).fetchone()
    if not row:
        return err("Dokumen aplikasi tidak ditemukan", 404)
    if row["admin_id"] != g.user_id or not row["active"]:
        return err("Akses tidak diizinkan", 403)
    if row["status"] != "pending_review" or not row["package_imported_at"]:
        return err("Dokumen belum dapat ditinjau", 403)
    if Path(row["original_name"]).suffix.lower() != ".pdf":
        return err("Dokumen yang dipilih bukan PDF", 415)

    try:
        private_key = key_management.load_admin_private_key(
            row["encrypted_private_key"], g.user_id, row["key_id"]
        )
        dek = key_management.unwrap_dek(private_key, row["wrapped_dek"])
        encrypted = _stored_file(row["path"]).read_bytes()
        data = key_management.decrypt_review_document(
            dek, encrypted, application_id=application_id,
            user_id=row["user_id"], kind=kind,
        )
    except (OSError, ValueError, key_management.KeyManagementError) as exc:
        audit_application(
            conn, application_id, g.user_id, "document_signature_verified",
            "failed", kind, "Review document integrity check failed",
        )
        conn.commit()
        return err(str(exc), 500)

    if not hmac.compare_digest(hashlib.sha256(data).hexdigest(), row["sha256"]):
        result = {"status": "INVALID", "reason": "Review document integrity check failed"}
    else:
        owner_key = active_user_signing_key(conn, row["user_id"])
        result = pdf_signing.verify_pdf(
            data, owner_key["public_key_pem"] if owner_key else None
        )
    audit_application(
        conn, application_id, g.user_id, "document_signature_verified",
        "success" if result["status"] == "VALID" else "failed",
        kind, result.get("reason"),
    )
    conn.commit()
    return jsonify(result)


if __name__ == "__main__":
    app.run(debug=True, port=5000)
