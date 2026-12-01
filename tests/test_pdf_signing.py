import io
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "BE"))
os.environ["RUANG_SIGNING_KEY_ENCRYPTION_KEY"] = "12" * 32

from pypdf import PdfReader, PdfWriter  # noqa: E402

import pdf_signing  # noqa: E402


def create_pdf():
    output = io.BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.write(output)
    return output.getvalue()


class PDFSigning(unittest.TestCase):
    def setUp(self):
        self.key_id, self.public_key, self.certificate, encrypted = (
            pdf_signing.generate_user_keypair(7, "Test Applicant", "test@example.com")
        )
        self.private_key = pdf_signing.load_user_private_key(
            encrypted, 7, self.key_id
        )
        self.pdf = create_pdf()
        self.signed_pdf = pdf_signing.sign_pdf(
            self.pdf, self.private_key, self.certificate
        )

    def test_signature_is_embedded_and_valid(self):
        result = pdf_signing.verify_pdf(self.signed_pdf, self.public_key)
        self.assertEqual(result["status"], "VALID")
        self.assertTrue(result["owner_match"])
        self.assertEqual(result["signer"], "2.5.4.5=7,CN=Test Applicant")
        fields = PdfReader(io.BytesIO(self.signed_pdf)).get_fields()
        self.assertEqual(fields["RuangDigitalSignature"]["/FT"], "/Sig")
        self.assertIn(b"/adbe.pkcs7.detached", self.signed_pdf)

    def test_modified_pdf_is_rejected(self):
        changed = bytearray(self.signed_pdf)
        changed[20] ^= 1
        result = pdf_signing.verify_pdf(bytes(changed), self.public_key)
        self.assertEqual(result["status"], "INVALID")
        self.assertIn("modified", result["reason"])

    def test_byte_range_manipulation_is_rejected(self):
        changed = bytearray(self.signed_pdf)
        match = pdf_signing._SIGNATURE_PATTERN.search(changed)
        changed[match.start(1)] = ord("1")
        result = pdf_signing.verify_pdf(bytes(changed), self.public_key)
        self.assertEqual(result["status"], "INVALID")
        self.assertIn("ByteRange", result["reason"])

    def test_signature_from_another_owner_is_rejected(self):
        _, other_public_key, _, _ = pdf_signing.generate_user_keypair(
            8, "Other Applicant", "other@example.com"
        )
        result = pdf_signing.verify_pdf(self.signed_pdf, other_public_key)
        self.assertEqual(result["status"], "INVALID")
        self.assertIn("not the document owner", result["reason"])

    def test_key_ciphertext_is_bound_to_user_and_key_id(self):
        key_id, _, _, encrypted = pdf_signing.generate_user_keypair(
            9, "Bound Applicant", "bound@example.com"
        )
        with self.assertRaises(pdf_signing.PDFSigningError):
            pdf_signing.load_user_private_key(encrypted, 10, key_id)

    def test_unsigned_and_already_signed_inputs_are_rejected(self):
        with self.assertRaises(pdf_signing.PDFSigningError):
            pdf_signing.sign_pdf(b"not a PDF", self.private_key, self.certificate)
        with self.assertRaises(pdf_signing.PDFSigningError):
            pdf_signing.sign_pdf(
                self.signed_pdf, self.private_key, self.certificate
            )


if __name__ == "__main__":
    unittest.main()
