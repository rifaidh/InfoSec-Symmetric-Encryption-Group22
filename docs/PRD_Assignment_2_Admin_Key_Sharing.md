# PRD: Account Application Review and Key Management

**Project:** Ruang Digital Banking, Information Security Group 22  
**Assignment:** Assignment 2 — Key Management  
**Status:** Implemented in the repository  
**Version:** 2.1  
**Context:** New customer account applications wait for bank admin review.

## 1. Product summary

Ruang currently lets a customer register, upload a KTP, supporting document, and selfie video, and immediately receives an account number. This change makes new registrations applications with a pending status. A bank admin reviews the submitted information and documents, then approves or rejects the application. An approved applicant becomes an active customer and can access the existing customer dashboard and personal documents.

To meet Assignment 2 key-management requirements, the submitted documents have two encrypted representations while the application is under review:

1. The existing customer copy remains protected by the current Hooks.protect() design so the customer can still retrieve their own documents after approval.
2. A temporary review copy is encrypted using a random symmetric data-encryption key (DEK) generated for that application. The DEK is wrapped with the bank reviewer's RSA public key. The applicant downloads this encrypted key package and sends it to the bank admin by email. The browser prepares an email draft; the applicant attaches and sends the file manually. The app does not use SMTP. The admin imports the package in the admin page before opening the temporary review copies.

The original document bytes, existing owner-only endpoints, and existing active accounts are preserved. The new flow applies to registrations made after the feature is introduced.

## 2. Current repository baseline

- Flask application in BE/App.py; SQLite schema and initialization in BE/DB.py.
- Public customer registration accepts personal details plus KTP, supporting document, selfie video, password, and PDP consent.
- Registration currently creates a user, encrypted profile and files, an account number, and returns that account number immediately.
- Bearer-token sessions protect /api/me and /api/me/documents/<kind>; document queries use the authenticated user ID.
- BE/Hooks.py and BE/ciphers.py already encrypt/decrypt profile and customer-owned files. The current object key is derived from MASTER_KEY, user_id, and data purpose. It is not an exportable DEK to wrap for an admin.
- The frontend is a single customer page in FE/templates/index.html and FE/static/js/app.js. There is no admin role, admin page, application review status, or decision workflow.
- Existing accounts have no application record. They must remain usable and be treated as active during migration.
- README's opening note and the dashboard badge say encryption is inactive, but backend code calls the crypto hooks. Correct those descriptions as part of documentation cleanup.

## 3. Goals

1. Put every new account registration into a pending state until an authorized bank admin decides.
2. Let the applicant deliver the encrypted DEK package to the reviewer without exposing the DEK in plaintext.
3. Let only an authenticated admin access submitted review documents after importing a matching package.
4. Activate the account and reveal its account number only after approval.
5. Keep the existing customer-owned encrypted documents and personal-document retrieval flow working.
6. Record application submission, package export/import, document access, and the admin decision without logging plaintext or keys.

## 4. Out of scope

- Replacing the app's current customer encryption design or re-encrypting existing customers' data.
- Transactions, balance changes, account closure, or production core-banking integration.
- Multiple reviewers, multi-party approval, automatic email delivery, MFA, or a production KMS.
- Claiming end-to-end encryption: in this prototype the backend can decrypt the admin private key using a separate environment secret.
- Creating, approving, or rejecting applications for accounts that existed before the migration.

## 5. Roles and access

| Actor | Allowed actions |
|---|---|
| Applicant/customer | Register; log in to view only application status while pending/rejected; download the wrapped-key package; use the normal customer dashboard and own-document endpoints after approval. |
| Bank admin | Sign in to a provisioned admin account; list pending applications; import a package that matches an application and active reviewer key; view that application's review documents; approve or reject with an explanation. |
| System | Encrypt both document representations, wrap/unwrap the DEK, enforce role and status checks, transition application state, remove temporary review copies after a decision, and record audit events. |

