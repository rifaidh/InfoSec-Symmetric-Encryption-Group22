(() => {
  "use strict";

  const TOKEN_KEY = "ruang_session_token";
  const authView = document.querySelector("#auth-view");
  const dashboardView = document.querySelector("#dashboard-view");
  const applicationView = document.querySelector("#application-view");
  const loginPanel = document.querySelector("#login-panel");
  const registerPanel = document.querySelector("#register-panel");
  const loginForm = document.querySelector("#login-form");
  const registerForm = document.querySelector("#register-form");
  const loginMessage = document.querySelector("#login-message");
  const registerMessage = document.querySelector("#register-message");
  const stepSections = [...document.querySelectorAll(".register-step")];
  const fileInputs = [...document.querySelectorAll(".upload-card input[type=file]")];
  let currentStep = 1;
  let toastTimeout;

  const documentLabels = {
    ktp: "Kartu Tanda Penduduk",
    supporting_doc: "Dokumen pendukung",
    selfie_video: "Video selfie",
  };

  async function request(path, options = {}) {
    const token = sessionStorage.getItem(TOKEN_KEY);
    const { parseJson = true, ...fetchOptions } = options;
    const headers = new Headers(options.headers || {});
    if (token) headers.set("Authorization", `Bearer ${token}`);
    const response = await fetch(path, { ...fetchOptions, headers });
    const contentType = response.headers.get("content-type") || "";
    const body = (parseJson || !response.ok) && contentType.includes("application/json")
      ? await response.json()
      : null;
    if (!response.ok) {
      if (response.status === 401 && token) clearSession();
      const message = response.status === 413
        ? "Total ukuran unggahan melebihi batas 60 MB."
        : body?.error || "Tidak dapat menghubungi layanan. Coba lagi.";
      const error = new Error(message);
      error.status = response.status;
      error.fields = body?.fields || {};
      throw error;
    }
    return { response, body };
  }

  function setMessage(element, text = "", type = "error") {
    element.textContent = text;
    element.classList.toggle("success", type === "success");
    element.classList.toggle("visible", Boolean(text));
  }

  function setBusy(button, busy, busyText = "Memproses...") {
    if (busy) {
      button.dataset.originalText = button.querySelector("span")?.textContent || button.textContent;
      button.disabled = true;
      const label = button.querySelector("span");
      if (label) label.textContent = busyText;
    } else {
      button.disabled = false;
      const label = button.querySelector("span");
      if (label && button.dataset.originalText) label.textContent = button.dataset.originalText;
    }
  }

  function showAuth(mode) {
    authView.classList.remove("hidden");
    dashboardView.classList.add("hidden");
    applicationView.classList.add("hidden");
    document.querySelector("#top-navigation").classList.remove("hidden");
    document.querySelector("#register-cta").classList.remove("hidden");
    document.querySelector("#logout-button").classList.add("hidden");
    const isRegister = mode === "register";
    loginPanel.classList.toggle("hidden", isRegister);
    registerPanel.classList.toggle("hidden", !isRegister);
    document.querySelector("#login-tab").classList.toggle("active", !isRegister);
    document.querySelector("#register-tab").classList.toggle("active", isRegister);
    document.querySelector("#login-tab").setAttribute("aria-selected", String(!isRegister));
    document.querySelector("#register-tab").setAttribute("aria-selected", String(isRegister));
    if (isRegister) renderStep(1);
  }

  function renderStep(step) {
    currentStep = step;
    stepSections.forEach((section) => section.classList.toggle("hidden", Number(section.dataset.step) !== step));
    document.querySelector("#step-caption").innerHTML = `LANGKAH 0${step} <span class="caption-muted">/ 03</span>`;
    document.querySelector("#step-name").textContent = ["Data diri", "Dokumen", "Keamanan"][step - 1];
    document.querySelector("#progress-fill").style.width = `${(step / 3) * 100}%`;
    document.querySelectorAll("[data-step-label]").forEach((label) => {
      const labelStep = Number(label.dataset.stepLabel);
      label.classList.toggle("current", labelStep === step);
      label.classList.toggle("completed", labelStep < step);
    });
    document.querySelector("#back-button").classList.toggle("hidden", step === 1);
    document.querySelector("#next-button").classList.toggle("hidden", step === 3);
    document.querySelector("#submit-register").classList.toggle("hidden", step !== 3);
    setMessage(registerMessage);
  }

  function validateStep(step) {
    const section = stepSections[step - 1];
    const inputs = [...section.querySelectorAll("input, textarea")];
    for (const input of inputs) {
      if (!input.checkValidity()) {
        input.reportValidity();
        return false;
      }
    }
    if (step === 1) {
      const dob = new Date(`${document.querySelector("#date_of_birth").value}T00:00:00`);
      const today = new Date();
      const age = today.getFullYear() - dob.getFullYear() - (
        today.getMonth() < dob.getMonth() ||
        (today.getMonth() === dob.getMonth() && today.getDate() < dob.getDate()) ? 1 : 0
      );
      if (!Number.isFinite(dob.getTime()) || age < 17) {
        const field = document.querySelector("#date_of_birth");
        field.setCustomValidity("Usia minimal 17 tahun.");
        field.reportValidity();
        field.setCustomValidity("");
        return false;
      }
    }
    return true;
  }

  function clearSession() {
    sessionStorage.removeItem(TOKEN_KEY);
    loginForm.elements.password.value = "";
    showAuth("login");
  }

  function formatRupiah(amount) {
    return new Intl.NumberFormat("id-ID").format(amount);
  }

  function formatDate(value) {
    const date = new Date(`${value}T00:00:00`);
    return Number.isNaN(date.getTime()) ? "—" : new Intl.DateTimeFormat("id-ID", {
      day: "numeric", month: "long", year: "numeric",
    }).format(date);
  }

  function showToast(message, isError = false) {
    const toast = document.querySelector("#toast");
    toast.textContent = message;
    toast.classList.toggle("toast-error", isError);
    toast.classList.add("visible");
    window.clearTimeout(toastTimeout);
    toastTimeout = window.setTimeout(() => toast.classList.remove("visible"), 2800);
  }

  function renderDocuments(documents) {
    const list = document.querySelector("#document-list");
    list.replaceChildren();
    document.querySelector("#document-count").textContent = `${documents.length} dokumen`;
    if (!documents.length) {
      const empty = document.createElement("p");
      empty.className = "empty-state";
      empty.textContent = "Belum ada dokumen yang tersimpan.";
      list.append(empty);
      return;
    }
    documents.forEach((documentInfo) => {
      const item = document.createElement("article");
      item.className = "document-row";
      const info = document.createElement("div");
      info.className = "document-info";
      const icon = document.createElement("span");
      icon.className = `document-icon document-${documentInfo.kind}`;
      icon.textContent = documentInfo.kind === "selfie_video" ? "VID" : documentInfo.kind === "ktp" ? "ID" : "DOC";
      const detail = document.createElement("div");
      detail.className = "document-detail";
      const title = document.createElement("strong");
      title.textContent = documentLabels[documentInfo.kind] || "Dokumen";
      const metadata = document.createElement("span");
      metadata.textContent = `${documentInfo.original_name} · ${formatBytes(documentInfo.size)}`;
      detail.append(title, metadata);
      info.append(icon, detail);
      item.append(info);
      if (isPdfDocument(documentInfo)) {
        addPdfSignatureActions(item, documentInfo, true, false, "Unduh");
      } else {
        const actions = document.createElement("div");
        actions.className = "document-actions";
        actions.append(createDownloadButton(documentInfo, "Unduh"));
        item.append(actions);
      }
      list.append(item);
    });
  }

  function createDownloadButton(documentInfo, label) {
    const download = document.createElement("button");
    download.className = "download-button";
    download.type = "button";
    download.innerHTML = `<span>${label}</span><span aria-hidden="true">↓</span>`;
    download.addEventListener("click", () => downloadDocument(documentInfo, download));
    return download;
  }

  function isPdfDocument(documentInfo) {
    return ["ktp", "supporting_doc"].includes(documentInfo.kind) &&
      /\.pdf$/i.test(documentInfo.original_name || "");
  }

  function addPdfSignatureActions(container, documentInfo, includeDownload = false,
                                  signingLocked = false, downloadLabel = "Unduh PDF") {
    const actions = document.createElement("div");
    actions.className = "document-actions";
    const signatureActions = documentInfo.signature_status === "signed"
      ? [["Verifikasi", verifyDocument]]
      : [["Tanda tangani", signDocument], ["Verifikasi", verifyDocument]];
    for (const [label, handler] of signatureActions) {
      const button = document.createElement("button");
      button.className = "download-button signature-button";
      button.type = "button";
      button.textContent = label;
      if (label === "Tanda tangani" && signingLocked) {
        button.disabled = true;
        button.title = "Salinan review sudah dibagikan dan tidak dapat diperbarui.";
      }
      button.addEventListener("click", () => handler(documentInfo.kind, button));
      actions.append(button);
    }
    if (includeDownload) {
      actions.append(createDownloadButton(documentInfo, downloadLabel));
    }
    container.append(actions);
  }

  function renderApplicationSignatureDocuments(documents, signingLocked) {
    const container = document.querySelector("#application-signature-documents");
    container.replaceChildren();
    documents.filter(isPdfDocument).forEach((documentInfo) => {
      const row = document.createElement("div");
      row.className = "signature-document";
      const name = document.createElement("strong");
      name.textContent = `${documentLabels[documentInfo.kind] || "Dokumen"} · ${documentInfo.original_name}`;
      row.append(name);
      addPdfSignatureActions(row, documentInfo, true, signingLocked);
      container.append(row);
    });
  }

  async function refreshSigningKeyStatus() {
    const { body } = await request("/api/me/keys");
    const statusText = body.has_key
      ? "Tanda tangan digital aktif."
      : "Belum ada key pair. Buat key pair sebelum menandatangani dokumen.";
    document.querySelectorAll(
      "#application-signing-key-status, #dashboard-signing-key-status"
    ).forEach((element) => { element.textContent = statusText; });
    document.querySelectorAll(".generate-signing-key").forEach((button) => {
      button.classList.toggle("hidden", Boolean(body.has_key));
    });
    document.querySelectorAll(".certificate-details").forEach((details) => {
      details.classList.toggle("hidden", !body.has_key);
      if (!body.has_key) return;
      details.querySelector('[data-certificate-field="subject"]').textContent = body.subject;
      details.querySelector('[data-certificate-field="expires_at"]').textContent =
        new Date(body.expires_at).toLocaleDateString("id-ID", {
          year: "numeric",
          month: "long",
          day: "numeric",
          timeZone: "UTC",
        });
      details.querySelector('[data-certificate-field="fingerprint"]').textContent =
        (body.fingerprint_sha256.match(/.{2}/g) || []).join(":").toUpperCase();
    });
  }

  async function generateSigningKey(button) {
    button.disabled = true;
    try {
      const { body } = await request("/api/me/keys/generate", { method: "POST" });
      await refreshSigningKeyStatus();
      showToast(`Key pair berhasil dibuat untuk ${body.subject}.`);
    } catch (error) {
      showToast(error.message, true);
    } finally {
      button.disabled = false;
    }
  }

  async function signDocument(kind, button) {
    button.disabled = true;
    try {
      const { body } = await request(
        `/api/me/documents/${encodeURIComponent(kind)}/sign`, { method: "POST" }
      );
      showToast(body.message);
      if (dashboardView.classList.contains("hidden")) await showApplication();
      else await loadDashboard();
    } catch (error) {
      showToast(error.message, true);
    } finally {
      button.disabled = false;
    }
  }

  async function verifyDocument(kind, button) {
    button.disabled = true;
    try {
      const { body } = await request(
        `/api/me/documents/${encodeURIComponent(kind)}/verify`
      );
      const message = body.status === "VALID"
        ? `VALID · ${body.signer} · ${body.signing_time || "waktu tidak tersedia"}`
        : `INVALID · ${body.reason}`;
      showToast(message, body.status !== "VALID");
    } catch (error) {
      showToast(error.message, true);
    } finally {
      button.disabled = false;
    }
  }

  function formatBytes(size) {
    if (!Number.isFinite(size) || size <= 0) return "0 KB";
    return size < 1024 * 1024
      ? `${Math.max(1, Math.round(size / 1024))} KB`
      : `${(size / (1024 * 1024)).toFixed(1)} MB`;
  }

  async function downloadDocument(documentInfo, button) {
    button.disabled = true;
    try {
      const { response } = await request(`/api/me/documents/${encodeURIComponent(documentInfo.kind)}`);
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = documentInfo.original_name;
      document.body.append(anchor);
      anchor.click();
      anchor.remove();
      URL.revokeObjectURL(url);
      showToast("Dokumen berhasil diunduh dan diverifikasi.");
    } catch (error) {
      showToast(error.message, true);
    } finally {
      button.disabled = false;
    }
  }

  async function loadDashboard() {
    const { body } = await request("/api/me");
    applicationView.classList.add("hidden");
    const profile = body.profile;
    document.querySelector("#customer-name").textContent = profile.full_name.split(" ")[0];
    document.querySelector("#profile-name").textContent = profile.full_name;
    document.querySelector("#profile-email").textContent = profile.email;
    document.querySelector("#profile-phone").textContent = profile.phone;
    document.querySelector("#profile-dob").textContent = formatDate(profile.date_of_birth);
    document.querySelector("#profile-address").textContent = profile.address;
    document.querySelector("#profile-nik").textContent = `••••••••••••${profile.nik.slice(-4)}`;
    document.querySelector("#account-number").textContent = body.account.number.replace(/(\d{4})(?=\d)/g, "$1 ");
    document.querySelector("#account-balance").textContent = formatRupiah(body.account.balance);
    document.querySelector("#today-date").textContent = new Intl.DateTimeFormat("id-ID", {
      weekday: "long", day: "numeric", month: "long",
    }).format(new Date());
    const documents = body.documents || [];
    renderDocuments(documents);
    document.querySelector("#dashboard-signature-panel").classList.toggle(
      "hidden", !documents.some(isPdfDocument)
    );
    if (documents.some(isPdfDocument)) await refreshSigningKeyStatus();
    authView.classList.add("hidden");
    dashboardView.classList.remove("hidden");
    document.querySelector("#top-navigation").classList.add("hidden");
    document.querySelector("#register-cta").classList.add("hidden");
    document.querySelector("#logout-button").classList.remove("hidden");
  }

  async function showApplication() {
    const { body } = await request("/api/me/application");
    authView.classList.add("hidden");
    dashboardView.classList.add("hidden");
    applicationView.classList.remove("hidden");
    document.querySelector("#top-navigation").classList.add("hidden");
    document.querySelector("#register-cta").classList.add("hidden");
    document.querySelector("#logout-button").classList.remove("hidden");

    const status = body.status;
    const labels = {
      pending_request: "Menunggu permintaan admin",
      pending_key_delivery: "Menunggu paket WhatsApp",
      pending_review: "Menunggu pemeriksaan admin",
      approved: "Rekening disetujui",
      rejected: "Pendaftaran ditolak",
    };
    const title = document.querySelector("#application-title");
    const description = document.querySelector("#application-description");
    const reason = document.querySelector("#application-reason");
    const packagePanel = document.querySelector("#application-package");
    const requestPanel = document.querySelector("#application-request");
    const signaturePanel = document.querySelector("#application-signature-panel");
    document.querySelector("#application-status").textContent = labels[status] || "Status aplikasi";
    reason.classList.add("hidden");
    packagePanel.classList.add("hidden");
    requestPanel.classList.add("hidden");
    signaturePanel.classList.add("hidden");

    if (status === "pending_request") {
      title.textContent = "Pendaftaran diterima.";
      description.textContent = "Admin bank akan meminta akses dokumenmu. Muat ulang setelah admin mengirim permintaan.";
    } else if (status === "pending_key_delivery") {
      title.textContent = "Satu langkah lagi sebelum pemeriksaan.";
      description.textContent = body.key_package_ready
        ? "Paket siap. Buka WhatsApp dan kirim teks paket kunci ke admin bank."
        : "Admin meminta akses ke dokumenmu. Setujui permintaan untuk membuat paket terenkripsi.";
      (body.key_package_ready ? packagePanel : requestPanel).classList.remove("hidden");
      document.querySelector("#package-delivery-status").textContent = body.review_whatsapp
        ? "Pesan akan diarahkan ke nomor WhatsApp admin yang dikonfigurasi."
        : "Nomor admin belum dikonfigurasi. Pilih kontak admin saat WhatsApp terbuka.";
    } else if (status === "pending_review") {
      title.textContent = "Dokumenmu sedang diperiksa.";
      description.textContent = "Paket kunci sudah diterima sistem. Admin bank sedang meninjau dokumen. Nomor rekening akan ditampilkan setelah pendaftaran disetujui.";
    } else if (status === "rejected") {
      title.textContent = "Pendaftaran belum dapat disetujui.";
      description.textContent = "Akun belum aktif. Hubungi bank jika kamu memerlukan penjelasan lebih lanjut.";
      if (body.decision_reason) {
        reason.textContent = "Alasan: " + body.decision_reason;
        reason.classList.remove("hidden");
      }
    } else if (status === "approved") {
      await loadDashboard();
    }
    const pdfDocuments = (body.documents || []).filter(isPdfDocument);
    if (status !== "approved" && status !== "rejected" && pdfDocuments.length) {
      signaturePanel.classList.remove("hidden");
      renderApplicationSignatureDocuments(
        pdfDocuments, Boolean(body.key_package_ready) || status === "pending_review"
      );
      await refreshSigningKeyStatus();
    }
  }

  async function sendKeyPackageWhatsApp() {
    const button = document.querySelector("#send-package-whatsapp");
    button.disabled = true;
    try {
      const { response } = await request("/api/me/application/key-package", { parseJson: false });
      const packageText = await response.text();
      const packageData = JSON.parse(packageText);
      const { body } = await request("/api/me/application");
      if (!body.review_whatsapp && !window.confirm("Nomor WhatsApp admin belum dikonfigurasi. Pastikan memilih kontak admin sebelum mengirim pesan. Lanjutkan?")) return;
      const message = `Paket kunci pemeriksaan rekening\nNama pemohon: ${body.applicant_name}\nID aplikasi: #${packageData.application_id}\n\nSalin hanya teks JSON di bawah ini untuk diimpor ke halaman admin:\n${packageText}`;
      const url = body.review_whatsapp
        ? `https://wa.me/${body.review_whatsapp}?text=${encodeURIComponent(message)}`
        : `https://api.whatsapp.com/send?text=${encodeURIComponent(message)}`;
      window.location.assign(url);
    } catch (error) {
      showToast(error.message, true);
    } finally {
      button.disabled = false;
    }
  }

  function toBase64(bytes) {
    let binary = "";
    bytes.forEach((byte) => { binary += String.fromCharCode(byte); });
    return btoa(binary);
  }

  function publicKeyBytes(pem) {
    const base64 = pem.replace(/-----BEGIN PUBLIC KEY-----|-----END PUBLIC KEY-----|\s/g, "");
    return Uint8Array.from(atob(base64), (char) => char.charCodeAt(0));
  }

  async function grantReviewAccess() {
    const button = document.querySelector("#grant-review-access");
    button.disabled = true;
    try {
      if (!window.crypto?.subtle) throw new Error("Browser membutuhkan HTTPS atau localhost untuk membuat kunci.");
      const { body: material } = await request("/api/me/application/review-material");
      const kinds = ["ktp", "supporting_doc", "selfie_video"];
      if (material.documents.length !== kinds.length ||
          !kinds.every((kind) => material.documents.some((doc) => doc.kind === kind))) {
        throw new Error("Dokumen aplikasi tidak lengkap.");
      }
      const dek = crypto.getRandomValues(new Uint8Array(32));
      const aesKey = await crypto.subtle.importKey("raw", dek, "AES-GCM", false, ["encrypt"]);
      const rsaKey = await crypto.subtle.importKey(
        "spki", publicKeyBytes(material.public_key_pem),
        { name: "RSA-OAEP", hash: "SHA-256" }, false, ["encrypt"]
      );
      const wrapped = new Uint8Array(await crypto.subtle.encrypt({ name: "RSA-OAEP" }, rsaKey, dek));
      const form = new FormData();
      form.append("wrapped_dek", toBase64(wrapped));
      for (const kind of kinds) {
        const { response } = await request(
          "/api/me/application/review-material/" + encodeURIComponent(kind),
          { parseJson: false }
        );
        const original = await response.arrayBuffer();
        const nonce = crypto.getRandomValues(new Uint8Array(12));
        const aad = new TextEncoder().encode(
          `ruang-review-v1|${material.application_id}|${material.user_id}|${kind}`
        );
        const combined = new Uint8Array(await crypto.subtle.encrypt(
          { name: "AES-GCM", iv: nonce, additionalData: aad, tagLength: 128 }, aesKey, original
        ));
        const ciphertext = new Uint8Array(32 + combined.length - 16);
        ciphertext.set(new TextEncoder().encode("RVD1"), 0);
        ciphertext.set(nonce, 4);
        ciphertext.set(combined.slice(-16), 16);
        ciphertext.set(combined.slice(0, -16), 32);
        form.append(kind, new Blob([ciphertext]), kind + ".bin");
      }
      const { body: grant } = await request("/api/me/application/grant-access", { method: "POST", body: form });
      dek.fill(0);
      await showApplication();
      showToast(grant.message);
    } catch (error) {
      showToast(error.message, true);
    } finally {
      button.disabled = false;
    }
  }

  loginForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    setMessage(loginMessage);
    if (!loginForm.reportValidity()) return;
    const button = loginForm.querySelector('button[type="submit"]');
    setBusy(button, true);
    try {
      const { body } = await request("/api/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          email: loginForm.elements.email.value.trim(),
          password: loginForm.elements.password.value,
        }),
      });
      sessionStorage.setItem(TOKEN_KEY, body.token);
      loginForm.reset();
      if (body.role === "admin") {
        window.location.assign("/admin");
      } else if (body.application_status !== "approved") {
        await showApplication();
      } else {
        await loadDashboard();
      }
    } catch (error) {
      setMessage(loginMessage, error.message);
    } finally {
      setBusy(button, false);
    }
  });

  registerForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    setMessage(registerMessage);
    if (currentStep !== 3 || !validateStep(3)) return;
    const button = document.querySelector("#submit-register");
    setBusy(button, true, "Mendaftarkan...");
    try {
      const registeredEmail = registerForm.elements.email.value.trim();
      const { body } = await request("/api/register", {
        method: "POST",
        body: new FormData(registerForm),
      });
      registerForm.reset();
      fileInputs.forEach((input) => {
        document.querySelector(`[data-file-name="${input.name}"]`).textContent = ({
          ktp: "Pilih file KTP",
          supporting_doc: "Pilih dokumen",
          selfie_video: "Pilih video selfie",
        })[input.name];
      });
      renderStep(1);
      showAuth("login");
      loginForm.elements.email.value = registeredEmail;
      loginForm.elements.password.value = "";
      setMessage(loginMessage, body.message + " Masuk untuk melihat status dan mengirim paket kunci melalui WhatsApp.", "success");
      loginPanel.scrollIntoView({ behavior: "smooth", block: "start" });
    } catch (error) {
      if (Object.keys(error.fields || {}).length) {
        const [fieldName, message] = Object.entries(error.fields)[0];
        setMessage(registerMessage, `${message}${Object.keys(error.fields).length > 1 ? ` (${Object.keys(error.fields).length} masalah ditemukan)` : ""}`);
        if (stepForField(fieldName) !== currentStep) renderStep(stepForField(fieldName));
      } else {
        setMessage(registerMessage, error.message);
      }
    } finally {
      setBusy(button, false);
    }
  });

  function stepForField(name) {
    if (["ktp", "supporting_doc", "selfie_video"].includes(name)) return 2;
    if (["password", "consent_pdp", "consent_signature"].includes(name)) return 3;
    return 1;
  }

  document.querySelector("#next-button").addEventListener("click", () => {
    if (validateStep(currentStep)) renderStep(currentStep + 1);
  });
  document.querySelector("#back-button").addEventListener("click", () => renderStep(currentStep - 1));
  document.querySelector("#login-tab").addEventListener("click", () => showAuth("login"));
  document.querySelector("#register-tab").addEventListener("click", () => showAuth("register"));
  document.querySelectorAll("[data-show-register]:not(#register-cta)").forEach((button) => {
    button.addEventListener("click", () => showAuth("register"));
  });
  document.querySelector("#register-cta").addEventListener("click", () => {
    showAuth("register");
    window.requestAnimationFrame(() => {
      registerPanel.scrollIntoView({ behavior: "smooth", block: "start" });
    });
  });
  document.querySelectorAll("[data-show-login]").forEach((button) => button.addEventListener("click", () => showAuth("login")));
  document.querySelectorAll("[data-toggle-password]").forEach((button) => {
    button.addEventListener("click", () => {
      const input = document.getElementById(button.dataset.togglePassword);
      const visible = input.type === "password";
      input.type = visible ? "text" : "password";
      button.textContent = visible ? "Sembunyi" : "Lihat";
      button.setAttribute("aria-label", visible ? "Sembunyikan kata sandi" : "Tampilkan kata sandi");
    });
  });
  fileInputs.forEach((input) => input.addEventListener("change", () => {
    const label = document.querySelector(`[data-file-name="${input.name}"]`);
    label.textContent = input.files[0]?.name || ({
      ktp: "Pilih file KTP",
      supporting_doc: "Pilih dokumen",
      selfie_video: "Pilih video selfie",
    })[input.name];
    label.classList.toggle("selected", Boolean(input.files[0]));
  }));
  document.querySelector("#copy-account").addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(document.querySelector("#account-number").textContent.replace(/\s/g, ""));
      showToast("Nomor rekening disalin.");
    } catch {
      showToast("Nomor rekening tidak dapat disalin di browser ini.", true);
    }
  });
  async function logout() {
    try {
      await request("/api/logout", { method: "POST" });
    } catch (error) {
      if (error.status === 401) {
        clearSession();
        showToast("Sesi sudah berakhir.");
      } else {
        showToast(error.message, true);
      }
      return;
    }
    clearSession();
    showToast("Kamu berhasil keluar.");
  }
  document.querySelector("#logout-button").addEventListener("click", logout);
  document.querySelector("#application-logout").addEventListener("click", logout);
  document.querySelector("#send-package-whatsapp").addEventListener("click", sendKeyPackageWhatsApp);
  document.querySelector("#grant-review-access").addEventListener("click", grantReviewAccess);
  document.querySelectorAll(".generate-signing-key").forEach((button) => {
    button.addEventListener("click", () => generateSigningKey(button));
  });

  if (sessionStorage.getItem(TOKEN_KEY)) {
    request("/api/session").then(({ body }) => {
      if (body.role === "admin") {
        window.location.assign("/admin");
      } else if (body.application_status !== "approved") {
        return showApplication();
      }
      return loadDashboard();
    }).catch((error) => {
      clearSession();
      if (error.status !== 401) setMessage(loginMessage, error.message);
    });
  }
})();
