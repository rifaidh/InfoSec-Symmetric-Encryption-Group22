# Assignment 2 - Repository Modification Plan

**Status:** The approved implementation is present in this repository. This plan records the delivered changes and the workflow used for review.

## Agreed product context

Every **new** account registration waits for a bank admin decision. The applicant submits the existing registration form and required KTP, supporting document, and selfie video. The admin imports the applicant's encrypted key package, reviews the documents in a separate admin page, and approves or rejects the application.

This replaces the earlier idea where an admin asked an already-active customer for access and the customer approved each request. It does not introduce account transactions or an approval status for legacy accounts. Existing accounts stay active.

## Key-management design

The current customer encryption stays intact. Existing stored files use Hooks and keys derived from MASTER_KEY, user ID, and purpose; those keys are not exportable DEKs. Therefore, the plan keeps the current encrypted customer file and creates a temporary encrypted review copy for each new application.

1. Create a random 256-bit DEK for the new application.
2. Encrypt each temporary review document copy with AES-256-GCM, using a fresh 96-bit nonce and AAD that binds the application, customer, document kind, and format version.
3. Wrap the DEK with the provisioned bank review RSA public key using RSA-OAEP-SHA256. Persist only the wrapped DEK, key ID, and encrypted review copies.
4. Let the applicant download a package containing the wrapped DEK and safe identifiers. The applicant sends this package manually to the bank admin over the agreed channel.
5. The admin imports the package in the admin page. The backend checks application ID, key ID, and package fingerprint against its stored record before enabling review.
6. The admin views the temporary review copy through an authorized backend endpoint. The backend unwraps the DEK and decrypts in memory. It does not send private keys or plaintext DEKs to browser JavaScript.
7. After approve/reject, remove temporary review copies and invalidate the wrapped DEK. Keep the original customer-encrypted files unchanged.

The class prototype uses one provisioned reviewer/admin key. The backend can open the encrypted private key using a separate environment secret, so this design is not end-to-end encrypted.

## Repository areas changed

| Path | Planned change |
|---|---|
| BE/DB.py | Add idempotent migrations for user role, admin key metadata, account applications, temporary review documents, and audit events. Treat all existing accounts as active. Keep the current account_number column intact. |
| BE/App.py | Public registration creates a pending application, generates review package, and withholds account number. Add admin authentication/role checks, application inbox/detail, package import, document review, and approve/reject endpoints. Restrict pending/rejected customer sessions to application status and package download. Preserve active customer's owner-only endpoints. |
| BE/key_management.py (new) | Isolate AES-GCM temporary review encryption, RSA-OAEP wrapping/unwrapping, key package parsing/versioning, and encrypted private-key loading. Keep the existing BE/Hooks.py and BE/ciphers.py customer encryption behavior. |
| BE/provision_admin.py (new or equivalent command) | Provision one admin and reviewer RSA key pair using trusted setup. Never provide public registration with admin role. Ensure secrets are supplied through environment configuration and not committed. |
| FE/templates/index.html | Add applicant pending/rejected status and package download state while keeping the current registration and active customer dashboard. |
| FE/templates/admin.html (new) | Separate authenticated admin page for pending queue, package import, document review, and decision. |
| FE/static/js/app.js | Route login based on server-returned role/application state; handle pending, rejected, and active applicant/customer views. |
| FE/static/js/admin.js (new) and FE/static/css/app.css | Admin page interactions, document display/download, decision confirmation, loading/errors, and accessible status labels. |
| .env.example | Document separate reviewer-private-key encryption secret and required key configuration without real values. |
| README.md | Correct the stale statement/badge describing encryption as inactive; document provisioning and pending account review. |
| docs/CRYPTO_DESIGN.md and report/main.typ | Explain the temporary review copy, DEK wrapping, out-of-band package, retention, and server-trust limit. Leave unrelated report material alone. |
| tests/test_app_e2e.py and tests/test_ciphers.py | After implementation, update or add verification for pending/approved/rejected access and key-package tamper. Existing customer encryption regression must remain covered. |

No account_number schema rebuild is planned. The app may reserve a number during registration to preserve the existing NOT NULL constraint, but the API and UI must not reveal it until approval.

## API contract implemented

| Method and path | Result |
|---|---|
| POST /api/register | Create customer + pending application; return application_id and status, never account number. |
| POST /api/login | Return authenticated role and application state so the UI routes safely. |
| GET /api/me/application | Applicant reads only application status/rejection reason. |
| GET /api/me/application/key-package | Applicant downloads versioned wrapped-key package. |
| GET /api/admin/applications | Admin lists pending applications with minimum necessary details. |
| GET /api/admin/applications/<id> | Admin reads application summary. |
| POST /api/admin/applications/<id>/key-package/import | Admin submits package received from applicant; backend validates exact match. |
| GET /api/admin/applications/<id>/documents/<kind> | Admin reads one submitted review copy only after package import and while pending_review. |
| POST /api/admin/applications/<id>/decision | Admin approves or rejects; rejection requires a reason. |
| Existing GET /api/me and /api/me/documents/<kind> | Active customer only; keep owner ID derived from authenticated session. |

