/* Service worker: offline shell, fresh data when online, push notifications. */
const VERSION = "radar-v5";
const SHELL = ["app.html", "index.html", "config.js", "manifest.webmanifest", "assets/app.css", "assets/shell.css", "assets/core.js",
  "assets/app.js", "assets/copilot.js", "assets/globe-view.js", "assets/reader.js", "assets/favicon.svg", "assets/icon-192.png",
  "data/radar.json", "data/countries.geo.json"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(VERSION).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== VERSION).map((k) => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET") return;
  if (url.pathname.includes("/api/")) return;                      // API: always network
  if (url.origin !== location.origin) return;                       // CDNs: browser cache
  const isData = url.pathname.endsWith(".json");
  e.respondWith(
    (isData ? fetch(e.request).then((r) => { const copy = r.clone(); caches.open(VERSION).then((c) => c.put(e.request, copy)); return r; }).catch(() => caches.match(e.request))
            : caches.match(e.request).then((hit) => hit || fetch(e.request).then((r) => { const copy = r.clone(); caches.open(VERSION).then((c) => c.put(e.request, copy)); return r; })))
  );
});
self.addEventListener("push", (e) => {
  let d = { title: "Borrowed Demand Radar", body: "New signal", url: "app.html#today" };
  try { d = Object.assign(d, e.data.json()); } catch (err) { /* plain text */ }
  e.waitUntil(self.registration.showNotification(d.title, { body: d.body, icon: "assets/icon-192.png", badge: "assets/icon-192.png", data: { url: d.url } }));
});
self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const target = (e.notification.data && e.notification.data.url) || "app.html#today";
  e.waitUntil(self.clients.matchAll({ type: "window" }).then((ws) => { for (const w of ws) { if ("focus" in w) { w.navigate(target); return w.focus(); } } return self.clients.openWindow(target); }));
});
