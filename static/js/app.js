"use strict";

const $ = (selector) => document.querySelector(selector);
const all = (selector) => document.querySelectorAll(selector);

function storedValue(key) {
  try {
    return localStorage.getItem(key);
  } catch (error) {
    return null;
  }
}

function storeValue(key, value) {
  try {
    localStorage.setItem(key, value);
  } catch (error) {
    return false;
  }
  return true;
}

function fontStep() {
  const value = Number(storedValue("bdv-font-step") || 0);
  return Number.isFinite(value) ? Math.max(-1, Math.min(2, value)) : 0;
}

function setMenuOpen(open) {
  document.body.classList.toggle("menu-open", open);
  const button = $(".menu-btn");
  if (button) {
    button.setAttribute("aria-expanded", String(open));
    button.setAttribute("aria-label", open ? "Close navigation" : "Open navigation");
  }
}

all("[data-menu]").forEach((element) => {
  element.addEventListener("click", () => {
    setMenuOpen(!document.body.classList.contains("menu-open"));
  });
});
window.addEventListener("resize", () => {
  if (window.innerWidth > 860) setMenuOpen(false);
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") setMenuOpen(false);
});

all("[data-profile-menu]").forEach((button) => {
  button.addEventListener("click", (event) => {
    event.stopPropagation();
    const menu = button.closest(".profile-menu");
    const open = !menu.classList.contains("open");
    menu.classList.toggle("open", open);
    button.setAttribute("aria-expanded", String(open));
  });
});
document.addEventListener("click", () => {
  all(".profile-menu.open").forEach((menu) => {
    menu.classList.remove("open");
    const button = menu.querySelector("[data-profile-menu]");
    if (button) button.setAttribute("aria-expanded", "false");
  });
});

all("[data-font]").forEach((button) => {
  button.addEventListener("click", () => {
    const current = fontStep();
    const step = Number(button.dataset.font);
    const next = step === 0 ? 0 : Math.max(-1, Math.min(2, current + step));
    storeValue("bdv-font-step", String(next));
    document.documentElement.style.fontSize = `${16 + next}px`;
  });
});
document.documentElement.style.fontSize = `${16 + fontStep()}px`;

all("[data-view]").forEach((button) => {
  button.addEventListener("click", () => {
    const grid = $(".grid");
    if (!grid) return;
    const list = button.dataset.view === "list";
    grid.classList.toggle("list-view", list);
    all("[data-view]").forEach((item) => {
      const active = item === button;
      item.classList.toggle("active", active);
      item.setAttribute("aria-pressed", String(active));
    });
    storeValue("bdv-document-view", list ? "list" : "grid");
  });
});
if ($(".grid") && storedValue("bdv-document-view") === "list") {
  $(".grid").classList.add("list-view");
  const button = $('[data-view="list"]');
  if (button) {
    button.classList.add("active");
    button.setAttribute("aria-pressed", "true");
    const gridButton = $('[data-view="grid"]');
    if (gridButton) gridButton.setAttribute("aria-pressed", "false");
  }
}

all("[data-toggle]").forEach((button) => {
  button.addEventListener("click", () => {
    const input = document.getElementById(button.dataset.toggle);
    if (!input) return;
    input.type = input.type === "password" ? "text" : "password";
    button.textContent = input.type === "password" ? "Show" : "Hide";
    button.setAttribute("aria-pressed", String(input.type === "text"));
  });
});

all("[data-confirm]").forEach((form) => {
  form.addEventListener("submit", (event) => {
    if (!window.confirm(form.dataset.confirm)) event.preventDefault();
  });
});
all("[data-autosubmit]").forEach((element) => {
  element.addEventListener("change", () => {
    if (element.form) element.form.requestSubmit();
  });
});
all("[data-open]").forEach((element) => {
  element.addEventListener("click", () => {
    const dialog = document.getElementById(element.dataset.open);
    if (dialog && !dialog.open) dialog.showModal();
  });
});
all("dialog").forEach((dialog) => {
  dialog.addEventListener("click", (event) => {
    if (event.target === dialog) dialog.close();
  });
});
all("[data-close]").forEach((element) => {
  element.addEventListener("click", () => {
    const dialog = element.closest("dialog");
    if (dialog && dialog.dataset.busy === "true") return;
    if (dialog && dialog.open) dialog.close();
  });
});
all("[data-copy]").forEach((button) => {
  button.addEventListener("click", async () => {
    const input = document.getElementById(button.dataset.copy);
    if (!input) return;
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(input.value);
      } else {
        input.select();
        if (!document.execCommand("copy")) throw new Error("Copy command was rejected.");
      }
      button.textContent = "Link copied ✓";
    } catch (error) {
      button.textContent = "Select the link and copy it manually";
    }
  });
});
all("[data-preview]").forEach((input) => {
  input.addEventListener("change", () => {
    const file = input.files[0];
    const image = document.getElementById(input.dataset.preview);
    if (!file || !image) return;
    const reader = new FileReader();
    reader.onload = () => { image.src = reader.result; };
    reader.onerror = () => { input.setCustomValidity("The selected image could not be previewed."); };
    reader.readAsDataURL(file);
  });
});

