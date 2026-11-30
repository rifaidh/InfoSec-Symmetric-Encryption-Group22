"""RSA-backed detached CMS signatures embedded in PDF signature fields."""
import hmac
import io
import os
import re
import secrets
from datetime import datetime, timedelta, timezone

from Crypto.Cipher import AES
from Crypto.Hash import SHA256
from Crypto.PublicKey import RSA
from Crypto.Signature import pkcs1_15
from asn1crypto import cms, core, x509 as asn1_x509
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.x509.oid import NameOID
from pypdf import PdfReader, PdfWriter
from pypdf.errors import PdfReadError
from pypdf.generic import (
    ArrayObject,
    ByteStringObject,
    DictionaryObject,
    NameObject,
    NumberObject,
    TextStringObject,
)


PRIVATE_MAGIC = b"RSG1"
PRIVATE_NONCE_BYTES = 12
PRIVATE_TAG_BYTES = 16
SIGNATURE_PLACEHOLDER_BYTES = 16 * 1024
ALGORITHM = "RSA-PKCS1v15-SHA256"

_SIGNATURE_PATTERN = re.compile(
    rb"/ByteRange\s*\[\s*(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s*\]"
    rb"\s*/Contents\s*<([0-9A-Fa-f\s]+)>"
)


class PDFSigningError(ValueError):
    """Invalid signing key, PDF, or embedded signature."""


class SigningConfigurationError(PDFSigningError):
    """Missing or unsafe server-side signing-key encryption configuration."""


def _encryption_key() -> bytes:
    value = os.environ.get("RUANG_SIGNING_KEY_ENCRYPTION_KEY", "").strip()
    if not re.fullmatch(r"[0-9a-fA-F]{64}", value):
        raise SigningConfigurationError(
            "RUANG_SIGNING_KEY_ENCRYPTION_KEY must be 64 hexadecimal characters"
        )
    for other_name in ("MASTER_KEY", "LOOKUP_KEY", "BANK_REVIEW_KEY_ENCRYPTION_KEY"):
        other_value = os.environ.get(other_name, "").strip()
        if other_value and hmac.compare_digest(value.lower(), other_value.lower()):
            raise SigningConfigurationError(
                "Signing key-encryption secret must differ from " + other_name
            )
    return bytes.fromhex(value)


def _private_aad(user_id: int, key_id: str) -> bytes:
    return f"ruang-user-private-v1|{user_id}|{key_id}".encode("utf-8")


def generate_user_keypair(user_id: int, full_name: str, email: str):
    """Create an RSA key pair, self-signed certificate, and encrypted private key."""
    secret = _encryption_key()
    key_id = secrets.token_urlsafe(18)
    private_key = RSA.generate(2048)
    private_pem = private_key.export_key(format="PEM")
    public_pem = private_key.public_key().export_key(format="PEM")

    subject_attributes = [
        x509.NameAttribute(NameOID.COMMON_NAME, full_name[:64]),
        x509.NameAttribute(NameOID.SERIAL_NUMBER, str(user_id)),
    ]
    subject = x509.Name(subject_attributes)
    certificate_builder = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(serialization.load_pem_public_key(public_pem))
        .serial_number(x509.random_serial_number())
        .not_valid_before(datetime.now(timezone.utc).replace(tzinfo=None))
        .not_valid_after(
            (datetime.now(timezone.utc) + timedelta(days=3650)).replace(tzinfo=None)
        )
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
    )
    if email and email.isascii():
        certificate_builder = certificate_builder.add_extension(
            x509.SubjectAlternativeName([x509.RFC822Name(email)]), critical=False
        )
    certificate = certificate_builder.sign(
        serialization.load_pem_private_key(private_pem, password=None),
        hashes.SHA256(),
    )
    certificate_pem = certificate.public_bytes(serialization.Encoding.PEM)

    nonce = secrets.token_bytes(PRIVATE_NONCE_BYTES)
    cipher = AES.new(secret, AES.MODE_GCM, nonce=nonce)
    cipher.update(_private_aad(user_id, key_id))
    ciphertext, tag = cipher.encrypt_and_digest(private_pem)
    encrypted_private_key = PRIVATE_MAGIC + nonce + tag + ciphertext
    return key_id, public_pem, certificate_pem, encrypted_private_key


