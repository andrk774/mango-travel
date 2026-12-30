"use strict";

// The service worker caches the viewer, never a response from /api. A single
// encrypted package belongs to this browser session. Session rotation and
// saving use the same serialised IndexedDB transaction, including across tabs.
window.tripVault = (() => {
  const topic = "mango-trip-cleanup";
  const channel = "BroadcastChannel" in window ? new BroadcastChannel(topic) : null;
  const nonce = () => String(crypto.getRandomValues(new Uint8Array(16)));
  function notify() {
    if (channel) return channel.postMessage("clear");
    // Some embedded browsers only support storage events. Never send trip data.
    try { localStorage.setItem(topic, nonce()); }
    catch { /* The viewer also locks on focus when storage events are blocked. */ }
  }
  function onChange(refresh) {
    if (channel) return channel.addEventListener("message", refresh);
    addEventListener("storage", (event) => {
      if (event.key === topic || event.key === null) refresh();
    });
    addEventListener("focus", refresh);
  }
  let database;
  function open() {
    if (!database) database = new Promise((resolve, reject) => {
      const req = indexedDB.open("mango-travel-vault", 1);
      req.onupgradeneeded = () => req.result.createObjectStore("vault");
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => reject(req.error);
    });
    return database;
  }
  async function operation(fn) {
    const db = await open();
    return new Promise((resolve, reject) => {
      const tx = db.transaction("vault", "readwrite");
      const store = tx.objectStore("vault");
      const req = store.get("active");
      let result;
      req.onsuccess = () => {
        try {
          result = fn(req.result || {}, store);
        } catch (err) {
          reject(err);
          tx.abort();
        }
      };
      tx.onabort = () => reject(tx.error);
      tx.oncomplete = () => resolve(result);
    });
  }
  async function sync(profile, force = false) {
    if (!("indexedDB" in window)) return;
    const changed = await operation((row, store) => {
      if (!force && (row.profile || null) === profile) return false;
      if (profile) store.put({ profile }, "active");
      else store.delete("active");
      return true;
    });
    if (changed) notify();
  }
  async function key(password, salt) {
    const raw = await crypto.subtle.importKey(
      "raw", new TextEncoder().encode(password), "PBKDF2", false, ["deriveKey"],
    );
    return crypto.subtle.deriveKey(
      { name: "PBKDF2", salt, iterations: 600000, hash: "SHA-256" },
      raw, { name: "AES-GCM", length: 256 }, false, ["encrypt", "decrypt"],
    );
  }
  async function save(profile, code, password) {
    if (!profile || !window.isSecureContext || !crypto.subtle ||
        !navigator.serviceWorker || !window.indexedDB)
      throw Error("Для сохранения нужны HTTPS или localhost и локальное хранилище.");
    if (password.length < 8 || password.length > 128)
      throw Error("Укажите пароль от 8 до 128 символов.");
    // Claim this save before any network or crypto work. Removal, logout and
    // newer saves invalidate this claim even when the profile stays the same.
    const pending = nonce();
    await operation((row, store) => {
      if (row.profile !== profile)
        throw Error("Сеанс завершён. Обновите страницу.");
      store.put({ ...row, pending }, "active");
    });
    const worker = await Promise.race([
      navigator.serviceWorker.ready,
      new Promise((resolve) => setTimeout(resolve, 6000)),
    ]);
    if (!worker || !(await caches.match("/static/offline.html")))
      throw Error("Офлайн-режим ещё не готов. Обновите страницу и повторите.");
    const pack = await api("trip/" + encodeURIComponent(code) + "/offline", {});
    if (pack.vault !== profile || pack.code !== code)
      throw Error("Аккаунт изменился. Обновите страницу.");
    const salt = crypto.getRandomValues(new Uint8Array(16));
    const iv = crypto.getRandomValues(new Uint8Array(12));
    const box = await crypto.subtle.encrypt(
      { name: "AES-GCM", iv }, await key(password, salt),
      new TextEncoder().encode(JSON.stringify(pack)),
    );
    await operation((row, store) => {
      if (row.profile !== profile)
        throw Error("Сеанс завершён. Копия не сохранена.");
      if (row.pending !== pending)
        throw Error("Сохранение отменено в другой вкладке.");
      store.put({ profile, salt, iv, box }, "active");
    });
    notify();
    return pack.checked;
  }
  const read = () => operation((row) => row);
  async function unlock(password) {
    const row = await read();
    if (!row.box) throw Error("Сохранённых копий нет.");
    const bytes = await crypto.subtle.decrypt(
      { name: "AES-GCM", iv: row.iv }, await key(password, row.salt), row.box,
    );
    const current = await read();
    if (!current.box || current.profile !== row.profile ||
        String(current.iv) !== String(row.iv)) throw Error("Копия изменилась.");
    return JSON.parse(new TextDecoder().decode(bytes));
  }
  async function remove() {
    await operation((row, store) => {
      if (row.profile) store.put({ profile: row.profile }, "active");
    });
    notify();
  }
  return { save, sync, read, unlock, remove, onChange };
})();