const dialog = $("#upload-dialog");
if (dialog) {
  const input = $("#file-input");
  const zone = $("#dropzone");
  const list = $("#upload-list");
  const start = $("#upload-start");
  const nameInput = $("#upload-name");
  const descriptionInput = $("#upload-description");
  const tokenMeta = $('meta[name="csrf-token"]');
  const token = tokenMeta ? tokenMeta.content : "";
  const maxBytes = Number(input.dataset.maxSize);
  const allowed = new Set(input.accept.split(",").map((item) => item.trim().replace(/^\./, "").toLowerCase()));
  let queue = [];
  let uploaded = 0;
  let busy = false;

  const formatSize = (bytes) => bytes < 1048576
    ? `${(bytes / 1024).toFixed(1)} KB`
    : `${(bytes / 1048576).toFixed(1)} MB`;

  all("[data-upload]").forEach((button) => {
    button.addEventListener("click", () => {
      const category = $("#upload-category");
      if (button.dataset.category && category) category.value = button.dataset.category;
      if (!dialog.open) dialog.showModal();
    });
  });
  dialog.addEventListener("close", () => {
    if (uploaded) window.location.reload();
  });
  dialog.addEventListener("cancel", (event) => {
    if (busy) event.preventDefault();
  });

  function showInvalid(file, message) {
    const item = document.createElement("li");
    item.className = "bad";
    const name = document.createElement("b");
    const info = document.createElement("small");
    name.textContent = file.name;
    info.textContent = message;
    item.append(name, info);
    list.append(item);
  }

  function add(files) {
    const selected = Array.from(files);
    const customName = selected.length === 1 ? nameInput.value.trim() : "";
    const description = descriptionInput.value.trim();
    for (const file of selected) {
      const extension = (file.name.split(".").pop() || "").toLowerCase();
      if (!allowed.has(extension)) {
        showInvalid(file, "This file type is not supported.");
        continue;
      }
      if (!file.size || file.size > maxBytes) {
        showInvalid(file, file.size ? "File is larger than 10 MB." : "This file is empty.");
        continue;
      }
      const item = document.createElement("li");
      const name = document.createElement("b");
      const info = document.createElement("small");
      const progress = document.createElement("progress");
      name.textContent = file.name;
      info.textContent = `${extension.toUpperCase()} · ${formatSize(file.size)}`;
      progress.max = 100;
      progress.value = 0;
      item.append(name, info, progress);
      list.append(item);
      queue.push({ file, name: customName, description, info, progress, element: item });
    }
    start.disabled = busy || !queue.length;
  }

  function send(item, category) {
    return new Promise((resolve) => {
      const body = new FormData();
      body.append("category", category);
      body.append("name", item.name);
      body.append("description", item.description);
      body.append("file", item.file);
      const xhr = new XMLHttpRequest();
      const finish = (ok, message) => {
        item.element.className = ok ? "ok" : "bad";
        item.info.textContent = message;
        if (ok) {
          uploaded += 1;
          item.progress.value = 100;
        }
        resolve();
      };
      xhr.upload.onprogress = (event) => {
        if (event.lengthComputable) item.progress.value = event.loaded / event.total * 100;
      };
      xhr.onload = () => {
        let response = {};
        try {
          response = JSON.parse(xhr.responseText);
        } catch (error) {
          response = {};
        }
        finish(
          xhr.status === 200 && Boolean(response.message),
          response.message || response.error || "Upload failed. Sign in again and retry.",
        );
      };
      xhr.onerror = () => finish(false, "Network error. Check your connection and retry.");
      xhr.ontimeout = () => finish(false, "Upload timed out. Check your connection and retry.");
      xhr.open("POST", "/upload");
      xhr.timeout = 90000;
      xhr.setRequestHeader("X-CSRF-Token", token);
      xhr.send(body);
    });
  }

  input.addEventListener("change", () => {
    add(input.files);
    input.value = "";
  });
  ["dragenter", "dragover"].forEach((type) => {
    zone.addEventListener(type, (event) => {
      event.preventDefault();
      zone.classList.add("over");
    });
  });
  ["dragleave", "drop"].forEach((type) => {
    zone.addEventListener(type, (event) => {
      event.preventDefault();
      zone.classList.remove("over");
    });
  });
  zone.addEventListener("drop", (event) => add(event.dataTransfer.files));
  start.addEventListener("click", async () => {
    const category = $("#upload-category").value;
    busy = true;
    dialog.dataset.busy = "true";
    start.disabled = true;
    start.textContent = "Uploading…";
    while (queue.length) await send(queue.shift(), category);
    busy = false;
    dialog.dataset.busy = "false";
    start.textContent = uploaded ? `Uploaded ${uploaded} file(s)` : "Retry with new selection";
    if (uploaded) start.disabled = true;
  });
}
