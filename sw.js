// Verhoog het nummer bij elke wijziging aan de app zelf. De opgeslagen plaatsen (DATA) blijven dan bewaard.
const APP = 'wijsbeer-app-v9', DATA = 'wijsbeer-data-v1';
const VAST = ['./icon.svg', './body.png', './head.png', './lib/opening_hours.min.js'];   // wijzigt enkel met een nieuw nummer
const FILES = ['./', './index.html', './manifest.json', ...VAST];
self.addEventListener('install', e => e.waitUntil(
  caches.open(APP).then(c => c.addAll(FILES.map(f => new Request(f, { cache: 'reload' })))).then(() => self.skipWaiting())));
self.addEventListener('activate', e => e.waitUntil(
  caches.keys().then(ks => Promise.all(ks.filter(k => k !== APP && k !== DATA).map(k => caches.delete(k)))).then(() => self.clients.claim())));

const vast = new Set(VAST.map(f => new URL(f, self.registration.scope).pathname));
self.addEventListener('fetch', e => {
  const u = new URL(e.request.url);
  if (e.request.method !== 'GET' || u.origin !== location.origin) return;
  // Afbeeldingen en bibliotheek: meteen uit de cache.
  if (vast.has(u.pathname)) { e.respondWith(caches.match(e.request).then(c => c || fetch(e.request))); return; }
  // De rest: netwerk eerst, maar bij traag bereik na 2,5 s de bewaarde versie. Het netwerkantwoord ververst intussen de cache.
  const naam = u.pathname.includes('/data/') ? DATA : APP;
  const net = fetch(e.request).then(async r => {
    if (r.ok) { const copy = r.clone(); await (await caches.open(naam)).put(e.request, copy); }
    return r;
  });
  e.waitUntil(net.catch(() => {}));
  e.respondWith((async () => {
    const bewaard = await caches.match(e.request);
    if (!bewaard) return net;
    return Promise.race([net.catch(() => bewaard), new Promise(ok => setTimeout(() => ok(bewaard), 2500))]);
  })());
});