def load_user_private_key(encrypted_blob: bytes, user_id: int, key_id: str):
    if not encrypted_blob.startswith(PRIVATE_MAGIC):
        raise PDFSigningError("Encrypted signing private key has invalid format")
    minimum_size = len(PRIVATE_MAGIC) + PRIVATE_NONCE_BYTES + PRIVATE_TAG_BYTES
    if len(encrypted_blob) <= minimum_size:
        raise PDFSigningError("Encrypted signing private key is incomplete")
    offset = len(PRIVATE_MAGIC)
    nonce = encrypted_blob[offset:offset + PRIVATE_NONCE_BYTES]
    tag = encrypted_blob[offset + PRIVATE_NONCE_BYTES:offset + PRIVATE_NONCE_BYTES + PRIVATE_TAG_BYTES]
    ciphertext = encrypted_blob[offset + PRIVATE_NONCE_BYTES + PRIVATE_TAG_BYTES:]
    cipher = AES.new(_encryption_key(), AES.MODE_GCM, nonce=nonce)
    cipher.update(_private_aad(user_id, key_id))
    try:
        private_pem = cipher.decrypt_and_verify(ciphertext, tag)
        return RSA.import_key(private_pem)
    except (ValueError, IndexError) as exc:
        raise PDFSigningError("Could not unlock signing private key") from exc


def certificate_metadata(certificate_pem: bytes) -> dict:
    try:
        certificate = x509.load_pem_x509_certificate(certificate_pem)
    except ValueError as exc:
        raise PDFSigningError("Stored signing certificate is invalid") from exc
    common_name = certificate.subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value
    return {
        "subject": common_name,
        "expires_at": certificate.not_valid_after_utc.isoformat(),
        "fingerprint_sha256": certificate.fingerprint(hashes.SHA256()).hex(),
    }


def _signature_cms(content_digest: bytes, private_key, certificate_pem: bytes) -> bytes:
    try:
        certificate = x509.load_pem_x509_certificate(certificate_pem)
        certificate_der = asn1_x509.Certificate.load(
            certificate.public_bytes(serialization.Encoding.DER)
        )
        signed_attrs = cms.CMSAttributes([
            cms.CMSAttribute({"type": "content_type", "values": ["data"]}),
            cms.CMSAttribute({
                "type": "signing_time",
                "values": [core.UTCTime(datetime.now(timezone.utc))],
            }),
            cms.CMSAttribute({"type": "message_digest", "values": [content_digest]}),
        ])
        signature = pkcs1_15.new(private_key).sign(SHA256.new(signed_attrs.dump()))
        signer_info = cms.SignerInfo({
            "version": "v1",
            "sid": {
                "issuer_and_serial_number": {
                    "issuer": certificate_der.issuer,
                    "serial_number": certificate_der.serial_number,
                }
            },
            "digest_algorithm": {"algorithm": "sha256"},
            "signed_attrs": signed_attrs,
            "signature_algorithm": {"algorithm": "rsassa_pkcs1v15"},
            "signature": signature,
        })
        signed_data = cms.SignedData({
            "version": "v1",
            "digest_algorithms": [{"algorithm": "sha256"}],
            "encap_content_info": {"content_type": "data"},
            "certificates": [certificate_der],
            "signer_infos": [signer_info],
        })
        return cms.ContentInfo({
            "content_type": "signed_data",
            "content": signed_data,
        }).dump()
    except (KeyError, TypeError, ValueError) as exc:
        raise PDFSigningError("Could not create detached CMS signature") from exc


def _set_signature_widget(writer: PdfWriter):
    root = writer._root_object
    acroform_ref = root.get("/AcroForm")
    if acroform_ref is None:
        acroform = DictionaryObject()
        root[NameObject("/AcroForm")] = writer._add_object(acroform)
    else:
        acroform = acroform_ref.get_object()
    fields = acroform.get("/Fields")
    if fields is None:
        fields = ArrayObject()
        acroform[NameObject("/Fields")] = fields
    else:
        fields = fields.get_object()
    acroform[NameObject("/SigFlags")] = NumberObject(3)

    signature = DictionaryObject()
    signature[NameObject("/Type")] = NameObject("/Sig")
    signature[NameObject("/Filter")] = NameObject("/Adobe.PPKLite")
    signature[NameObject("/SubFilter")] = NameObject("/adbe.pkcs7.detached")
    signature[NameObject("/ByteRange")] = ArrayObject(
        [NumberObject(9999999999) for _ in range(4)]
    )
    signature[NameObject("/Contents")] = ByteStringObject(
        b"\x00" * SIGNATURE_PLACEHOLDER_BYTES
    )
    signature[NameObject("/M")] = TextStringObject(
        datetime.now(timezone.utc).strftime("D:%Y%m%d%H%M%SZ")
    )
    signature_ref = writer._add_object(signature)

    page = writer.pages[0]
    widget = DictionaryObject()
    widget[NameObject("/Type")] = NameObject("/Annot")
    widget[NameObject("/Subtype")] = NameObject("/Widget")
    widget[NameObject("/FT")] = NameObject("/Sig")
    widget[NameObject("/T")] = TextStringObject("RuangDigitalSignature")
    widget[NameObject("/F")] = NumberObject(132)
    widget[NameObject("/Rect")] = ArrayObject([NumberObject(0) for _ in range(4)])
    widget[NameObject("/V")] = signature_ref
    widget[NameObject("/P")] = page.indirect_reference
    widget_ref = writer._add_object(widget)
    fields.append(widget_ref)
    annotations = page.get("/Annots")
    if annotations is None:
        annotations = ArrayObject()
        page[NameObject("/Annots")] = annotations
    else:
        annotations = annotations.get_object()
    annotations.append(widget_ref)


