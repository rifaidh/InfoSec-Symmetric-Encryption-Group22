"""Attack, interoperability and cost checks for BE/pdf_signing.py."""
import io, os, re, sys, time, statistics, subprocess, tempfile
from pathlib import Path

REPO = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "BE"))
os.environ.update(RUANG_SIGNING_KEY_ENCRYPTION_KEY="12" * 32, MASTER_KEY="a" * 64, LOOKUP_KEY="b" * 64,
                  BANK_REVIEW_KEY_ENCRYPTION_KEY="34" * 32)
import pdf_signing as ps
from pypdf import PdfWriter, PdfReader
from pypdf.generic import NameObject, DecodedStreamObject, DictionaryObject, ArrayObject, NumberObject

def make_pdf(size_bytes=0, pages=1):
    w = PdfWriter()
    for _ in range(pages):
        w.add_blank_page(width=595, height=842)
    if size_bytes:
        s = DecodedStreamObject(); s.set_data(os.urandom(size_bytes))
        w.pages[0][NameObject("/PieceInfo")] = w._add_object(s)
    o = io.BytesIO(); w.write(o); return o.getvalue()

res = []
def check(name, cond, detail=""):
    res.append((name, cond)); print(("PASS " if cond else "FAIL ") + name, detail)

kid, pub, cert, enc = ps.generate_user_keypair(7, "Siti Aminah", "siti@mail.test")
priv = ps.load_user_private_key(enc, 7, kid)
_, pub_m, cert_m, enc_m = ps.generate_user_keypair(8, "Siti Aminah", "mallory@mail.test")  # same name, other person
priv_m = ps.load_user_private_key(enc_m, 8, _)

doc = make_pdf()
signed = ps.sign_pdf(doc, priv, cert)
v = ps.verify_pdf(signed, pub)
check("Untouched signed PDF verifies as VALID with owner match", v["status"] == "VALID", v["reason"])

def inv(data, key=pub):
    r = ps.verify_pdf(data, key); return r["status"] == "INVALID", r["reason"]

# 1 change one byte of content inside signed range (in first segment)
b = bytearray(signed); i = signed.index(b"/MediaBox") + 12; b[i] = (b[i] + 1 - 48) % 10 + 48
check("One byte changed inside the signed range", *inv(bytes(b)))
# 2 append an incremental update after signing
check("Bytes appended after the signature (incremental update)", *inv(signed + b"\n1 0 obj\n<< /Evil true >>\nendobj\n%%EOF\n"))
# 3 shrink ByteRange so part of the file is no longer covered
m = re.search(rb"/ByteRange\s*\[\s*(\d+)\s+(\d+)\s+(\d+)\s+(\d+)", signed)
br = bytearray(signed); old = m.group(4); new = str(int(old) - 10).zfill(len(old)).encode()
br[m.start(4):m.end(4)] = new
check("ByteRange edited to leave the end of the file uncovered", *inv(bytes(br)))
# 4 attacker re-signs the original with his own self-signed cert carrying the victim's name
forged = ps.sign_pdf(doc, priv_m, cert_m)
r_forged_crypto = ps.verify_pdf(forged, pub_m)
check("Re-signed with another self-signed certificate under the same name",
      *inv(forged), )
print("     (same forged file against the attacker's own key ->", r_forged_crypto["status"], ")")
# 5 hide data in the zero padding of /Contents
cm = re.search(rb"/Contents\s*<([0-9A-Fa-f]+)>", signed)
hx = bytearray(signed); pos = cm.end(1) - 40; hx[pos:pos + 8] = b"DEADBEEF"
check("Data hidden in the zero padding of /Contents", *inv(bytes(hx)))
# 6 signature removed
stripped = re.sub(rb"/ByteRange", b"/ByteRangX", signed)
check("Signature dictionary removed or renamed", *inv(stripped))
# 7 owner has no registered key
check("Owner without a registered public key", *inv(signed, None))
# 8 signing an already-signed or non-PDF input
for name, data in (("already signed PDF", signed), ("non-PDF input", b"GIF89a....")):
    try:
        ps.sign_pdf(data, priv, cert); ok = False
    except ps.PDFSigningError:
        ok = True
    check(f"Signing refused for {name}", ok)
# 9 private key blob bound to user id and key id
for uid, k in ((8, kid), (7, "otherkeyid_123")):
    try:
        ps.load_user_private_key(enc, uid, k); ok = False
    except ps.PDFSigningError:
        ok = True
    check(f"Encrypted private key refuses user={uid} key_id={k[:10]}", ok)

# Third-party verification
tmp = Path(tempfile.mkdtemp())
(tmp / "signed.pdf").write_bytes(signed); (tmp / "cert.pem").write_bytes(cert)
cms_hex = cm.group(1).rstrip(b"0"); cms_der = bytes.fromhex(cms_hex.decode() + ("0" if len(cms_hex) % 2 else ""))
ln = ps._der_encoded_length(bytes.fromhex(cm.group(1).decode())); cms_der = bytes.fromhex(cm.group(1).decode())[:ln]
(tmp / "sig.der").write_bytes(cms_der)
s, e = int(m.group(2)), int(m.group(3))
(tmp / "content.bin").write_bytes(signed[:s] + signed[e:])
o = subprocess.run(["openssl", "cms", "-verify", "-inform", "DER", "-in", str(tmp / "sig.der"), "-content",
                    str(tmp / "content.bin"), "-binary", "-CAfile", str(tmp / "cert.pem"), "-purpose", "any",
                    "-out", "/dev/null"], capture_output=True, text=True)
check("OpenSSL verifies the embedded CMS over the ByteRange", o.returncode == 0, o.stderr.strip())

try:
    from pyhanko.pdf_utils.reader import PdfFileReader
    from pyhanko.sign.validation import validate_pdf_signature
    from pyhanko_certvalidator import ValidationContext
    from asn1crypto import pem, x509 as ax
    def phk(trust):
        with open(tmp / "signed.pdf", "rb") as f:
            rd = PdfFileReader(f); sig = rd.embedded_signatures[0]
            vc = ValidationContext(trust_roots=[ax.Certificate.load(pem.unarmor(cert)[2])] if trust else [])
            st = validate_pdf_signature(sig, vc)
            return st.intact, st.valid, st.trusted, st.coverage.name
    print("PYHANKO no trust  (intact, valid, trusted, coverage):", phk(False))
    print("PYHANKO cert trusted (intact, valid, trusted, coverage):", phk(True))
except Exception as exc:
    print("PYHANKO error", repr(exc))

# Cost
def med(f, n):
    ts = []
    for _ in range(n):
        t = time.perf_counter(); f(); ts.append((time.perf_counter() - t) * 1000)
    return statistics.median(ts)
print("TIME keypair+cert+wrap ms", round(med(lambda: ps.generate_user_keypair(9, "X Y", "x@y.z"), 10)))
for label, size in (("500KB", 500_000), ("2MB", 2_000_000)):
    d = make_pdf(size)
    sd = ps.sign_pdf(d, priv, cert)
    print(f"SIZE {label}: unsigned {len(d)} signed {len(sd)} overhead {len(sd) - len(d)}")
    print(f"TIME {label} sign ms", round(med(lambda: ps.sign_pdf(d, priv, cert), 15), 1),
          "verify ms", round(med(lambda: ps.verify_pdf(sd, pub), 15), 1))
print("SUMMARY", sum(c for _, c in res), "/", len(res))
