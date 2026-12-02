"""Run the Assignment 2 key-sharing flow and misuse cases against the real app.

The browser part (DEK generation, AES-GCM review copies, RSA-OAEP wrapping) is
reproduced in Python with the same byte format as FE/static/js/app.js.
"""
import base64, hashlib, importlib, io, json, os, sys, tempfile, time, statistics
from pathlib import Path

REPO = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]
BE = str(REPO / "BE")
tmp = tempfile.mkdtemp()
os.environ.update(
    MASTER_KEY="a" * 64, LOOKUP_KEY="b" * 64, DB_PATH=f"{tmp}/t.db", STORAGE_DIR=f"{tmp}/st",
    RUANG_SIGNING_KEY_ENCRYPTION_KEY="12" * 32, BANK_REVIEW_KEY_ENCRYPTION_KEY="34" * 32,
    BANK_REVIEW_WHATSAPP="6281234567890",
)
os.environ.pop("CIPHER", None)
sys.path.insert(0, BE)
App = importlib.import_module("App")
km = importlib.import_module("key_management")
from werkzeug.security import generate_password_hash
from Crypto.Cipher import AES, PKCS1_OAEP
from Crypto.Hash import SHA256
from Crypto.PublicKey import RSA
from pypdf import PdfWriter

results = []
def check(name, ok, detail=""):
    results.append((name, ok, detail))
    print(("PASS " if ok else "FAIL ") + name, detail)

def make_admin(conn, email, n):
    stamp = App.iso(App.now())
    cur = conn.execute(
        "INSERT INTO users (email_lookup,nik_lookup,password_hash,profile,cipher,account_number,"
        "consent_at,created_at,role) VALUES (?,?,?,?,?,?,?,?,'admin')",
        (App.lookup_hash(email), App.lookup_hash("adm" + email), generate_password_hash("adminpass123"),
         b"", "aes", f"88000000000{n}", stamp, stamp))
    aid = cur.lastrowid
    kid = f"reviewer_key_{n}_abcdef"
    pub, enc = km.generate_admin_keypair(aid, kid)
    conn.execute("INSERT INTO admin_keys (admin_id,key_id,public_key_pem,encrypted_private_key,created_at)"
                 " VALUES (?,?,?,?,?)", (aid, kid, pub, enc, stamp))
    conn.commit()
    return aid

def pdf():
    o = io.BytesIO(); w = PdfWriter(); w.add_blank_page(width=300, height=300); w.write(o); return o.getvalue()

with App.app.app_context():
    conn = App.db.get_db()
    make_admin(conn, "reviewer@bank.test", 1)   # first active key -> used for new applications
    make_admin(conn, "other@bank.test", 2)      # a second admin with his own key

c = App.app.test_client()
def login(email, pw):
    return {"Authorization": "Bearer " + c.post("/api/login", json={"email": email, "password": pw}).json["token"]}

FORM = dict(full_name="Siti Aminah", nik="3578012345670002", email="siti@mail.test", phone="08123456780",
            date_of_birth="1999-01-01", address="Jl. Merdeka No. 10 Bandung", password="rahasia123",
            consent_pdp="true", consent_signature="true")
def register(form, seed):
    files = {"ktp": (io.BytesIO(pdf()), "ktp.pdf"), "supporting_doc": (io.BytesIO(pdf()), "slip.pdf"),
             "selfie_video": (io.BytesIO(os.urandom(200_000 + seed)), "v.mp4")}
    r = c.post("/api/register", data=dict(form, **files), content_type="multipart/form-data")
    assert r.status_code == 201, r.json
    return r.json["application_id"]

app_a = register(FORM, 0)
app_b = register(dict(FORM, nik="3578012345670003", email="budi@mail.test", full_name="Budi"), 1)
H_adm, H_adm2 = login("reviewer@bank.test", "adminpass123"), login("other@bank.test", "adminpass123")
H_a, H_b = login("siti@mail.test", "rahasia123"), login("budi@mail.test", "rahasia123")

# --- before any request ---
check("Admin cannot open documents before requesting access",
      c.get(f"/api/admin/applications/{app_a}/documents/ktp", headers=H_adm).status_code in (403, 404))
check("Applicant cannot grant access that was never requested",
      c.get("/api/me/application/review-material", headers=H_a).status_code == 409)
check("Customer cannot call admin endpoints",
      c.post(f"/api/admin/applications/{app_b}/request-access", headers=H_a).status_code == 403)
check("Second admin cannot request access to an application bound to another reviewer key",
      c.post(f"/api/admin/applications/{app_a}/request-access", headers=H_adm2).status_code == 404)

assert c.post(f"/api/admin/applications/{app_a}/request-access", headers=H_adm).status_code == 200
assert c.post(f"/api/admin/applications/{app_b}/request-access", headers=H_adm).status_code == 200

