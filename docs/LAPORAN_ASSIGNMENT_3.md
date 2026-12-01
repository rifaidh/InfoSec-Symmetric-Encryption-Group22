# Laporan Assignment 3: Digital Signature pada Dokumen PDF Ruang

**Mata kuliah:** Keamanan Informasi
**Proyek:** Ruang Digital Banking
**Kelompok:** 22
**Topik:** Embedded PDF Digital Signature

## 1. Ringkasan

Assignment ini menambahkan tanda tangan digital pada dokumen PDF pendaftaran di aplikasi Ruang. Nasabah dapat membuat key pair, menandatangani PDF KTP atau dokumen pendukung, dan memeriksa hasilnya. Admin juga dapat memverifikasi dokumen yang telah dibuka dari salinan review. Signature disematkan ke dalam struktur PDF, sehingga aplikasi lain yang mendukung signature PDF dapat mendeteksinya.

Implementasi menggunakan RSA 2048-bit, SHA-256, CMS `SignedData`, dan signature PDF dengan `/ByteRange` serta `/Contents`. Aplikasi memeriksa integritas dokumen dan mencocokkan public key penanda tangan dengan key aktif pemilik dokumen. PDF ditandatangani sebelum dienkripsi untuk penyimpanan atau review.

## 2. Tujuan dan ruang lingkup

Tujuan implementasi:

1. Memungkinkan nasabah membuat key pair dan sertifikat X.509.
2. Menandatangani dokumen `ktp` dan `supporting_doc` yang berformat PDF.
3. Memverifikasi signature, integritas file, dan kecocokan pemilik di aplikasi Ruang.
4. Memungkinkan signature dibaca oleh PDF reader pihak ketiga.
5. Menguji bahwa perubahan dokumen dan ketidakcocokan pemilik ditolak.

Signature tidak diterapkan ke file non-PDF. Integrasi dengan CA publik/PSrE, trusted timestamp, dan PAdES-LTV tidak termasuk dalam cakupan.

## 3. Rancangan dan implementasi

### 3.1 Key pair dan sertifikat

Sistem membuat key pair RSA 2048-bit dan sertifikat X.509 self-signed yang memuat identitas pemilik. Public key dan sertifikat disimpan pada tabel `user_keys`. Private key dienkripsi menggunakan AES-256-GCM sebelum disimpan; nonce dan authentication tag digunakan untuk mendeteksi perubahan pada ciphertext. API tidak mengembalikan private key.

Untuk prototype ini, key enkripsi private key adalah secret server `RUANG_SIGNING_KEY_ENCRYPTION_KEY`, bukan passphrase yang hanya diketahui nasabah atau kunci pada HSM. Server membuka private key di memori ketika proses signing berlangsung. Ini merupakan batasan penting untuk penggunaan produksi.

### 3.2 Penandatanganan PDF

Proses signing berjalan sebelum enkripsi dokumen:

1. Sistem memeriksa bahwa input adalah PDF dan belum memiliki signature.
2. Struktur PDF diberi AcroForm signature field, `/Filter /Adobe.PPKLite`, dan `/SubFilter /adbe.pkcs7.detached`.
3. Sistem menentukan `/ByteRange` yang mencakup seluruh file kecuali nilai `/Contents`, lalu menghitung digest SHA-256 atas byte yang dicakup.
4. Sistem membentuk CMS `SignedData` dengan atribut `contentType`, `signingTime`, dan `messageDigest`.
5. Digest atribut ditandatangani dengan RSA PKCS#1 v1.5 menggunakan SHA-256, lalu CMS ditempatkan ke `/Contents`.
6. PDF bertanda tangan disimpan kembali melalui mekanisme enkripsi dokumen Ruang yang sudah ada.

Logika penghitungan dan validasi ByteRange, hashing, signing/verifikasi RSA, serta owner binding berada di `BE/pdf_signing.py`. `pypdf` menangani struktur PDF dan `asn1crypto` menangani serialisasi/deserialisasi CMS.

### 3.3 Verifikasi dan akses

