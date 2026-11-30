#set document(title: "PRD Assignment 2 | Account Application Review and Key Management", author: "Group 22")
#set page(paper: "a4", margin: (x: 17mm, top: 15mm, bottom: 18mm), footer: context align(right)[#text(size: 8pt, fill: luma(100))[Group 22 | PRD Assignment 2 | #counter(page).display("1")]])
#set text(font: "Arial", size: 9pt, fill: rgb("202B36"), lang: "en")
#set par(leading: 0.55em, spacing: 0.55em, justify: true)
#show heading.where(level: 1): set text(size: 16pt, weight: "bold", fill: rgb("17324D"))
#show heading.where(level: 2): set text(size: 11pt, weight: "bold", fill: rgb("246B91"))
#show heading.where(level: 1): set block(above: 0pt, below: 7pt)
#show heading.where(level: 2): set block(above: 7pt, below: 3pt)
#set list(spacing: 2pt, indent: 13pt)
#set table(stroke: 0.4pt + rgb("D5DEE5"), inset: 4pt, align: top)
#let c(s) = text(size: 7.6pt)[#s]

#text(size: 23pt, weight: "bold", fill: rgb("17324D"))[Product Requirements\ Document]
#linebreak()
#v(3pt)
#text(size: 13pt, weight: "bold", fill: rgb("246B91"))[Account Application Review and Key Management]
#linebreak()
#v(2pt)
#text(size: 9pt, fill: rgb("536575"))[Ruang Digital Banking | Group 22 | Assignment 2 | Implemented v2.1 | 17 November 2026]
#linebreak()
#v(7pt)

= 1. Product summary
Ruang currently lets a customer register, upload a KTP, supporting document, and selfie video, and immediately receives an account number. The agreed change puts every new registration in a pending state until a bank admin reviews the information and approves or rejects the application. Existing accounts remain active.

The app keeps the existing customer-encrypted files. For admin review, it creates temporary encrypted copies with a fresh symmetric data-encryption key (DEK). The applicant downloads a package containing the DEK wrapped to the bank reviewer's RSA public key and emails it to the admin. The browser prepares an email draft; the applicant attaches and sends the package manually. The app does not use SMTP. The admin imports the package in a new admin page before opening the review copies.

This replaces the previous idea of an admin requesting access to an already-active customer’s documents and waiting for the customer to approve that request. The new context is review of an account application.

== Current project baseline
The project is a Flask and SQLite web app called Ruang. Registration accepts personal details, KTP, supporting document, selfie video, password, and PDP consent. Registration currently creates a user, stores profile and files through Hooks, generates an account number, and returns it. Login uses bearer-token sessions. The customer can view their profile and download only their own documents.

BE/Hooks.py and BE/ciphers.py already implement AES-GCM, DES-CTR+HMAC, and RC4+HMAC policies for stored profile and customer files. These keys are derived from MASTER_KEY, user ID, and data purpose; they are not a DEK that can be exported and wrapped for an admin. The frontend has no admin role, application status, or decision workflow. Existing accounts must remain active and usable. README and the dashboard badge have stale text saying encryption is inactive; correct those descriptions because the backend invokes the encryption hooks.

== Goals and boundaries
Goals: new signups await a bank decision; an encrypted DEK package is distributed without plaintext key exposure; only an admin who imported the matching package can read application review copies; approval activates the account and reveals its number; existing customer encryption and owner-only endpoints continue working.

Out of scope: re-encrypting existing customer data, transactions or balances, production banking integration, multiple reviewers, automatic email, MFA/KMS, and end-to-end encryption. The prototype backend can unwrap the admin private key.

#pagebreak()
= 2. Actors and end-to-end workflow
#table(columns: (34mm, 141mm),
 [*Actor*], [*Permission*],
 [Applicant/customer], [Register and upload documents; while pending/rejected see application status and package only; after approval use the existing customer dashboard and own-document download.],
 [Bank admin], [Use a provisioned account; list applications; import a matching package; review application documents; approve or reject with a reason.],
 [System], [Encrypt and wrap keys; enforce role/state; record access and decisions; remove temporary review copies after decision.]
)

== 1. Provision reviewer
Trusted setup creates one admin and RSA-3072 key pair for the class prototype. Store the public key and key ID. Encrypt the private key at rest with BANK_REVIEW_KEY_ENCRYPTION_KEY, separate from MASTER_KEY. Do not expose it to browser JavaScript or commit the secret.

== 2. Applicant submits
Applicant completes the existing form and required uploads. Backend creates a customer and application in pending_key_delivery state. It continues to store the normal customer-owned encrypted copies through existing Hooks. Separately it creates one random 256-bit DEK and temporary review copies encrypted with AES-256-GCM. Use a fresh 96-bit nonce per file; AAD binds application ID, customer ID, kind, and format version.

The DEK is wrapped with the reviewer public key using RSA-OAEP with SHA-256. Database stores only the wrapped DEK and encrypted review copies. Applicant receives no account number yet. The applicant can download a versioned package containing application ID, reviewer key ID, algorithms, wrapped DEK, and fingerprint—never a plaintext key, document, password, or token—and manually sends it to the bank admin.

== 3. Admin imports and reviews
Admin opens a separate admin page and imports the package. Backend validates format, application ID, active key ID, and wrapped-key fingerprint against the stored record. A correct import moves the application to pending_review. Admin can then open submitted review documents. For each view, server checks role, state, package import, and document membership; unwraps DEK and decrypts in memory; verifies the GCM tag; and audits access.

== 4. Decision
Admin approves or rejects; rejection requires an applicant-facing reason. Approval activates the customer and reveals the account number. Rejection leaves the account inactive and displays status/reason only. On either decision, temporary review copies are removed and the wrapped DEK invalidated. Original customer-encrypted files stay unchanged. Retention/deletion of rejected applicants’ original KYC data must be settled before any real data is used.