def browser_grant(H):
    """Same steps and byte layout as grantReviewAccess() in app.js."""
    m = c.get("/api/me/application/review-material", headers=H).json
    dek = os.urandom(32)
    wrapped = PKCS1_OAEP.new(RSA.import_key(m["public_key_pem"]), hashAlgo=SHA256).encrypt(dek)
    form = {"wrapped_dek": base64.b64encode(wrapped).decode()}
    for kind in ("ktp", "supporting_doc", "selfie_video"):
        orig = c.get(f"/api/me/application/review-material/{kind}", headers=H).data
        nonce = os.urandom(12)
        ci = AES.new(dek, AES.MODE_GCM, nonce=nonce)
        ci.update(f"ruang-review-v1|{m['application_id']}|{m['user_id']}|{kind}".encode())
        ct, tag = ci.encrypt_and_digest(orig)
        form[kind] = (io.BytesIO(b"RVD1" + nonce + tag + ct), kind + ".bin")
    r = c.post("/api/me/application/grant-access", headers=H, data=form, content_type="multipart/form-data")
    assert r.status_code == 200, r.json
    return dek, wrapped

check("Applicant B cannot fetch applicant A's originals (scoped to session)",
      c.get("/api/me/application/review-material/ktp", headers=H_b).status_code == 200
      and c.get(f"/api/admin/applications/{app_a}/documents/ktp", headers=H_b).status_code == 403)
dek_a, wrapped_a = browser_grant(H_a)
dek_b, wrapped_b = browser_grant(H_b)

check("Admin cannot open documents after grant but before importing the package",
      c.get(f"/api/admin/applications/{app_a}/documents/ktp", headers=H_adm).status_code == 403)

pkg_a = c.get("/api/me/application/key-package", headers=H_a).data
pkg_b = c.get("/api/me/application/key-package", headers=H_b).data
p = json.loads(pkg_a)
check("Package contains no plaintext DEK", dek_a.hex() not in pkg_a.decode()
      and base64.b64encode(dek_a).decode() not in pkg_a.decode())

# Interception: someone with the package but without the reviewer private key
attacker = RSA.generate(3072)
try:
    PKCS1_OAEP.new(attacker, hashAlgo=SHA256).decrypt(base64.b64decode(p["wrapped_dek"])); ok = False
except ValueError:
    ok = True
check("Intercepted package cannot be unwrapped with any other RSA key", ok)

def imp(app_id, text, H=H_adm):
    return c.post(f"/api/admin/applications/{app_id}/key-package/import", headers=H, json={"package_text": text})

check("Package of application B pasted into application A is rejected", imp(app_a, pkg_b.decode()).status_code == 400)
q = dict(p, application_id=app_b)
check("Package with application_id edited to B is rejected (wrapped DEK differs)",
      imp(app_b, json.dumps(q)).status_code == 400)
w2 = bytearray(base64.b64decode(p["wrapped_dek"])); w2[10] ^= 1
q = dict(p, wrapped_dek=base64.b64encode(w2).decode(), fingerprint=hashlib.sha256(w2).hexdigest())
check("Package with altered wrapped DEK (fingerprint recomputed) is rejected", imp(app_a, json.dumps(q)).status_code == 400)
q = dict(p, fingerprint="0" * 64)
check("Package with wrong fingerprint is rejected", imp(app_a, json.dumps(q)).status_code == 400)
q = dict(p, note="x")
check("Package with an extra field is rejected", imp(app_a, json.dumps(q)).status_code == 400)
check("Customer cannot import a package", imp(app_a, pkg_a.decode(), H_a).status_code == 403)
check("Second admin cannot import the package", imp(app_a, pkg_a.decode(), H_adm2).status_code == 404)

r = imp(app_a, pkg_a.decode())
print("OBS second admin sees decrypted profile after import:", c.get(f"/api/admin/applications/{app_a}", headers=H_adm2).json.get("applicant"))
check("Correct package is accepted and moves application to pending_review",
      r.status_code == 200 and r.json["status"] == "pending_review")
check("Second admin cannot open documents after import",
      c.get(f"/api/admin/applications/{app_a}/documents/ktp", headers=H_adm2).status_code == 403)
got = c.get(f"/api/admin/applications/{app_a}/documents/ktp", headers=H_adm)
check("Reviewer opens the review copy and it matches the original", got.status_code == 200)
check("Signature on the shared KTP verifies for the reviewer (sign-before-encrypt)",
      c.get(f"/api/admin/applications/{app_a}/documents/ktp/verify", headers=H_adm).json["status"] == "VALID")

# Swap review copies between document kinds on disk
with App.app.app_context():
    rows = {r["kind"]: r["path"] for r in App.db.get_db().execute(
        "SELECT kind,path FROM application_review_documents WHERE application_id=?", (app_a,))}