Public registration always creates a customer. It must ignore or reject any client-supplied role or account status. Admin accounts and their RSA key pair are created only through trusted provisioning.

## 6. Proposed end-to-end workflow

### A. Admin/key provisioning

1. A trusted setup command creates the first admin user and an RSA 3072-bit key pair.
2. The public key and key_id are stored as an active bank-review key.
3. The private key is encrypted at rest with a dedicated BANK_REVIEW_KEY_ENCRYPTION_KEY, separate from MASTER_KEY, and is never returned to the browser or written to logs.
4. The student prototype uses one provisioned reviewer key. Multi-admin key rotation and key custody are later extensions.

### B. Applicant submits an account application

1. Applicant completes the existing three-step registration form and uploads all three required documents.
2. The backend validates the existing registration fields and consent, creates a customer user with role customer, and creates an application with status pending_key_delivery.
3. The backend continues to save the normal customer-owned encrypted profile and document files through the existing hooks.
4. Separately, the backend generates a random 256-bit DEK for the application. It encrypts temporary copies of the three uploaded documents using AES-256-GCM. Each document uses a fresh 96-bit nonce; authenticated additional data (AAD) binds the application ID, customer ID, document kind, and format version.
5. The DEK is wrapped to the active reviewer public key using RSA-OAEP with SHA-256. The database stores only the wrapped DEK, its key ID, and the encrypted temporary review copies. It never stores the plaintext DEK.
6. Registration responds with the application ID and pending_key_delivery; it does not reveal the account number. The applicant's status page provides a versioned key-package.json download.
7. The package contains only the application ID, format version, reviewer key ID, algorithms, wrapped DEK, and a fingerprint. It contains no plaintext document, DEK, password, access token, or unnecessary personal data.
8. The applicant sends that encrypted package to the bank admin by email. The app must clearly say that sending is manual and that the package is still encrypted.

### C. Admin imports package and reviews application

1. Admin signs in and opens a separate admin page showing applications awaiting package delivery or review.
2. Admin imports the package received from the applicant.
3. The backend validates schema/version, application ID, active reviewer key ID, and the wrapped-DEK fingerprint against the server-side application record. A package for another application, recipient, or key is rejected.
4. Successful import changes the status to pending_review.
5. Admin opens the requested review documents. For each access, the backend checks admin role, application status, package-import state, document membership, and audit requirements; it unwraps the DEK, decrypts the temporary review copy, verifies the GCM tag, and returns that document.
6. The admin page displays the applicant information and all required documents for this account application. Access is only available while status is pending_review.

### D. Admin approves or rejects

1. Admin chooses Approve or Reject. Rejection requires a reason suitable for display to the applicant.
2. Approval changes application status to approved and makes the customer account active. The account number, which may be reserved internally at registration to avoid a risky database rebuild, is revealed only after approval.
3. Rejection changes application status to rejected; the applicant can see status and the rejection reason but cannot access the active-account dashboard.
4. On either terminal decision, the backend deletes temporary review ciphertexts and clears the wrapped DEK. It retains the application decision and audit metadata. The original customer-owned encrypted files remain available only if the account is approved; rejected-application data retention/deletion policy must be decided and documented before real data is used.
5. Existing customer endpoints remain owner-only. A pending or rejected applicant cannot call /api/me or download normal account documents; they can call only the limited application-status endpoint.

## 7. State model

| State | Meaning | Allowed next state |
|---|---|---|
| pending_key_delivery | Application submitted; encrypted key package is available to applicant; admin cannot read review files yet. | pending_review after valid import; rejected only if the policy permits cancellation before review. |
| pending_review | Admin imported the correct wrapped key package and may review the application documents. | approved or rejected. |
| approved | Account is active; applicant receives account number and normal customer access. | Terminal for this assignment. |
| rejected | Account is not active; applicant sees the decision/reason only. | Terminal for this assignment. |

Transitions must be atomic with review-file cleanup. If cleanup fails, deny future document access and record a cleanup error for the admin rather than reopening the application.

