const cache = "mt-static-3";
self.addEventListener("install", (e) =>
  e.waitUntil(
    caches
      .open(cache)
      .then((c) =>
        c.addAll([
          "/static/logo.svg",
          "/static/site.css",
          "/static/hub.css",
          "/static/offline.html",
          "/static/offline.js",
          "/static/trip-vault.js",
          "/static/fonts/cyrillic.woff2",
          "/static/fonts/latin.woff2",
        ]),
      )
      .then(() => self.skipWaiting()),
  ),
);
self.addEventListener("activate", (e) =>
  e.waitUntil(
    caches
      .keys()
      .then((ks) =>
        Promise.all(
          ks
            .filter((k) => k.startsWith("mt-static-") && k !== cache)
            .map((k) => caches.delete(k)),
        ),
      )
      .then(() => self.clients.claim()),
  ),
);
self.addEventListener("fetch", (e) => {
  const u = new URL(e.request.url);
  if (e.request.method !== "GET" || u.origin !== location.origin) return;
  if (u.pathname.startsWith("/static/"))
    e.respondWith(fetch(e.request).catch(() => caches.match(e.request)));
  else if (e.request.mode === "navigate")
    e.respondWith(
      fetch(e.request).catch(() => caches.match("/static/offline.html")),
    );
});