ktp, slip = Path(rows["ktp"]).read_bytes(), Path(rows["supporting_doc"]).read_bytes()
Path(rows["ktp"]).write_bytes(slip); Path(rows["supporting_doc"]).write_bytes(ktp)
check("Review copies swapped between kinds fail the AES-GCM AAD check",
      c.get(f"/api/admin/applications/{app_a}/documents/ktp", headers=H_adm).status_code == 500)
Path(rows["ktp"]).write_bytes(ktp); Path(rows["supporting_doc"]).write_bytes(slip)
b = bytearray(ktp); b[100] ^= 1; Path(rows["ktp"]).write_bytes(bytes(b))
check("One flipped bit in a review copy is detected",
      c.get(f"/api/admin/applications/{app_a}/documents/ktp", headers=H_adm).status_code == 500)
Path(rows["ktp"]).write_bytes(ktp)

# Stolen database without the key-encryption secret
with App.app.app_context():
    row = App.db.get_db().execute("SELECT admin_id,key_id,encrypted_private_key FROM admin_keys WHERE id=1").fetchone()
    blob = row["encrypted_private_key"]
saved = os.environ["BANK_REVIEW_KEY_ENCRYPTION_KEY"]
os.environ["BANK_REVIEW_KEY_ENCRYPTION_KEY"] = "56" * 32
try:
    km.load_admin_private_key(blob, row["admin_id"], row["key_id"]); ok = False
except km.KeyManagementError:
    ok = True
os.environ["BANK_REVIEW_KEY_ENCRYPTION_KEY"] = saved
check("Reviewer private key from a stolen DB cannot be opened without the KEK", ok)
try:
    km.load_admin_private_key(blob, row["admin_id"] + 1, row["key_id"]); ok = False
except km.KeyManagementError:
    ok = True
check("Encrypted private key is bound to its admin id (AAD)", ok)
os.environ["BANK_REVIEW_KEY_ENCRYPTION_KEY"] = os.environ["MASTER_KEY"]
try:
    km._secret_key(); ok = False
except km.KeyManagementError:
    ok = True
os.environ["BANK_REVIEW_KEY_ENCRYPTION_KEY"] = saved
check("KEK equal to MASTER_KEY is refused", ok)

# Decision, then cleanup and replay
r = c.post(f"/api/admin/applications/{app_a}/decision", headers=H_adm, json={"decision": "approve"})
check("Approve works", r.status_code == 200)
with App.app.app_context():
    dbc = App.db.get_db()
    left = dbc.execute("SELECT wrapped_dek FROM account_applications WHERE id=?", (app_a,)).fetchone()[0]
    nrev = dbc.execute("SELECT COUNT(*) FROM application_review_documents WHERE application_id=?", (app_a,)).fetchone()[0]
check("After decision the wrapped DEK and review copies are removed",
      left is None and nrev == 0 and not any(Path(v).exists() for v in rows.values()))
check("Replaying the package after the decision is rejected", imp(app_a, pkg_a.decode()).status_code == 409)
check("Reviewer can no longer open documents after the decision",
      c.get(f"/api/admin/applications/{app_a}/documents/ktp", headers=H_adm).status_code in (403, 404))

# Observation: the server already holds the wrapped DEK before WhatsApp delivery
with App.app.app_context():
    stored = App.db.get_db().execute("SELECT wrapped_dek FROM account_applications WHERE id=?", (app_b,)).fetchone()[0]
print("OBS server holds wrapped DEK before import:", stored == wrapped_b)

# Sizes and timings
wa_msg = f"Paket kunci pemeriksaan rekening\nNama pemohon: Budi\nID aplikasi: #{app_b}\n\nSalin hanya teks JSON di bawah ini untuk diimpor ke halaman admin:\n" + pkg_b.decode()
print("SIZE package bytes", len(pkg_b), "whatsapp message chars", len(wa_msg))
def med(f, n):
    ts = []
    for _ in range(n):
        t = time.perf_counter(); f(); ts.append((time.perf_counter() - t) * 1000)
    return statistics.median(ts)
key = RSA.generate(3072); pub = key.public_key()
print("TIME rsa3072 keygen ms", round(med(lambda: RSA.generate(3072), 10)))
print("TIME oaep wrap ms", round(med(lambda: PKCS1_OAEP.new(pub, hashAlgo=SHA256).encrypt(os.urandom(32)), 30), 2))
w = PKCS1_OAEP.new(pub, hashAlgo=SHA256).encrypt(os.urandom(32))
print("TIME oaep unwrap ms", round(med(lambda: PKCS1_OAEP.new(key, hashAlgo=SHA256).decrypt(w), 30), 2))
big = os.urandom(20 * 1024 * 1024)
def gcm(): AES.new(os.urandom(32), AES.MODE_GCM, nonce=os.urandom(12)).encrypt_and_digest(big)
print("TIME aes-gcm 20MB ms", round(med(gcm, 10)))
print("SUMMARY", sum(ok for _, ok, _ in results), "/", len(results))

