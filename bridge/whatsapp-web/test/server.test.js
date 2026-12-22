import assert from 'node:assert/strict'
import { mkdtempSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { after, before, test } from 'node:test'

import { createBridgeServer, tokenMatches } from '../lib/server.js'

const TOKEN = 'secret-token'
const root = mkdtempSync(join(tmpdir(), 'bridge-files-'))
writeFileSync(join(root, 'qr.png'), Buffer.from([0x89, 0x50, 0x4e, 0x47]))
writeFileSync(join(root, 'notes.txt'), 'x')

const calls = []
const status = { connected: true, me: '9779811111111', qr: null }
const transport = {
  status: () => ({ ...status }),
  sendText: async (jid, text) => { calls.push(['text', jid, text]); return 'OUT1' },
  sendImage: async (jid, image, caption) => { calls.push(['image', jid, image.length, caption]); return 'OUT2' },
  sendPoll: async (jid, name, options) => { calls.push(['poll', jid, name, options]); return 'POLL1' },
  typing: async (jid, on) => { calls.push(['typing', jid, on]) },
  logout: async () => { calls.push(['logout']); status.connected = false; status.qr = 'QR' },
}
const fetchImpl = async (url) => {
  calls.push(['fetch', url])
  return new Response(new Uint8Array([1, 2, 3]), { status: 200 })
}
const config = {
  token: TOKEN, port: 0, host: '127.0.0.1', chuloUrl: 'http://127.0.0.1:8000',
  filesRoot: root, minDelayMs: 0, maxDelayMs: 0, perChatPerMinute: 3,
}
let server
let base

before(async () => {
  server = createBridgeServer({ config, transport, fetchImpl, log: {},
    qrToDataUrl: async () => 'data:image/png;base64,AAAA' })
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve))
  base = `http://127.0.0.1:${server.address().port}`
})
after(() => server.close())

const post = (path, body, token = TOKEN) => fetch(base + path, {
  method: 'POST',
  headers: { 'Content-Type': 'application/json', ...(token ? { 'X-Bridge-Token': token } : {}) },
  body: JSON.stringify(body),
})

test('token comparison', () => {
  assert.equal(tokenMatches('a', 'a'), true)
  assert.equal(tokenMatches('a', 'b'), false)
  assert.equal(tokenMatches('', ''), false)
  assert.equal(tokenMatches('abc', undefined), false)
})

test('health reports the link', async () => {
  const r = await fetch(base + '/health')
  assert.deepEqual(await r.json(), { connected: true, me: '9779811111111' })
})

test('send needs the token', async () => {
  assert.equal((await post('/send', { to: '9779800000001', text: 'hi' }, null)).status, 403)
  assert.equal((await post('/send', { to: '9779800000001', text: 'hi' }, 'wrong')).status, 403)
})

test('send types, then sends to the phone JID', async () => {
  calls.length = 0
  const r = await post('/send', { to: '9779800000002', text: 'hello' })
  assert.equal(r.status, 200)
  assert.deepEqual(await r.json(), { ok: true, id: 'OUT1' })
  assert.deepEqual(calls[0], ['typing', '9779800000002@s.whatsapp.net', true])
  assert.deepEqual(calls[1], ['text', '9779800000002@s.whatsapp.net', 'hello'])
})

test('groups and empty texts are refused', async () => {
  assert.equal((await post('/send', { to: '1203630@g.us', text: 'x' })).status, 400)
  assert.equal((await post('/send', { to: '9779800000001', text: ' ' })).status, 400)
})

test('per-chat rate limit answers 429', async () => {
  const to = '9779800000009'
  for (let i = 0; i < 3; i++) assert.equal((await post('/send', { to, text: `m${i}` })).status, 200)
  assert.equal((await post('/send', { to, text: 'm4' })).status, 429)
})

