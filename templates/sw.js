{% load static %}
// Hey Famly service worker (#506).
//
// App-shell only: the fixed list below is the *entire* set of URLs this
// worker ever caches. Everything else — every page, every API/JSON
// response — is left to the network, uncached, so family data is never
// written to the Cache Storage. Bump CACHE_VERSION whenever SHELL_URLS
// changes so old clients drop their stale cache instead of serving it
// forever.
const CACHE_VERSION = "hey-famly-shell-v1";

const OFFLINE_URL = "{% url 'core:offline' %}";

const SHELL_URLS = [
  OFFLINE_URL,
  "{% url 'core:manifest' %}",
  "{% static 'img/favicon.png' %}",
  "{% static 'img/sidebar_logo.png' %}",
  "{% static 'img/icons/icon-192.png' %}",
  "{% static 'img/icons/icon-512.png' %}",
  "{% static 'img/icons/icon-512-maskable.png' %}",
  "{% static 'img/icons/apple-touch-icon.png' %}",
];

self.addEventListener("install", function (event) {
  event.waitUntil(
    caches.open(CACHE_VERSION).then(function (cache) {
      return cache.addAll(SHELL_URLS);
    })
  );
  self.skipWaiting();
});

self.addEventListener("activate", function (event) {
  event.waitUntil(
    caches.keys().then(function (keys) {
      return Promise.all(
        keys.filter(function (key) {
          return key !== CACHE_VERSION;
        }).map(function (key) {
          return caches.delete(key);
        })
      );
    })
  );
  self.clients.claim();
});

self.addEventListener("fetch", function (event) {
  const request = event.request;
  if (request.method !== "GET") {
    return;
  }

  // Page navigations: always network-first, so a signed-in family never
  // sees a stale cached page. Only on a network failure (offline) does it
  // fall back to the cached, branded offline page.
  if (request.mode === "navigate") {
    event.respondWith(
      fetch(request).catch(function () {
        return caches.match(OFFLINE_URL);
      })
    );
    return;
  }

  // Everything else: serve from cache only if it's one of the fixed
  // app-shell assets above. Anything not on that list — in particular
  // every HTML and JSON API response — is never intercepted here at all.
  const path = new URL(request.url).pathname;
  if (SHELL_URLS.indexOf(path) !== -1) {
    event.respondWith(
      caches.match(request).then(function (cached) {
        return cached || fetch(request);
      })
    );
  }
});
