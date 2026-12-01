(() => {
  "use strict";
  const TOKEN_KEY = "ruang_session_token";
  const token = sessionStorage.getItem(TOKEN_KEY);
  const list = document.querySelector("#application-list");
  const message = document.querySelector("#admin-message");
  let selectedId = null;
  const labels = {
    ktp: "Kartu Tanda Penduduk",
    supporting_doc: "Dokumen pendukung",
    selfie_video: "Video selfie",
  };

  function showMessage(text, success = false) {
    message.textContent = text;
    message.classList.toggle("success", success);
    message.classList.toggle("hidden", !text);
  }

  async function api(path, options = {}) {
    const headers = new Headers(options.headers || {});
    headers.set("Authorization", "Bearer " + token);
    const response = await fetch(path, { ...options, headers });
    const contentType = response.headers.get("content-type") || "";
    const body = contentType.includes("application/json") ? await response.json() : null;
    if (!response.ok) {
      const error = new Error(body?.error || "Permintaan gagal.");
      error.status = response.status;
      throw error;
    }
    return { response, body };
  }

  function handleAuthError(error) {
    if (error.status === 401 || error.status === 403) {
      sessionStorage.removeItem(TOKEN_KEY);
      window.location.assign("/");
      return true;
    }
    return false;
  }

  function setPanelState(status) {
    const imported = status === "pending_review";
    document.querySelector("#request-access-panel").classList.toggle("hidden", status !== "pending_request");
    document.querySelector("#package-import-panel").classList.toggle("hidden", status === "pending_request" || imported);
    document.querySelector("#documents-panel").classList.toggle("hidden", !imported);
    document.querySelector("#decision-panel").classList.toggle("hidden", !imported);
    document.querySelector("#detail-status").textContent = imported
      ? "Siap ditinjau"
      : status === "pending_request" ? "Belum diminta" : "Menunggu paket WhatsApp";
    document.querySelector("#detail-status").classList.toggle("ready", imported);
  }

  async function loadApplications() {
    try {
      const { body } = await api("/api/admin/applications");
      const items = body.applications || [];
      document.querySelector("#application-count").textContent = String(items.length);
      list.replaceChildren();
      if (!items.length) {
        const empty = document.createElement("p");
        empty.className = "empty-state";
        empty.textContent = "Belum ada aplikasi yang menunggu.";
        list.append(empty);
        return;
      }
      items.forEach((item) => {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "application-item" + (item.id === selectedId ? " selected" : "");
        const identity = document.createElement("span");
        const name = document.createElement("strong");
        name.textContent = item.full_name;
        const email = document.createElement("small");
        email.textContent = item.email;
        identity.append(name, email);
        const state = document.createElement("span");
        state.className = "status-pill" + (item.status === "pending_review" ? " ready" : "");
        state.textContent = item.status === "pending_review" ? "Review" : item.status === "pending_request" ? "Minta akses" : "Paket WhatsApp";
        button.append(identity, state);
        button.addEventListener("click", () => openApplication(item.id));
        list.append(button);
      });
    } catch (error) {
      if (!handleAuthError(error)) showMessage(error.message);
    }
  }

  function addField(container, label, value) {
    const item = document.createElement("div");
    item.className = "applicant-field";
    const caption = document.createElement("span");
    caption.textContent = label;
    const content = document.createElement("strong");
    content.textContent = value || "-";
    item.append(caption, content);
    container.append(item);
  }

  async function openApplication(id) {
    selectedId = id;
    try {
      const { body } = await api("/api/admin/applications/" + encodeURIComponent(id));
      const app = body.application;
      const applicant = body.applicant || {};
      document.querySelector("#detail-empty").classList.add("hidden");
      const content = document.querySelector("#detail-content");
      content.classList.remove("hidden");
      document.querySelector("#detail-id").textContent = "#" + app.id;
      document.querySelector("#detail-name").textContent = applicant.full_name || "Pemohon";
      setPanelState(app.status);

      const grid = document.querySelector("#applicant-grid");
      grid.replaceChildren();
      addField(grid, "Email", applicant.email);
      addField(grid, "Nomor telepon", applicant.phone);
      addField(grid, "NIK", applicant.nik);
      addField(grid, "Tanggal lahir", applicant.date_of_birth);
      addField(grid, "Alamat", applicant.address);
      addField(grid, "Dikirim", app.submitted_at);

      const docs = document.querySelector("#review-document-list");
      docs.replaceChildren();
      (body.documents || []).forEach((doc) => {
        const row = document.createElement("div");
        row.className = "review-document";
        const detail = document.createElement("div");
        detail.className = "review-document-details";
        const name = document.createElement("strong");
        name.textContent = labels[doc.kind] || doc.kind;
        const meta = document.createElement("small");
        meta.textContent = doc.original_name + " · " + Math.max(1, Math.round(doc.size / 1024)) + " KB";
        detail.append(name, meta);
        const actions = document.createElement("div");
        actions.className = "review-document-actions";
        const open = document.createElement("button");
        open.type = "button";
        open.className = "secondary-button";
        open.textContent = "Unduh / buka";
        open.addEventListener("click", () => downloadReviewDocument(id, doc));
        let verificationMessage;
        if (["ktp", "supporting_doc"].includes(doc.kind) && /\.pdf$/i.test(doc.original_name)) {
          const verify = document.createElement("button");
          verify.type = "button";
          verify.className = "secondary-button";
          verify.textContent = "Verifikasi tanda tangan";
          verificationMessage = document.createElement("p");
          verificationMessage.className = "signature-verification-message hidden";
          verificationMessage.setAttribute("role", "status");
          verificationMessage.setAttribute("aria-live", "polite");
          verify.addEventListener("click", () =>
            verifyReviewDocument(id, doc, verify, verificationMessage)
          );
          actions.append(verify);
        }
        actions.append(open);
        row.append(detail, actions);
        if (verificationMessage) row.append(verificationMessage);
        docs.append(row);
      });
      document.querySelector("#rejection-reason").value = "";
      showMessage("");
      await loadApplications();
    } catch (error) {
      if (!handleAuthError(error)) showMessage(error.message);
    }
  }

  async function downloadReviewDocument(id, doc) {
    try {
      const { response } = await api(
        "/api/admin/applications/" + encodeURIComponent(id) +
        "/documents/" + encodeURIComponent(doc.kind)
      );
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = doc.original_name;
      anchor.target = "_blank";
      document.body.append(anchor);
      anchor.click();
      anchor.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 30000);
    } catch (error) {
      if (!handleAuthError(error)) showMessage(error.message);
    }
  }

  async function verifyReviewDocument(id, doc, button, resultElement) {
    button.disabled = true;
    try {
      const { body } = await api(
        "/api/admin/applications/" + encodeURIComponent(id) +
        "/documents/" + encodeURIComponent(doc.kind) + "/verify"
      );
      const message = body.status === "VALID"
        ? `VALID · ${body.signer} · ${body.signing_time || "waktu tidak tersedia"}`
        : `INVALID · ${body.reason}`;
      resultElement.textContent = message;
      resultElement.classList.toggle("valid", body.status === "VALID");
      resultElement.classList.toggle("invalid", body.status !== "VALID");
      resultElement.classList.remove("hidden");
      resultElement.scrollIntoView({ behavior: "smooth", block: "nearest" });
    } catch (error) {
      if (!handleAuthError(error)) {
        resultElement.textContent = error.message;
        resultElement.classList.remove("hidden", "valid");
        resultElement.classList.add("invalid");
        resultElement.scrollIntoView({ behavior: "smooth", block: "nearest" });
      }
    } finally {
      button.disabled = false;
    }
  }

  document.querySelector("#package-import-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!selectedId) return;
    const packageText = document.querySelector("#key-package-text");
    if (!packageText.value.trim()) return showMessage("Tempel teks paket kunci dari WhatsApp.");
    try {
      await api("/api/admin/applications/" + encodeURIComponent(selectedId) +
        "/key-package/import", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ package_text: packageText.value.trim() }),
        });
      packageText.value = "";
      showMessage("Paket cocok. Dokumen siap ditinjau.", true);
      await openApplication(selectedId);
    } catch (error) {
      if (!handleAuthError(error)) showMessage(error.message);
    }
  });

  async function decide(decision) {
    if (!selectedId) return;
    const reason = document.querySelector("#rejection-reason").value.trim();
    if (decision === "reject" && !reason) {
      return showMessage("Isi alasan penolakan terlebih dahulu.");
    }
    const prompt = decision === "approve"
      ? "Setujui aplikasi ini dan aktifkan rekening?"
      : "Tolak aplikasi ini?";
    if (!window.confirm(prompt)) return;
    try {
      const { body } = await api("/api/admin/applications/" +
        encodeURIComponent(selectedId) + "/decision", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ decision, reason }),
      });
      showMessage(body.message, true);
      document.querySelector("#detail-content").classList.add("hidden");
      document.querySelector("#detail-empty").classList.remove("hidden");
      selectedId = null;
      await loadApplications();
    } catch (error) {
      if (!handleAuthError(error)) showMessage(error.message);
    }
  }

  document.querySelector("#approve-application").addEventListener("click", () => decide("approve"));
  document.querySelector("#request-review-access").addEventListener("click", async () => {
    if (!selectedId) return;
    try {
      await api("/api/admin/applications/" + encodeURIComponent(selectedId) + "/request-access",
                { method: "POST" });
      await openApplication(selectedId);
      showMessage("Permintaan akses tersedia di halaman pemohon.", true);
    } catch (error) {
      if (!handleAuthError(error)) showMessage(error.message);
    }
  });
  document.querySelector("#reject-application").addEventListener("click", () => decide("reject"));
  document.querySelector("#refresh-applications").addEventListener("click", loadApplications);
  document.querySelector("#admin-logout").addEventListener("click", async () => {
    try { await api("/api/logout", { method: "POST" }); } catch (_) {}
    sessionStorage.removeItem(TOKEN_KEY);
    window.location.assign("/");
  });

  if (!token) {
    window.location.assign("/");
  } else {
    api("/api/session").then(({ body }) => {
      if (body.role !== "admin") {
        sessionStorage.removeItem(TOKEN_KEY);
        window.location.assign("/");
        return;
      }
      loadApplications();
    }).catch((error) => {
      if (!handleAuthError(error)) showMessage(error.message);
    });
  }
})();
