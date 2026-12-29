"use strict";
const $ = (s) => document.querySelector(s);
const all = (s) => document.querySelectorAll(s);

all("[data-menu]").forEach((el) => el.addEventListener("click", () => document.body.classList.toggle("menu-open")));
all("[data-profile-menu]").forEach((button) => button.addEventListener("click", (event) => {
  event.stopPropagation();
  const menu = button.closest(".profile-menu");
  menu.classList.toggle("open");
  button.setAttribute("aria-expanded", menu.classList.contains("open"));
}));
document.addEventListener("click", () => all(".profile-menu.open").forEach((menu) => menu.classList.remove("open")));
all("[data-font]").forEach((button) => button.addEventListener("click", () => {
  const root = document.documentElement;
  const step = Number(button.dataset.font);
  const current = Number(localStorage.getItem("bdv-font-step") || 0);
  const next = step === 0 ? 0 : Math.max(-1, Math.min(2, current + step));
  localStorage.setItem("bdv-font-step", String(next));
  root.style.fontSize = `${16 + next}px`;
}));
(() => {
  const step = Number(localStorage.getItem("bdv-font-step") || 0);
  document.documentElement.style.fontSize = `${16 + step}px`;
})();
all("[data-view]").forEach((button) => button.addEventListener("click", () => {
  const grid = document.querySelector(".grid");
  if (!grid) return;
  grid.classList.toggle("list-view", button.dataset.view === "list");
  all("[data-view]").forEach((item) => item.classList.toggle("active", item === button));
  localStorage.setItem("bdv-document-view", button.dataset.view);
}));
(() => {
  const grid = document.querySelector(".grid");
  if (grid && localStorage.getItem("bdv-document-view") === "list") {
    grid.classList.add("list-view");
    const button = document.querySelector('[data-view="list"]');
    if (button) button.classList.add("active");
  }
})();
all("[data-toggle]").forEach((btn) => btn.addEventListener("click", () => {
  const input = document.getElementById(btn.dataset.toggle);
  input.type = input.type === "password" ? "text" : "password";
  btn.textContent = input.type === "password" ? "Show" : "Hide";
}));
all("[data-confirm]").forEach((form) => form.addEventListener("submit", (e) => {
  if (!confirm(form.dataset.confirm)) e.preventDefault();
}));
all("[data-autosubmit]").forEach((el) => el.addEventListener("change", () => el.form.submit()));
all("[data-open]").forEach((el) => el.addEventListener("click", () => document.getElementById(el.dataset.open).showModal()));
all("dialog").forEach((d) => d.addEventListener("click", (e) => { if (e.target === d) d.close(); }));
all("[data-close]").forEach((el) => el.addEventListener("click", () => el.closest("dialog").close()));
all("[data-copy]").forEach((btn) => btn.addEventListener("click", () => {
  const input = document.getElementById(btn.dataset.copy);
  input.select();
  btn.textContent = document.execCommand("copy") ? "Link copied ✓" : "Press and hold the link to copy";
}));
all("[data-preview]").forEach((input) => input.addEventListener("change", () => {
  const file = input.files[0];
  if (!file) return;
  const reader = new FileReader();
  reader.onload = () => { document.getElementById(input.dataset.preview).src = reader.result; };
  reader.readAsDataURL(file);
}));

// ---------- uploads ----------
const dialog = $("#upload-dialog");
if (dialog) {
  const input = $("#file-input"), zone = $("#dropzone"), list = $("#upload-list"), start = $("#upload-start");
  const token = $('meta[name="csrf-token"]').content;
  let queue = [], uploaded = 0, busy = false;
  const size = (n) => n < 1048576 ? (n / 1024).toFixed(1) + " KB" : (n / 1048576).toFixed(1) + " MB";

  all("[data-upload]").forEach((b) => b.addEventListener("click", () => {
    if (b.dataset.category) $("#upload-category").value = b.dataset.category;
    dialog.showModal();
  }));
  dialog.addEventListener("close", () => { if (uploaded) location.reload(); });
  dialog.addEventListener("cancel", (e) => { if (busy) e.preventDefault(); });

  function add(files) {
    for (const file of files) {
      const li = document.createElement("li");
      const name = document.createElement("b"), info = document.createElement("small");
      const bar = document.createElement("progress");
      name.textContent = file.name;
      info.textContent = `${(file.name.split(".").pop() || "").toUpperCase()} · ${size(file.size)}`;
      bar.max = 100; bar.value = 0;
      li.append(name, info, bar);
      list.append(li);
      queue.push({ file, info, bar, li });
    }
    start.disabled = busy || !queue.length;
  }

  function send(item, category) {
    return new Promise((resolve) => {
      const data = new FormData();
      data.append("category", category);
      data.append("file", item.file);
      const xhr = new XMLHttpRequest();
      const done = (ok, text) => {
        item.li.className = ok ? "ok" : "bad";
        item.info.textContent = text;
        if (ok) { uploaded++; item.bar.value = 100; }
        resolve();
      };
      xhr.upload.onprogress = (e) => { if (e.lengthComputable) item.bar.value = e.loaded / e.total * 100; };
      xhr.onload = () => {
        let body = {};
        try { body = JSON.parse(xhr.responseText); } catch (e) { /* not JSON */ }
        done(xhr.status === 200 && !!body.message, body.message || body.error || "Upload failed. Sign in again.");
      };
      xhr.onerror = () => done(false, "Network error or file too large.");
      xhr.open("POST", "/upload");
      xhr.setRequestHeader("X-CSRF-Token", token);
      xhr.send(data);
    });
  }

  input.addEventListener("change", () => { add(input.files); input.value = ""; });
  ["dragenter", "dragover"].forEach((t) => zone.addEventListener(t, (e) => { e.preventDefault(); zone.classList.add("over"); }));
  ["dragleave", "drop"].forEach((t) => zone.addEventListener(t, (e) => { e.preventDefault(); zone.classList.remove("over"); }));
  zone.addEventListener("drop", (e) => add(e.dataTransfer.files));
  start.addEventListener("click", async () => {
    busy = true; start.disabled = true; start.textContent = "Uploading…";
    while (queue.length) await send(queue.shift(), $("#upload-category").value);
    busy = false; start.textContent = "Upload";
  });
}
