"use strict";

const cacheName = "sitesync-shell-6";
const workspace = "/workspace";
const shell = [workspace, "/app.js", "/brand.css", "/styles.css", "/workspace-icon.svg", "/space-grotesk.woff2", "/public-sans.woff2", "/archivo-narrow.woff2", "/pipe-rack.webp"];

self.addEventListener("install", event => {
  event.waitUntil(caches.open(cacheName).then(cache => cache.addAll(shell)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", event => {
  event.waitUntil(caches.keys().then(keys => Promise.all(keys.filter(key => key.startsWith("sitesync-shell-") && key !== cacheName)
    .map(key => caches.delete(key)))).then(() => self.clients.claim()));
});

self.addEventListener("fetch", event => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET" || url.origin !== self.location.origin) return;
  const offlineHome = event.request.mode === "navigate" && url.pathname === "/";
  const cachedPath = offlineHome ? workspace : url.pathname;
  if (!shell.includes(cachedPath)) return;
  event.respondWith(fetch(event.request).catch(() => caches.open(cacheName).then(cache => cache.match(cachedPath))));
});