def sign_pdf(pdf_bytes: bytes, private_key, certificate_pem: bytes) -> bytes:
    if not pdf_bytes.startswith(b"%PDF-"):
        raise PDFSigningError("Uploaded document is not a valid PDF")
    if re.search(rb"/ByteRange\s*\[", pdf_bytes):
        raise PDFSigningError("PDF already contains a digital signature")
    try:
        reader = PdfReader(io.BytesIO(pdf_bytes), strict=True)
        if reader.is_encrypted:
            raise PDFSigningError("Encrypted PDFs cannot be signed")
        if not reader.pages:
            raise PDFSigningError("PDF has no pages")
        writer = PdfWriter()
        writer.clone_document_from_reader(reader)
        _set_signature_widget(writer)
        output = io.BytesIO()
        writer.write(output)
        prepared = bytearray(output.getvalue())
    except PDFSigningError:
        raise
    except (OSError, ValueError, TypeError, PdfReadError) as exc:
        raise PDFSigningError("PDF structure is invalid or unsupported") from exc

    range_match = re.search(
        rb"/ByteRange\s*\[\s*(\d{10})\s+(\d{10})\s+(\d{10})\s+(\d{10})\s*\]"
        rb"\s*/Contents\s*<([0-9A-Fa-f\s]+)>",
        prepared,
    )
    if not range_match:
        raise PDFSigningError("Could not prepare PDF signature placeholders")
    number_spans = list(re.finditer(rb"\d{10}", range_match.group(0)))
    contents_start = range_match.start(5) - 1
    contents_end = range_match.end(5) + 1
    byte_range = (0, contents_start, contents_end, len(prepared) - contents_end)
    for span, value in zip(number_spans, byte_range):
        start = range_match.start() + span.start()
        prepared[start:start + 10] = f"{value:010d}".encode("ascii")

    signed_bytes = bytes(prepared[:contents_start] + prepared[contents_end:])
    content_digest = SHA256.new(signed_bytes).digest()
    cms_der = _signature_cms(content_digest, private_key, certificate_pem)
    contents_size = range_match.end(5) - range_match.start(5)
    cms_hex = cms_der.hex().upper()
    if len(cms_hex) > contents_size:
        raise PDFSigningError("CMS signature exceeds the PDF placeholder size")
    contents_offset = range_match.start(5)
    prepared[contents_offset:range_match.end(5)] = cms_hex.ljust(contents_size, "0").encode("ascii")
    return bytes(prepared)


def _der_encoded_length(data: bytes) -> int:
    if len(data) < 2 or data[0] != 0x30:
        raise PDFSigningError("Embedded CMS data is not a DER SignedData object")
    first_length = data[1]
    if first_length < 0x80:
        header_length = 2
        content_length = first_length
    else:
        length_bytes = first_length & 0x7F
        if length_bytes == 0 or length_bytes > 4 or len(data) < 2 + length_bytes:
            raise PDFSigningError("Embedded CMS length encoding is invalid")
        header_length = 2 + length_bytes
        content_length = int.from_bytes(data[2:header_length], "big")
    total_length = header_length + content_length
    if total_length > len(data):
        raise PDFSigningError("Embedded CMS signature is truncated")
    return total_length


