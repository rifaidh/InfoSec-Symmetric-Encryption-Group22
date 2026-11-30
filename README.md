# Ruang Digital Banking — Key Management Assignment

Ruang is a Flask + SQLite prototype for online account registration. Applicants enter personal details and upload a KTP, supporting document, and selfie video. New applications now wait for a bank admin to review and approve or reject them. Existing accounts remain active.

The backend already encrypts customer profile and document data through BE/Hooks.py and BE/ciphers.py. The admin first requests access to a pending application. The applicant accepts the request: their browser creates a random per-application AES-256-GCM key, encrypts temporary review copies, and wraps the key with the provisioned bank reviewer RSA public key. The applicant opens a prefilled WhatsApp message containing the JSON key package, checks the admin recipient, and presses Send. The admin pastes the JSON into the import form before reviewing documents.

## Run the app

Install dependencies:

    pip install -r requirements.txt

Set required environment variables in the shell. Use different random secrets for MASTER_KEY, LOOKUP_KEY, and BANK_REVIEW_KEY_ENCRYPTION_KEY. The last variable must be 64 hexadecimal characters. Set ADMIN_EMAIL, ADMIN_PASSWORD, and ADMIN_NAME as well.

Provision the reviewer account and RSA key, then start Flask:

    python BE/provision_admin.py
    python BE/App.py

Open http://127.0.0.1:5000. Applicants use the regular login page. After admin login, the app redirects to /admin.

The WhatsApp recipient defaults to `6285718899160`. To change it, set `BANK_REVIEW_WHATSAPP` to an international number without `+` before starting Flask. The `.env.example` file is only an example and is not loaded automatically. Once the applicant grants access, they press **Kirim ke WhatsApp admin**, verify the recipient and JSON text, then press Send in WhatsApp. The admin copies only the JSON and pastes it into `/admin`. Setting ADMIN_EMAIL in `.env.example` does not change the login email of an admin already provisioned in the SQLite database.

## Account application workflow

1. Applicant submits the existing registration form and required files.
2. The app stores customer-encrypted files; the application waits for an admin request. No account number is shown.
3. Admin requests access. Applicant accepts in their own session; their browser generates a DEK, encrypts review copies, and wraps the DEK for the admin.
4. Applicant sends the RSA-wrapped-key JSON as text through WhatsApp after granting access.
5. Admin pastes the JSON into the import form, reviews documents, then approves or rejects with a reason.
6. Approval activates the account and exposes the account number. Rejection keeps the account inactive.
7. Temporary review copies and the wrapped DEK are removed after the decision. Existing customer file encryption remains unchanged.

For this class prototype, the account number is reserved internally at registration to preserve the existing SQLite schema, but it is not returned to the applicant before approval.

## API overview

| Method | Path | Purpose |
|---|---|---|
| POST | /api/register | Submit account application; returns application ID/status only. |
| POST | /api/login | Create bearer session and return role/application status. |
| GET | /api/session | Return current session role and status. |
| GET | /api/me/application | Applicant checks status and rejection reason. |
| POST | /api/admin/applications/{id}/request-access | Admin requests document access from applicant. |
| GET | /api/me/application/review-material | Applicant retrieves public key and document list. |
| GET | /api/me/application/review-material/{kind} | Applicant retrieves one original for browser encryption. |
| POST | /api/me/application/grant-access | Applicant uploads encrypted review copies and wrapped DEK. |
| GET | /api/me/application/key-package | Download wrapped-key package. |
| GET | /api/admin/applications | Admin queue. |
| GET | /api/admin/applications/{id} | Admin application details. |
| POST | /api/admin/applications/{id}/key-package/import | Validate pasted JSON key package from WhatsApp. |
| GET | /api/admin/applications/{id}/documents/{kind} | Admin opens one review copy after import. |
| POST | /api/admin/applications/{id}/decision | Approve or reject. |
| GET | /api/me | Active customer's profile, account, and own documents. |
| GET | /api/me/documents/{kind} | Download own document only. |
| POST | /api/logout | Revoke current session. |

## Cryptography and storage

- Existing customer records/files: BE/Hooks.py and BE/ciphers.py, current configurable AES-GCM, DES-CTR+HMAC, or RC4+HMAC policy. These are not replaced by the review flow.
- Temporary admin review copies: AES-256-GCM with a random DEK per application and a unique nonce per file.
- DEK delivery: RSA-OAEP-SHA256 using the provisioned reviewer public key. Only wrapped DEK is stored or placed in the package.
- Reviewer private key: encrypted at rest under BANK_REVIEW_KEY_ENCRYPTION_KEY, separate from MASTER_KEY.
- Audit records cover package import/export, document access, and decisions. Do not log key material or plaintext.
- The prototype backend can unlock the reviewer private key. This demonstrates key management but is not end-to-end encryption.

The account number is reserved internally before approval because the existing users table requires it. The API and UI withhold it until the account is approved.

## Local documentation

- docs/PRD_Assignment_2_Admin_Key_Sharing.md: product requirements and acceptance criteria.
- docs/Assignment_2_Repo_Modification_Plan.md: repo-specific implementation map and four-person split.
- docs/CRYPTO_DESIGN.md: existing cipher design and measurements.
- docs/DATA_CLASSIFICATION.md: data types and privacy notes.

Use synthetic identities and files only. Decide the retention period for rejected applicants' original KYC data before using real personal data.
