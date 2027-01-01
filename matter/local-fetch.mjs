// Caribou server role. Keep the existing HTTP actions local even if optional
// Matter DCL services are loaded. This is a fetch policy, not a socket filter.
const send = globalThis.fetch;
const rejected = () => new Error('Caribou Matter accepts local action requests only');
async function localAction(input, options) {
  if (typeof input !== 'string' || options?.redirect !== 'error') throw rejected();
  const u = new URL(input);
  const method = options.method ?? 'GET';
  const action = u.port === '8787' &&
    ((u.pathname === '/states' && method === 'GET') ||
      (u.pathname === '/event/setCurrentScene' && method === 'POST')) &&
    u.searchParams.size === 1 && u.searchParams.has('k');
  const voice = u.port === '8788' && method === 'POST' && u.search === '' &&
    (u.pathname === '/voice-cowbell' || u.pathname === '/voice-calendar-ready');
  if (u.protocol !== 'http:' || u.hostname !== '127.0.0.1' || u.username ||
      u.password || u.hash || !(action || voice)) throw rejected();
  return send(u.href, {method, headers: options.headers, body: options.body,
                       signal: options.signal, redirect: 'error'});
}
Object.defineProperty(globalThis, 'fetch', {
  value: localAction, writable: false, configurable: false
});