def verify_pdf(pdf_bytes: bytes, owner_public_key_pem: bytes | None) -> dict:
    def invalid(reason: str) -> dict:
        return {"status": "INVALID", "reason": reason}

    match = _SIGNATURE_PATTERN.search(pdf_bytes)
    if not match:
        return invalid("PDF signature field or ByteRange is missing")

    try:
        byte_range = tuple(int(match.group(index)) for index in range(1, 5))
        contents_start = match.start(5) - 1
        contents_end = match.end(5) + 1
        expected_range = (
            0,
            contents_start,
            contents_end,
            len(pdf_bytes) - contents_end,
        )
        if byte_range != expected_range or contents_end > len(pdf_bytes):
            return invalid("ByteRange is invalid or does not cover the complete PDF")

        cms_padded = bytes.fromhex(match.group(5).decode("ascii"))
        cms_length = _der_encoded_length(cms_padded)
        if any(cms_padded[cms_length:]):
            return invalid("CMS signature placeholder contains unexpected data")
        content_info = cms.ContentInfo.load(cms_padded[:cms_length], strict=True)
        if content_info["content_type"].native != "signed_data":
            return invalid("Embedded CMS object is not SignedData")
        signed_data = content_info["content"]
        if signed_data["encap_content_info"]["content"].native is not None:
            return invalid("CMS signature is not detached")
        signer_infos = signed_data["signer_infos"]
        if len(signer_infos) != 1:
            return invalid("CMS signature must contain exactly one signer")
        signer_info = signer_infos[0]
        if signer_info["digest_algorithm"]["algorithm"].native != "sha256":
            return invalid("Unsupported CMS digest algorithm")

        certificates = signed_data["certificates"]
        signer_id = signer_info["sid"]
        if signer_id.name != "issuer_and_serial_number":
            return invalid("Unsupported CMS signer identifier")
        issuer_and_serial = signer_id.chosen
        matching_certificates = [
            item.chosen for item in certificates
            if item.name == "certificate"
            and item.chosen.serial_number == issuer_and_serial["serial_number"].native
            and item.chosen.issuer.dump() == issuer_and_serial["issuer"].dump()
        ]
        if len(matching_certificates) != 1:
            return invalid("Signer certificate is missing or ambiguous")
        certificate_der = matching_certificates[0].dump()
        certificate = x509.load_der_x509_certificate(certificate_der)

        signed_attrs = signer_info["signed_attrs"]
        attributes = {}
        for attribute in signed_attrs:
            attribute_type = attribute["type"].native
            if attribute_type in attributes:
                return invalid("CMS signed attributes contain duplicates")
            attributes[attribute_type] = attribute["values"][0].native
        if attributes.get("content_type") != "data":
            return invalid("CMS signed content type is invalid")

        signed_bytes = pdf_bytes[:byte_range[1]] + pdf_bytes[byte_range[2]:]
        content_digest = SHA256.new(signed_bytes).digest()
        message_digest = attributes.get("message_digest")
        if not isinstance(message_digest, bytes) or not hmac.compare_digest(
            message_digest, content_digest
        ):
            return invalid("Document was modified after it was signed")

        signature_algorithm = signer_info["signature_algorithm"]["algorithm"].native
        if signature_algorithm not in ("rsassa_pkcs1v15", "rsa"):
            return invalid("Unsupported CMS signature algorithm")
        signer_public_key = RSA.import_key(
            certificate.public_key().public_bytes(
                serialization.Encoding.PEM,
                serialization.PublicFormat.SubjectPublicKeyInfo,
            )
        )
        try:
            signed_attrs_der = signed_attrs.dump()
            signed_attrs_der = b"\x31" + signed_attrs_der[1:]
            pkcs1_15.new(signer_public_key).verify(
                SHA256.new(signed_attrs_der),
                signer_info["signature"].native,
            )
        except (ValueError, TypeError):
            return invalid("Digital signature verification failed")

        if owner_public_key_pem is None:
            return invalid("Owner signing key is not registered")
        owner_public_key = RSA.import_key(owner_public_key_pem)
        if not hmac.compare_digest(
            signer_public_key.export_key(format="DER"),
            owner_public_key.export_key(format="DER"),
        ):
            return invalid("Signer is not the document owner")

        signing_time = attributes.get("signing_time")
        return {
            "status": "VALID",
            "reason": "Signature and document integrity verified",
            "signer": certificate.subject.rfc4514_string(),
            "signing_time": signing_time.isoformat() if signing_time else None,
            "owner_match": True,
            "certificate_fingerprint_sha256": certificate.fingerprint(hashes.SHA256()).hex(),
        }
    except PDFSigningError as exc:
        return invalid(str(exc))
    except (ValueError, TypeError, KeyError, IndexError, AttributeError):
        return invalid("Invalid PDF signature structure")
