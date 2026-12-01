# PRD: Embedded PDF Digital Signature for Customer Documents

**Project:** Ruang Digital Banking, Information Security Group 22  
**Assignment:** Assignment 3 — Digital Signatures  
**Status:** Draft  
**Version:** 1.0  
**Context:** Extending Ruang Digital Banking so uploaded PDF documents can be digitally signed by their owner and verified by the application and third-party PDF readers.

---

## 1. Product Summary

Pada sistem **Ruang Digital Banking** saat ini, dokumen pendaftaran nasabah (`ktp` dan `supporting_doc`) sudah dilindungi kerahasiaan dan integritasnya saat disimpan (*at-rest*) serta saat dibagikan sementara ke Bank Admin untuk proses review. Namun, sistem belum memiliki mekanisme **authenticity** dan **non-repudiation** yang melekat langsung pada file dokumen PDF.

Assignment 3 menambahkan kapabilitas **Embedded PDF Digital Signature** dengan ketentuan:
1. Pemilik dokumen (nasabah/pemohon) dapat **menandatangani dokumen PDF** yang diunggah menggunakan **private key miliknya**.
2. Jika nasabah **belum memiliki key pair**, aplikasi dapat **membuatkan key pair** (beserta sertifikat X.509 self-signed) untuk nasabah tersebut.
3. Tanda tangan digital **tertanam langsung di dalam file PDF** menggunakan standar PDF (*ISO 32000* `/ByteRange` + `/Contents` PKCS#7/CMS) agar dapat **diverifikasi oleh aplikasi Ruang maupun third-party PDF reader** (seperti Adobe Acrobat Reader, Foxit, atau `pdfsig`).
4. Seluruh **logika signing dan verification ditulis sendiri** (library hanya digunakan untuk generasi kunci, hashing, operasi kriptografi primitif, encoding ASN.1, dan baca/tulis struktur PDF).

---

## 2. Relevant Repository Baseline (From Assignment 1 & 2)

Hanya komponen berikut dari Assignment 1 & 2 yang bersinggungan langsung dengan Assignment 3:

- **Upload & Jenis Dokumen (`BE/App.py`)**: `ALLOWED_FILES` mengizinkan format `.pdf` pada `ktp` dan `supporting_doc`.
- **Enkripsi Dokumen Nasabah (`BE/Hooks.py`, `BE/ciphers.py`)**: Dokumen yang diunggah nasabah dienkripsi *at-rest* dan didekripsi saat nasabah mengunduh melalui `/api/me/documents/<kind>`.
- **Alur Review Admin (`BE/key_management.py`, `BE/DB.py`)**: Saat nasabah menyetujui akses review (`grant-access`), salinan sementara dokumen dienkripsi dengan AES-256-GCM dan didekripsi di panel `/admin` setelah admin mengimpor paket kunci.
- **Audit Trail (`BE/DB.py`)**: Tabel `application_audit` mencatat aktivitas terkait dokumen dan review tanpa mencatat key material atau plaintext.

**Prinsip Integrasi:** Proses penandatanganan PDF dilakukan **sebelum** enkripsi (*Sign-then-Encrypt*), sehingga baik salinan milik nasabah maupun salinan review yang didekripsi oleh Admin sama-sama membawa tanda tangan digital yang utuh di dalam file PDF.

---

## 3. Goals

1. Menyediakan fitur generasi key pair asimetris dan sertifikat X.509 untuk nasabah yang belum memilikinya.
2. Memungkinkan nasabah menandatangani dokumen PDF miliknya menggunakan private key miliknya sendiri.
3. Menanamkan (*embed*) signature langsung ke dalam struktur PDF menggunakan format standar (`/ByteRange` dan `/Contents` CMS/PKCS#7 `adbe.pkcs7.detached`).
4. Memungkinkan aplikasi (Admin saat review maupun Nasabah pada dokumen miliknya) memverifikasi keaslian dan integritas PDF bertanda tangan, serta mencocokkan kunci penandatangan dengan pemilik sah di database.
5. Mendukung verifikasi oleh third-party PDF reader untuk nilai tambah (*bonus marks*).
6. Mengimplementasikan logika inti signing dan verification secara mandiri tanpa library PDF-signing *black-box*.

---

## 4. Out of Scope

- Menandatangani file non-PDF (`.jpg`, `.png`, `.docx`, `.xlsx`, `.mp4`, `.webm`, `.mov`).
- Integrasi dengan Certificate Authority (CA) publik / PSrE resmi atau *Timestamp Authority* (TSA / PAdES-LTV).
- Penggunaan library PDF signing *high-level* yang mengabstraksi logika signing/verification (seperti `pyHanko`, `endesive`, atau `signpdf`).
- Mengubah skema enkripsi Assignment 1 (`Hooks.py`) atau alur pertukaran DEK Assignment 2 (`key_management.py`), selain memastikan PDF yang diproses adalah versi yang sudah ditandatangani.

---

## 5. Roles and Access

| Actor | Allowed Actions |
|---|---|
| **Applicant / Customer (Document Owner)** | Membuat key pair (jika belum punya); melihat status/metadata public key miliknya; menandatangani PDF miliknya saat/setelah upload; mengunduh PDF bertanda tangan dan memverifikasi status signature-nya. |
| **Bank Admin (Reviewer)** | Memverifikasi signature pada dokumen PDF milik pemohon setelah salinan review didekripsi di panel `/admin`; mengunduh PDF bertanda tangan untuk pengecekan eksternal (jika diperlukan dalam review). |
| **Third-Party PDF Reader** | Membaca struktur `/ByteRange` dan `/Contents` PKCS#7 pada PDF yang diunduh untuk memverifikasi integritas dokumen secara independen. |
| **System** | Mengelola `user_keys`, memvalidasi kepemilikan dokumen, menjalankan logika signing & verification mandiri, menjalankan alur *Sign-then-Encrypt*, dan mencatat event ke audit log. |

---

## 6. End-to-End Workflow

### A. Key Pair & Certificate Generation (Nasabah)
1. Saat nasabah belum memiliki key pair aktif, nasabah dapat memicu pembuatan kunci (melalui tombol/endpoint generate key, atau otomatis saat memilih opsi sign).
2. Sistem menghasilkan pasangan kunci asimetris (**RSA 2048-bit** atau **3072-bit**) dan sebuah **self-signed X.509 certificate** yang memuat identitas nasabah (`CommonName` / `Email` / `User ID`).
3. **Public key** dan **certificate (PEM)** disimpan pada tabel baru `user_keys`.
4. **Private key** dienkripsi sebelum disimpan menggunakan **AES-256-GCM** (dengan kunci yang diturunkan dari passphrase/password nasabah via PBKDF2, atau key-encryption key terpisah sesuai model prototype dengan pencatatan risiko pada analisis). Private key polos tidak pernah disimpan di database atau dicatat di log.

### B. Signing & Embedding Signature ke PDF (*Sign-then-Encrypt*)
1. Nasabah memilih/mengunggah dokumen PDF (`ktp` atau `supporting_doc`) dan melakukan aksi penandatanganan (memasukkan konfirmasi/passphrase untuk membuka private key sementara di memori).
2. **Persiapan Struktur PDF (via library PDF)**:
   - Sistem menambahkan AcroForm signature field (`/FT /Sig`) dengan `/Filter /Adobe.PPKLite` dan `/SubFilter /adbe.pkcs7.detached`.
   - Sistem menyisipkan placeholder `/ByteRange [0 0000000000 0000000000 0000000000]` dan placeholder `/Contents <0000...0000>` berukuran tetap.
3. **Perhitungan ByteRange & Hashing (Logika Sendiri)**:
   - Sistem menentukan offset sebenarnya sebelum `<` dan sesudah `>` pada `/Contents`, lalu menuliskan nilai `/ByteRange [0 len1 offset2 len2]` tanpa menggeser offset.
   - Sistem mengambil seluruh byte PDF sesuai `ByteRange` (mengecualikan isi `/Contents`) dan menghitung hash **SHA-256**.
4. **Penandatanganan & Pembungkusan CMS (Logika Sendiri)**:
   - Sistem menyusun `signedAttrs` (`contentType`, `signingTime`, `messageDigest`).
   - Sistem melakukan DER-encoding `signedAttrs` (tag `SET OF` `0x31`), menghitung SHA-256, lalu menandatanganinya dengan **private key nasabah** (`RSASSA-PKCS1-v1_5` dengan SHA-256).
   - Sistem membungkus `certificate`, `signedAttrs`, dan `signature` ke dalam struktur ASN.1 CMS `SignedData`, mengonversinya ke hex dengan zero-padding, dan menuliskannya ke placeholder `/Contents`.
5. **Penyimpanan & Review**:
   - PDF hasil signing kemudian dienkripsi dengan `Hooks.protect()` untuk penyimpanan nasabah.
   - Jika nasabah melakukan *grant-access* untuk review Admin (Assignment 2), file yang dienkripsi dengan DEK adalah PDF yang sudah bertanda tangan tersebut.

### C. Signature Verification
1. **Di Aplikasi Ruang (Admin & Nasabah)**:
   - Untuk Admin: verifikasi dijalankan pada PDF salinan review yang sudah didekripsi (setelah key package diimpor).
   - Untuk Nasabah: verifikasi dijalankan pada PDF miliknya yang sudah didekripsi (atau file PDF yang diunggah untuk dicek).
   - **Langkah Verifikasi (Logika Sendiri)**:
     1. Ekstrak `/ByteRange` dan `/Contents` dari PDF.
     2. Validasi `ByteRange` harus mencakup seluruh file dari byte `0` hingga `EOF` kecuali tepat token `/Contents` (mencegah *byte-range manipulation / shadow attack*).
     3. Hitung ulang SHA-256 atas byte sesuai `ByteRange`.
     4. Decode CMS `SignedData` dari `/Contents` untuk mengambil `certificate`, `signedAttrs`, dan `signature`.
     5. Bandingkan `messageDigest` pada `signedAttrs` dengan hasil SHA-256 aktual.
     6. Verifikasi `signature` atas DER-encoded `signedAttrs` menggunakan public key dari `certificate`.
     7. **Owner Binding Check**: Cocokkan public key pada `certificate` di dalam PDF dengan `public_key_pem` milik pemilik dokumen (`user_id`) di tabel `user_keys`.
   - Aplikasi menampilkan status verifikasi secara jelas: `VALID` (termasuk identitas penandatangan, waktu sign, dan kecocokan pemilik) atau `INVALID` beserta alasan spesifik (dokumen dimodifikasi, tanda tangan rusak, ByteRange tidak valid, atau penandatangan bukan pemilik dokumen).
2. **Di Third-Party PDF Reader**:
   - Nasabah atau Admin dapat mengunduh PDF bertanda tangan dan membukanya di Adobe Acrobat Reader / Foxit / `pdfsig`.
   - Third-party reader harus mendeteksi signature tertanam dan menyatakan bahwa **dokumen tidak dimodifikasi sejak ditandatangani** (catatan: status *trust* sertifikat akan tampil sebagai *unknown* karena menggunakan *self-signed certificate*, kecuali sertifikat di-trust secara manual).

---

## 7. Technical & Data Design

### A. Pembagian Library vs Logika Sendiri
| Komponen | Implementasi | Keterangan |
|---|---|---|
| Key Pair Generation & RSA Sign/Verify | `pycryptodome` | Diizinkan (key generation, hash, encryption/decryption). |
| X.509 Self-Signed Certificate | `cryptography.x509` | Diizinkan untuk membungkus public key ke format sertifikat standar. |
| PDF Read/Write & AcroForm Placeholder | `pypdf` | Diizinkan hanya untuk membaca/menulis struktur PDF. |
| CMS `SignedData` ASN.1 Encode/Decode | `asn1crypto.cms` | Hanya untuk serialisasi/deserialisasi struktur ASN.1 DER. |
| `ByteRange` Slicing, Validation, `signedAttrs` Digest, Signature Creation & Verification, Owner Binding | **Logika Mandiri (`BE/pdf_signing.py`)** | Seluruh alur inti signing & verification ditulis sendiri. |

### B. Skema Database Baru (`BE/DB.py`)
Menambahkan tabel `user_keys`:
- `id` (PK)
- `user_id` (FK -> `users.id`)
- `key_id` (TEXT UNIQUE)
- `public_key_pem` (BLOB)
- `certificate_pem` (BLOB)
- `encrypted_private_key` (BLOB)
- `algorithm` (TEXT, default `'RSA-PKCS1v15-SHA256'`)
- `active` (INTEGER, default `1`)
- `created_at` (TEXT)

### C. Ringkasan Endpoint Baru (Rancangan)
| Method | Path | Role | Purpose |
|---|---|---|---|
| `GET` | `/api/me/keys` | Customer | Cek apakah user sudah punya key pair & lihat info sertifikat/key_id. |
| `POST` | `/api/me/keys/generate` | Customer | Generate key pair & X.509 certificate jika belum punya. |
| `POST` | `/api/me/documents/<kind>/sign` | Customer | Menandatangani dokumen PDF milik user (`ktp` / `supporting_doc`) dan memperbarui file terenkripsi. |
| `GET` | `/api/me/documents/<kind>/verify` | Customer | Memverifikasi embedded signature pada dokumen PDF milik sendiri. |
| `GET` | `/api/admin/applications/<id>/documents/<kind>/verify` | Admin | Memverifikasi embedded signature pada review copy PDF yang sudah didekripsi. |

---

## 8. Acceptance Criteria

1. **Key Pair Generation**: Nasabah yang belum memiliki key pair dapat men-generate key pair + self-signed certificate melalui UI/API; private key tersimpan terenkripsi dan tidak pernah terekspos dalam respons API atau log.
2. **Embedded PDF Signing**: Nasabah dapat menandatangani PDF `supporting_doc` (atau `ktp` berformat `.pdf`) menggunakan private key miliknya, dan signature tertanam di dalam PDF.
3. **In-App Verification (Valid & Tamper Detection)**:
   - Verifikasi pada PDF asli yang sudah ditandatangani mengembalikan status `VALID` beserta metadata penandatangan.
   - Jika 1 byte saja pada PDF diubah setelah ditandatangani, verifikasi gagal (`INVALID`).
   - Jika PDF ditandatangani menggunakan kunci milik user lain, pengecekan *owner binding* menolak sebagai tidak sah.
4. **Compatibility with Assignment 1 & 2**: PDF yang sudah ditandatangani tetap dapat dienkripsi/didekripsi di penyimpanan nasabah maupun saat proses *grant-access* dan review Admin tanpa merusak signature di dalamnya.
5. **Third-Party Reader Verification**: PDF hasil unduhan yang dibuka di Adobe Acrobat Reader / Foxit / `pdfsig` menampilkan bahwa embedded digital signature terdeteksi dan integritas dokumen valid (*document has not been modified*).
6. **Auditability**: Aktivitas generasi kunci, signing, dan verifikasi tercatat di `application_audit` tanpa membocorkan key material atau data sensitif.