## Four-person work split and ownership

| Member | Owns | Definition of done |
|---|---|---|
| 1 — Cryptography | Key provisioning primitives, DEK, AES-GCM review copy, RSA-OAEP package, private-key-at-rest handling, cleanup. | Package round-trip works; wrong key/AAD/tamper fails closed; no plaintext key is persisted or exposed. |
| 2 — Backend and data | Schema migration, registration/application state, role checks, package import, admin review endpoints, decision/audit, legacy compatibility. | New accounts are pending; admin gates hold server-side; old accounts and customer downloads remain functional. |
| 3 — Frontend | Applicant status/package screen and separate admin interface. | Applicant sees no account number before approval; admin can import, review, approve/reject; errors and loading are clear. |
| 4 — Integration and documentation | API/schema contract, provisioning/setup notes, manual verification matrix, report/README, merge coordination. | One repeatable demo covers both decisions and legacy regression; limitations and data-retention assumption are explicit. |

## Implementation order

1. Confirm the account-application context and agree the email transport; freeze state names, API response shapes, and package schema.
2. Record current behavior and make a safe database backup before applying migrations.
3. Agree the reviewer key ID, environment-secret names, package fields, and AAD fields.
4. Implement schema/provisioning and cryptographic helper behind unit-level interfaces.
5. Change registration to create a pending application and encrypted review copies.
6. Add applicant status/package delivery and admin import/review/decision APIs.
7. Build the applicant status panel and separate admin page against the agreed API.
8. Integrate; manually verify pending, approval, rejection, tamper, role bypass, and legacy customer flow.
9. Update README and report to describe behavior that exists.

## Manual verification matrix

| Scenario | Expected outcome |
|---|---|
| New valid application | Pending state; no account number in response/UI; encrypted customer and review copies created. |
| Applicant downloads package | Contains wrapped DEK and identifiers only; no raw key, document, password, or token. |
| Admin opens docs before package import | Denied. |
| Admin imports wrong application/key/fingerprint | Rejected; application remains inaccessible. |
| Valid import | Application becomes pending_review; assigned admin can view submitted docs; access is audited. |
| Approve | Account becomes active; number is shown; owner-only document downloads still work. |
| Reject | Account remains inactive; applicant sees reason/status only; review ciphertext/envelope removed. |
| Customer attempts admin API or third party changes application ID | Denied server-side. |
| Existing account from pre-migration DB | Remains active and can still access own account/documents. |
| Tampered review ciphertext or GCM metadata | Decryption fails; no plaintext returned. |

## Prompt templates

### General implementation prompt

Read the current repository files before editing. Implement only the confirmed Assignment 2 account-application review flow described in docs/PRD_Assignment_2_Admin_Key_Sharing.md. New signups wait for bank admin approval; applicants deliver a wrapped-DEK package by email; admin imports it and reviews temporary encrypted document copies. Preserve existing customer encryption, legacy active accounts, and owner-only personal document routes. First list the exact files and small patch plan. Do not invent new account, transaction, balance, or production banking features. After the patch, explain every changed file, assumptions, rollback/migration behavior, and manual verification steps. Never claim verification was run if it was not.

### Cryptography task prompt

Inspect BE/ciphers.py and BE/Hooks.py. Add a separate, versioned key-management helper for temporary review copies only. Use a random per-application 256-bit DEK, AES-256-GCM with a fresh nonce per file and AAD binding application/customer/document/version, and RSA-OAEP-SHA256 wrapping to the provisioned reviewer public key. Keep the existing customer encryption paths unchanged. Store no plaintext DEK/private key. Validate package fields and fail closed on wrong key, altered package, nonce, tag, or AAD.

### Backend task prompt

Inspect BE/App.py and BE/DB.py before editing. Add idempotent migrations and role/status checks for the agreed account-application flow. Public registration must always create a customer in pending state and must not return the account number. Existing accounts stay active. Require admin role for the queue, key-package import, document view, and decision. Pending/rejected applicants may access only application status/package routes. Preserve authenticated owner checks on existing customer endpoints. Use transactions/cleanup to avoid half-created applications.

### Frontend task prompt

Inspect FE/templates/index.html, FE/static/js/app.js, and FE/static/css/app.css. Keep the current registration form and active customer dashboard. Add a pending application status and wrapped-key package download with email instructions. Build a separate admin page with queue, package import, review documents, approve/reject, and reason. Use server-returned role/status for navigation; frontend hiding is not access control. Never put DEK/private key in localStorage/sessionStorage.

### Security review prompt

Review the diff against the approved PRD. Trace authentication, role, application state, application ID ownership, file paths, DEK lifetime, RSA key use, AAD/nonce/tag checks, package validation, cleanup, and audit. Look for admin self-registration, IDOR, disclosure before package import, pending/rejected customer access, account-number leakage, key/plaintext in DB/log/browser, migration damage to existing accounts, and cleanup failure. Report only concrete findings with file/line and minimal correction.