## 8. Functional requirements

| ID | Requirement |
|---|---|
| FR-01 | New public registrations are saved with customer role and pending application status. Existing accounts remain active after migration. |
| FR-02 | Account number is not returned to or shown to the applicant before approval. |
| FR-03 | Every new application gets a temporary review copy encrypted under a fresh per-application DEK using AES-256-GCM. |
| FR-04 | The DEK is wrapped with the active reviewer RSA public key using RSA-OAEP-SHA256; only wrapped DEK is persisted/exported. |
| FR-05 | Applicant can download the package and see instructions to send it to the bank admin by email. |
| FR-06 | Admin can import only a valid package matching the application, active key ID, and wrapped-key fingerprint. |
| FR-07 | Admin can access temporary review documents only after import and only while application status is pending_review. |
| FR-08 | Admin can approve or reject; rejection requires a reason. |
| FR-09 | Pending/rejected applicants are restricted to application status; approved customers retain current profile and owner-only document access. |
| FR-10 | Decision removes the temporary review copies and invalidates the wrapped DEK; original customer files are not modified by review. |
| FR-11 | Audit records package export/import, document reads, decision, and failures without plaintext/key material. |
| FR-12 | Existing sessions, accounts, and files remain valid; migration is repeatable and does not reset existing customer roles/status. |

## 9. Data model and API proposal

### Database

- Add users.role TEXT NOT NULL DEFAULT 'customer'. Existing user rows become customer; admin role is set only by provisioning.
- Add account_applications: id, user_id UNIQUE, status, submitted_at, reviewed_by, reviewed_at, decision_reason, admin_key_id, wrapped_dek, package_version, package_imported_at.
- Add admin_keys: id, admin_id, key_id, public_key_pem, encrypted_private_key, algorithm, active, created_at.
- Add application_review_documents: id, application_id, kind, encrypted temporary path/blob, nonce/tag or versioned ciphertext envelope, original filename/MIME/size, created_at. Do not overwrite documents rows or original customer files.
- Add application_audit: application ID, actor ID, action, document kind, outcome, timestamp, safe metadata. Never store tokens, plaintext documents, DEK, or private key.
- Keep users.account_number NOT NULL to avoid rebuilding the existing SQLite table. A number can be reserved internally at submission, but API/UI must withhold it until approved.
- Migration adds only new columns/tables and treats legacy users without an application row as active customers.

### API proposal

| Method and path | Access | Purpose |
|---|---|---|
| POST /api/register | Public | Create customer and pending application; return application ID/status only, not account number. |
| POST /api/login | Public | Authenticate; return role and application status needed for navigation. |
| GET /api/me/application | Applicant | Read limited application status and rejection reason. |
| GET /api/me/application/key-package | Applicant | Download versioned package containing only wrapped DEK and required identifiers. |
| GET /api/admin/applications | Admin | List pending submissions with minimal customer data. |
| GET /api/admin/applications/<id> | Admin | Read application review metadata. |
| POST /api/admin/applications/<id>/key-package/import | Admin | Import and validate applicant-delivered package. |
| GET /api/admin/applications/<id>/documents/<kind> | Admin | Decrypt and return one allowed review document after all checks. |
| POST /api/admin/applications/<id>/decision | Admin | Approve or reject, with required reason for rejection. |
| Existing /api/me and /api/me/documents/<kind> | Active customer | Continue owner-only access; reject pending/rejected applicants. |

Exact route names can change during implementation, but role, application ownership, status, package matching, key recipient, and audit rules cannot be weakened.

## 10. Security and privacy rules