#pagebreak()
= 3. States, schema, and API
== State transitions
#table(columns: (40mm, 86mm, 49mm),
 [*State*], [*Meaning*], [*Next*],
 [pending_key_delivery], [Application submitted; package can be downloaded; admin cannot open documents yet.], [pending_review after valid import],
 [pending_review], [Admin imported matching package and can review.], [approved or rejected],
 [approved], [Account active; account number shown; customer routes available.], [Terminal],
 [rejected], [Inactive; applicant sees status and reason only.], [Terminal]
)
Enforce transitions server-side and atomically. A failed cleanup must never restore access; record the failure and keep document routes blocked.

== Data model proposal
- Add users.role with default customer. Existing rows remain customers; role admin is assigned only by trusted provisioning.
- Add account_applications: user_id, status, submitted/reviewed timestamps, reviewer ID, decision reason, admin key ID, wrapped DEK, package version, import time.
- Add admin_keys: admin ID, key ID, public key, encrypted private key, algorithm, active flag, creation time.
- Add application_review_documents: application ID, kind, temporary encrypted path or blob, nonce/tag or versioned envelope, safe file metadata.
- Add application_audit: application, actor, action, document kind, result, timestamp, safe metadata. Never log plaintext or keys.
- Keep account_number NOT NULL to avoid a SQLite table rebuild. It may be reserved internally at registration but must not be returned or displayed before approval.
- Migration adds role/tables without changing existing accounts; legacy users with no application remain active.

== API contract proposal
#table(columns: (79mm, 28mm, 68mm),
 [*Route*], [*Actor*], [*Purpose*],
 [POST /api/register], [Public], [Create pending applicant; return application ID/status, no account number.],
 [POST /api/login], [Public], [Return session, role, and application state for safe UI routing.],
 [GET /api/me/application], [Applicant], [Status/rejection reason only.],
 [GET /api/me/application/key-package], [Applicant], [Download wrapped-key package.],
 [GET /api/admin/applications], [Admin], [List pending applications with minimal details.],
 [GET /api/admin/applications/<id>], [Admin], [Read application review summary.],
 [POST /api/admin/applications/<id>/key-package/import], [Admin], [Validate package and enable review.],
 [GET /api/admin/applications/<id>/documents/<kind>], [Admin], [Open one submitted review copy.],
 [POST /api/admin/applications/<id>/decision], [Admin], [Approve or reject; reason required on rejection.],
 [Existing /api/me and /api/me/documents/<kind>], [Active customer], [Preserve authenticated owner-only access.]
)
Names may change, but role, state, package match, and ownership checks must not be weakened.

#pagebreak()
= 4. Security, scope, and acceptance
== Security rules
- Generate DEK and nonce with a cryptographic random source. Never reuse a GCM nonce for the same DEK.
- Use RSA-OAEP-SHA256 and AES-256-GCM. Bind AAD to application, customer, document kind, and format version.
- Keep private key encrypted under its own environment secret. Do not expose plaintext DEK/private key in DB, logs, responses, or browser storage.
- Public registration cannot set role or status. Derive actor identity from the session, never a submitted user/admin ID.
- Pending/rejected applicants may access only status/package routes. Admin document access requires admin role, pending_review state, and successful package import.
- Delete temporary review copies and invalidate wrapped DEK on approve/reject. The server can decrypt the private key: this is not E2EE.
- Use dummy data. Document retention/deletion policy for rejected KYC files before any real data is handled.

== Acceptance criteria
1. New registration is pending and does not reveal account number.
2. Applicant can download wrapped-key package but cannot open the bank-review files.
3. Legacy customer still logs in and downloads only their own original files.
4. Public registration cannot create admin; customers cannot call admin routes.
5. Wrong app ID/key ID/fingerprint or tampered package is rejected.
6. Admin can review only after valid import; every review is audited.
7. Approve activates applicant and reveals number; existing owner-only document download works.
8. Reject exposes only status/reason; review copies and envelope are invalidated.
9. Third-party ID changes, GCM tamper, and post-decision access fail closed.
10. No plaintext DEK/private key is found in database, logs, or responses.

== Four-member plan
#table(columns: (28mm, 44mm, 103mm),
 [*Member*], [*Focus*], [*Deliverable*],
 [1], [Crypto/key management], [AES-GCM review copies, RSA-OAEP wrapping, versioned package, private-key-at-rest handling, cleanup.],
 [2], [Backend/data/RBAC], [Idempotent migration, provision admin, pending registration, login gates, admin APIs, decisions and audit; preserve legacy flow.],
 [3], [Frontend], [Applicant pending/status/package panel; separate admin queue/import/review/approve/reject page.],
 [4], [Integration/docs/manual QA], [Contract, setup notes, acceptance matrix, demo data, documentation fixes, integration and server-trust/retention caveats.]
)
Order: confirm contract → schema/provisioning → crypto helper → registration/status gate → admin APIs → UI → integration/manual checks → README/report.

== Demo
1. Show an existing account still works.
2. Register a dummy applicant; show pending and no account number.
3. Export package and demonstrate it contains wrapped DEK only.
4. Send package by email, import it as admin, and open documents.
5. Approve and confirm account activation/number and personal document download.
6. Reject a second dummy application and confirm account endpoints stay blocked.

== Decisions submitted for reconfirmation
New account applications wait for admin approval; existing accounts remain active. The applicant emails the encrypted key package to the admin, who imports it in a separate page. The prototype uses one trusted reviewer key. Temporary review copies are separate from existing customer-encrypted originals. The current account-number schema remains and the number is hidden until approval.