Verifikasi aplikasi memeriksa bahwa ByteRange mencakup seluruh PDF selain `/Contents`, membandingkan `messageDigest` dengan digest hasil perhitungan ulang, memverifikasi signature RSA, lalu mencocokkan public key sertifikat dengan public key aktif pemilik di database. Perubahan PDF, ByteRange yang tidak valid, atau signature dari pemilik lain menghasilkan status `INVALID`.

Fitur tersedia melalui:

- **Nasabah:** membuat key pair, menandatangani PDF, mengunduh PDF, dan memverifikasi dokumennya.
- **Admin:** membuka salinan review setelah paket akses diimpor dan memverifikasi signature tanpa perlu mengunduhnya.
- **PDF reader pihak ketiga:** memeriksa signature tertanam dan status perubahan dokumen.

### 3.4 Properti keamanan dan batasan

- **Integritas:** perubahan pada byte yang ditandatangani akan membuat verifikasi gagal.
- **Autentikasi pada aplikasi:** owner binding memastikan sertifikat cocok dengan public key pemilik yang tercatat di Ruang.
- **Kerahasiaan private key tersimpan:** private key dienkripsi dengan AES-GCM, tetapi secret pembukanya dikelola server.
- **Kepercayaan sertifikat:** sertifikat self-signed tidak membentuk rantai ke CA tepercaya. PDF reader dapat melaporkan trust atau validity sebagai `UNKNOWN`, walaupun integritas dokumen dinyatakan tidak berubah.
- **Identitas hukum:** signature kriptografis dan owner binding aplikasi tidak dengan sendirinya membuktikan identitas hukum atau menyediakan non-repudiation berbasis PSrE.
- **Timestamp:** `signingTime` berasal dari sistem penandatangan; tidak ada trusted timestamp authority.

Karena dokumen pendaftaran dapat berisi data identitas, demo menggunakan dokumen sintetis. PDF tidak perlu diunggah ke situs verifikasi online.

## 4. Pengujian dan hasil

Pengujian mencakup:

| Kasus | Hasil yang diharapkan |
|---|---|
| PDF ditandatangani dengan key pemilik yang benar | `VALID`, owner cocok |
| Byte dokumen berubah setelah signing | `INVALID` |
| Nilai ByteRange dimanipulasi | `INVALID` |
| Dokumen diverifikasi dengan public key pemilik lain | `INVALID` |
| PDF tidak valid atau sudah memiliki signature | Signing ditolak |
| Alur key generation, signing, download, dan verifikasi endpoint | Berhasil; private key tidak dikembalikan API |

Suite pengujian yang dijalankan pada implementasi mencatat **25 test lulus**. CMS detached juga diperiksa secara independen menggunakan OpenSSL. Pada uji Adobe Acrobat Reader, ringkasan menyatakan dokumen tidak dimodifikasi sejak ditandatangani, sementara status signature tampil `UNKNOWN`. Status ini konsisten dengan sertifikat self-signed yang belum dipercaya Reader; status trust tersebut berbeda dari pemeriksaan owner binding oleh aplikasi Ruang.

## 5. Kesimpulan

Assignment 3 menambahkan signature PDF tertanam yang dapat dibuat pemilik dokumen dan diverifikasi oleh aplikasi Ruang maupun dideteksi oleh PDF reader pihak ketiga. Pemeriksaan internal mencakup integritas kriptografis serta kecocokan key pemilik. Untuk produksi, sistem masih memerlukan pengelolaan private key yang lebih kuat, sertifikat dari CA/PSrE tepercaya, kebijakan pencabutan sertifikat, dan trusted timestamp bila dibutuhkan.

## Referensi

1. Pedoman Assignment 3 yang diberikan sebagai dokumen instruksi perkuliahan.
2. RFC 5652, *Cryptographic Message Syntax (CMS)*.
3. RFC 8017, *PKCS #1: RSA Cryptography Specifications Version 2.2*.
4. ISO 32000-1, *Document management - Portable document format - PDF 1.7*.
5. [Implementasi signing dan verifikasi](../BE/pdf_signing.py).
6. [Dokumentasi proyek Ruang](../README.md).
