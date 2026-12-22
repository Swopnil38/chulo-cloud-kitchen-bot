// Local HTTP API of the bridge: /health, /qr, /send, /send-image, /send-poll. Listens on 127.0.0.1
// only.
// The WhatsApp connection is passed in as `transport`, so this file has no Baileys import.
import { createServer } from 'node:http'
import { readFile, realpath } from 'node:fs/promises'
import { extname, sep } from 'node:path'
import { timingSafeEqual } from 'node:crypto'

import { toJid } from './filter.js'
import { parsePollBody } from './polls.js'
import { ChatRateLimiter, KeyedQueue, humanDelayMs, sleep } from './limits.js'

const MAX_BODY = 64 * 1024
const MAX_IMAGE = 5 * 1024 * 1024
const IMAGE_EXT = new Set(['.png', '.jpg', '.jpeg', '.webp'])
const SEND_PATHS = new Set(['/send', '/send-image', '/send-poll'])

export function tokenMatches(expected, received) {
  if (!expected || typeof received !== 'string' || !received) return false
  const a = Buffer.from(expected)
  const b = Buffer.from(received)
  return a.length === b.length && timingSafeEqual(a, b)
}

function send(res, status, body, type = 'application/json') {
  const data = type === 'application/json' ? JSON.stringify(body) : body
  res.writeHead(status, { 'Content-Type': type, 'Cache-Control': 'no-store' })
  res.end(data)
}

async function readJson(req) {
  let size = 0
  const chunks = []
  for await (const chunk of req) {
    size += chunk.length
    if (size > MAX_BODY) throw Object.assign(new Error('body too large'), { status: 413 })
    chunks.push(chunk)
  }
  try {
    const value = JSON.parse(Buffer.concat(chunks).toString('utf8') || '{}')
    if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error('not an object')
    return value
  } catch {
    throw Object.assign(new Error('body is not a JSON object'), { status: 400 })
  }
}