- Authenticate every admin route and derive the actor from the session, never from client-supplied admin_id or user_id.
- Admin role can only be assigned by trusted provisioning; public registration cannot set roles.
- Enforce pending/approved/rejected state server-side. Hiding UI controls is not authorization.
- Use an OS cryptographic random generator for the DEK and nonces. Never reuse an AES-GCM nonce with the same DEK.
- RSA-OAEP uses SHA-256 and matching MGF1 SHA-256. Do not use raw RSA or PKCS#1 v1.5 encryption.
- Bind AAD to application ID, customer ID, document kind, and format version. Tampering must fail closed.
- Keep the admin private key encrypted under a separate environment secret; do not commit secrets. Do not expose the private key or plaintext DEK to browser JavaScript.
- The external package must not contain plaintext document data or DEK. Audit package export/import and each document view.
- Delete temporary admin review copies and invalidate the wrapped DEK after a decision. Revoke server access even if an admin has already downloaded a document.
- The server can decrypt the reviewer private key, so state clearly that this prototype is not end-to-end encrypted.
- Use synthetic data only. The pending/rejected KYC retention policy must be documented before using real personal data.

## 11. Acceptance criteria / manual verification

1. A new registration returns pending_key_delivery and does not display an account number.
2. The new applicant can log in only to see application status and download the encrypted key package.
3. Existing seeded/legacy customer accounts still open their dashboard and download their own existing documents.
4. Admin account cannot be created by submitting a public registration request with role=admin.
5. Unauthenticated and customer requests to admin APIs are rejected.
6. Admin cannot view documents before importing the correct package.
7. Wrong application ID, key ID, altered wrapped key, or malformed package is rejected without exposing document content.
8. After a valid import, admin can view only the submitted documents for that application and accesses are audited.
9. Approve activates customer access and reveals account number; the customer can still retrieve original documents through existing owner-only endpoints.
10. Reject leaves account inactive and exposes only status/reason; admin review copies and wrapped DEK are removed.
11. A third customer cannot access the application or documents by changing IDs.
12. After a decision, review-document endpoints fail and no DEK/private-key/plaintext is found in DB/log responses.

## 12. Four-person work split and sequence

| Member | Workstream | Deliverables |
|---|---|---|
| 1 | Cryptography/key management | Isolated helper for per-application AES-GCM review copies, RSA-OAEP wrapping, versioned key package, encrypted admin private key, safe cleanup. |
| 2 | Backend/database/access control | Idempotent migration, provisioning, registration pending state, login/status checks, admin routes, decision transaction, audit and original-file compatibility. |
| 3 | Frontend | Pending application status/package download screen; separate admin page for inbox, import, document review, approve/reject; role-based navigation and error/loading states. |
| 4 | Integration/documentation/manual QA plan | API/schema contract, acceptance checklist, test data/demo steps, README and report corrections, integration review, retention and server-trust limitations. |

Sequence: baseline and agree contract → provision reviewer key and schema → implement crypto helper → registration and status gates → admin API → admin/applicant UI → integration and manual verification → update report/demo. Agree response shapes before parallel work.

## 13. Demo sequence

1. Show an existing customer account still works.
2. Register a new applicant with dummy KTP, supporting document, and selfie video. Show pending_key_delivery and that no account number is displayed.
3. Download the encrypted key package as applicant and show it contains a wrapped DEK, not a plaintext key or document.
4. Simulate sending the package by email; log in as admin in another browser and import it.
5. Show the admin can review the submitted documents only after import.
6. Approve the application; log in as applicant and show active status and account number.
7. Repeat with another dummy application and reject with a reason; show normal account endpoints are blocked.
8. Show original customer document retrieval remains functional after approval.

## 14. Decisions to confirm before implementation

- This account-application approval flow replaces the previous proposal where an admin requested access to an already-active customer's documents and the customer approved each request.
- New applications wait for admin review; existing accounts remain active.
- The applicant sends the encrypted key package to the admin by email, as required by the assignment brief; admin imports it in the new admin page.
- The project uses one provisioned reviewer/admin key for the class prototype. Multi-admin routing/key rotation is out of scope.
- Review documents are temporary copies; existing customer-encrypted originals are preserved and are not re-encrypted.
- The account number may be reserved internally at registration to preserve the current SQLite schema but remains hidden until approval.