test('send-image fetches app paths from Chulo', async () => {
  calls.length = 0
  const r = await post('/send-image', { to: '9779800000003', url: '/pay/fonepay/qr.png', caption: 'Scan' })
  assert.equal(r.status, 200)
  assert.deepEqual(calls.find((c) => c[0] === 'fetch'), ['fetch', 'http://127.0.0.1:8000/pay/fonepay/qr.png'])
  assert.deepEqual(calls.find((c) => c[0] === 'image'), ['image', '9779800000003@s.whatsapp.net', 3, 'Scan'])
})

test('send-image reads files only inside the Chulo folder', async () => {
  assert.equal((await post('/send-image', { to: '9779800000004', path: 'qr.png' })).status, 200)
  assert.equal((await post('/send-image', { to: '9779800000004', path: 'notes.txt' })).status, 400)
  assert.equal((await post('/send-image', { to: '9779800000004', path: '/etc/hostname.png' })).status, 404)
  assert.equal((await post('/send-image', { to: '9779800000004', path: '../x.png' })).status, 404)
})

test('not linked: 503 and the QR page shows the code', async () => {
  status.connected = false
  status.qr = 'QRDATA'
  try {
    assert.equal((await post('/send', { to: '9779800000005', text: 'x' })).status, 503)
    const page = await (await fetch(base + '/qr')).text()
    assert.match(page, /Linked devices/)
    assert.match(page, /data:image\/png;base64,AAAA/)
  } finally {
    status.connected = true
    status.qr = null
  }
})

test('send-poll sends a single-choice poll with option ids', async () => {
  calls.length = 0
  const r = await post('/send-poll', {
    to: '9779800000006', name: 'Choose a category:', selectableCount: 1,
    options: [{ name: '1. Momo', id: 'CAT:momo' }, { name: '2. Drinks', id: 'CAT:drinks' }, '0. Back'],
  })
  assert.equal(r.status, 200)
  assert.deepEqual(await r.json(), { ok: true, id: 'POLL1' })
  assert.deepEqual(calls.find((c) => c[0] === 'poll'), ['poll', '9779800000006@s.whatsapp.net',
    'Choose a category:', [{ name: '1. Momo', id: 'CAT:momo' }, { name: '2. Drinks', id: 'CAT:drinks' },
      { name: '0. Back', id: null }]])
})

test('send-poll refuses bad polls', async () => {
  const to = '9779800000007'
  assert.equal((await post('/send-poll', { to, name: 'Q', options: ['a', 'b'] }, null)).status, 403)
  assert.equal((await post('/send-poll', { to, name: '', options: ['a', 'b'] })).status, 400)
  assert.equal((await post('/send-poll', { to, name: 'Q', options: ['only one'] })).status, 400)
  assert.equal((await post('/send-poll', { to, name: 'Q', options: ['a', 'a'] })).status, 400)
  assert.equal((await post('/send-poll', { to, name: 'Q', options: ['a', 'b'], selectableCount: 2 })).status, 400)
  const many = Array.from({ length: 13 }, (_, i) => `o${i}`)
  assert.equal((await post('/send-poll', { to: '9779800000008', name: 'Q', options: many })).status, 400)
})

test('unknown paths 404', async () => {
  assert.equal((await fetch(base + '/nope')).status, 404)
})

test('status and logout need the token', async () => {
  assert.equal((await fetch(base + '/status')).status, 403)
  assert.equal((await post('/logout', {}, 'wrong')).status, 403)
})

test('status reports the link; logout unlinks and a QR follows', async () => {
  const get = () => fetch(base + '/status', { headers: { 'X-Bridge-Token': TOKEN } }).then((r) => r.json())
  status.connected = true
  status.qr = null
  let s = await get()
  assert.equal(s.connected, true)
  assert.equal(s.qr, null)
  const r = await post('/logout', {})
  assert.equal(r.status, 200)
  assert.ok(calls.some((c) => c[0] === 'logout'))
  s = await get()
  assert.equal(s.connected, false)
  assert.equal(s.qr, 'data:image/png;base64,AAAA')
  status.connected = true
  status.qr = null
})