const escapeHtml = (s) => String(s).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`)

function qrPage(status, dataUrl) {
  let body
  if (status.connected) {
    body = `<h1>Linked</h1><p>WhatsApp is linked as <b>${escapeHtml(status.me ?? '')}</b>. ` +
      'The bot is answering messages. You can close this page.</p>'
  } else if (dataUrl) {
    body = '<h1>Link WhatsApp</h1><ol><li>Open WhatsApp on the kitchen phone.</li>' +
      '<li>Tap <b>Settings</b> (iPhone) or the <b>three dots</b> (Android), then ' +
      '<b>Linked devices</b>, then <b>Link a device</b>.</li>' +
      '<li>Point the phone at this code.</li></ol>' +
      `<img src="${dataUrl}" alt="WhatsApp QR code" width="320" height="320">` +
      '<p>The code changes every few seconds; this page refreshes by itself.</p>'
  } else {
    body = '<h1>Waiting</h1><p>Connecting to WhatsApp... ' +
      `${escapeHtml(status.lastError ?? '')}</p><p>This page refreshes by itself.</p>`
  }
  return '<!doctype html><html><head><meta charset="utf-8">' +
    '<meta http-equiv="refresh" content="5"><title>Chulo WhatsApp link</title>' +
    '<style>body{font-family:system-ui,sans-serif;max-width:32rem;margin:2rem auto;' +
    'padding:0 1rem;line-height:1.5}img{image-rendering:pixelated;border:8px solid #fff}' +
    '</style></head><body>' + body + '</body></html>'
}

async function loadImage(body, config, fetchImpl) {
  if (typeof body.url === 'string' && body.url) {
    const url = body.url.startsWith('/') ? config.chuloUrl + body.url : body.url
    if (!/^https?:\/\//.test(url)) throw Object.assign(new Error('bad url'), { status: 400 })
    const resp = await fetchImpl(url, { signal: AbortSignal.timeout(15_000) })
    if (!resp.ok) throw Object.assign(new Error(`image HTTP ${resp.status}`), { status: 502 })
    const buf = Buffer.from(await resp.arrayBuffer())
    if (buf.length > MAX_IMAGE) throw Object.assign(new Error('image too large'), { status: 413 })
    return buf
  }
  if (typeof body.path === 'string' && body.path) {
    if (!IMAGE_EXT.has(extname(body.path).toLowerCase())) {
      throw Object.assign(new Error('not an image file'), { status: 400 })
    }
    let real
    try {
      real = await realpath(body.path.startsWith('/') ? body.path : `${config.filesRoot}/${body.path}`)
    } catch {
      throw Object.assign(new Error('image file not found'), { status: 404 })
    }
    const root = await realpath(config.filesRoot)
    if (real !== root && !real.startsWith(root + sep)) {
      throw Object.assign(new Error('path outside the Chulo folder'), { status: 403 })
    }
    const buf = await readFile(real)
    if (buf.length > MAX_IMAGE) throw Object.assign(new Error('image too large'), { status: 413 })
    return buf
  }
  throw Object.assign(new Error('url or path is required'), { status: 400 })
}

/**
 * transport: {
 *   status(): {connected, me, qr, lastError},
 *   sendText(jid, text) -> Promise<messageId>,
 *   sendImage(jid, buffer, caption) -> Promise<messageId>,
 *   sendPoll(jid, name, options [{name, id}]) -> Promise<messageId>,
 *   typing(jid, on) -> Promise<void>,
 *   logout() -> Promise<void>,
 * }
 */
export function createBridgeServer({ config, transport, qrToDataUrl, log = console,
  fetchImpl = fetch, random = Math.random }) {
  const limiter = new ChatRateLimiter(config.perChatPerMinute)
  const queue = new KeyedQueue()

  async function deliver(jid, work) {
    return queue.run(jid, async () => {
      if (!limiter.take(jid)) {
        throw Object.assign(new Error('too many messages to this chat; slow down'), { status: 429 })
      }
      const pause = humanDelayMs(config.minDelayMs, config.maxDelayMs, random)
      try {
        await transport.typing(jid, true)
      } catch (err) {
        log.debug?.({ err: String(err) }, 'typing indicator failed')
      }
      if (pause > 0) await sleep(pause)
      try {
        return await work()
      } finally {
        transport.typing(jid, false).catch(() => {})
      }
    })
  }

  async function handle(req, res) {
    const url = new URL(req.url, 'http://127.0.0.1')
    if (req.method === 'GET' && url.pathname === '/health') {
      const s = transport.status()
      return send(res, 200, { connected: Boolean(s.connected), me: s.me ?? null })
    }
    if (req.method === 'GET' && url.pathname === '/qr') {
      const s = transport.status()
      const dataUrl = !s.connected && s.qr ? await qrToDataUrl(s.qr) : null
      return send(res, 200, qrPage(s, dataUrl), 'text/html; charset=utf-8')
    }
    // for the kitchen board's WhatsApp page (the app proxies these; the bridge stays local)
    if ((req.method === 'GET' && url.pathname === '/status') ||
        (req.method === 'POST' && url.pathname === '/logout')) {
      if (!tokenMatches(config.token, req.headers['x-bridge-token'])) {
        return send(res, 403, { ok: false, error: 'bad or missing X-Bridge-Token' })
      }
      if (url.pathname === '/logout') {
        await transport.logout()
        return send(res, 200, { ok: true })
      }
      const s = transport.status()
      const qr = !s.connected && s.qr ? await qrToDataUrl(s.qr) : null
      return send(res, 200, { connected: Boolean(s.connected), me: s.me ?? null, qr,
        lastError: s.lastError ?? null })
    }
    if (req.method === 'POST' && SEND_PATHS.has(url.pathname)) {
      if (!tokenMatches(config.token, req.headers['x-bridge-token'])) {
        return send(res, 403, { ok: false, error: 'bad or missing X-Bridge-Token' })
      }
      const body = await readJson(req)
      const jid = toJid(body.to)
      if (!jid) return send(res, 400, { ok: false, error: 'to must be a phone number or a person JID' })
      if (!transport.status().connected) {
        return send(res, 503, { ok: false, error: 'WhatsApp is not linked; open /qr' })
      }
      let id
      if (url.pathname === '/send') {
        const text = typeof body.text === 'string' ? body.text.slice(0, 4096) : ''
        if (!text.trim()) return send(res, 400, { ok: false, error: 'text is required' })
        id = await deliver(jid, () => transport.sendText(jid, text))
      } else if (url.pathname === '/send-poll') {
        const poll = parsePollBody(body)
        id = await deliver(jid, () => transport.sendPoll(jid, poll.name, poll.options))
      } else {
        const image = await loadImage(body, config, fetchImpl)
        const caption = typeof body.caption === 'string' ? body.caption.slice(0, 1024) : undefined
        id = await deliver(jid, () => transport.sendImage(jid, image, caption))
      }
      return send(res, 200, { ok: true, id: id ?? null })
    }
    return send(res, 404, { ok: false, error: 'not found' })
  }

  return createServer((req, res) => {
    handle(req, res).catch((err) => {
      const status = err.status ?? 500
      if (status >= 500) log.warn?.({ err: String(err) }, 'bridge request failed')
      if (!res.headersSent) send(res, status, { ok: false, error: err.message ?? 'error' })
      else res.end()
    })
  })
}
