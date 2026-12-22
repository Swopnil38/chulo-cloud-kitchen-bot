// Chulo WhatsApp web bridge: links a WhatsApp number as a linked device (like WhatsApp Web)
// with Baileys, forwards customer messages to Chulo and sends Chulo's replies.
// UNOFFICIAL and against WhatsApp's terms: read docs/WHATSAPP_WEB_BRIDGE.md first.
import { randomBytes } from 'node:crypto'
import { mkdir, rm } from 'node:fs/promises'

import makeWASocket, {
  Browsers,
  DisconnectReason,
  fetchLatestBaileysVersion,
  useMultiFileAuthState,
} from '@whiskeysockets/baileys'
import pino from 'pino'
import QRCode from 'qrcode'
import qrcodeTerminal from 'qrcode-terminal'

import { loadConfig } from './lib/config.js'
import { toInbound } from './lib/filter.js'
import { sleep } from './lib/limits.js'
import { PollStore, voteToInbound } from './lib/polls.js'
import { createBridgeServer } from './lib/server.js'

const major = Number.parseInt(process.versions.node.split('.')[0], 10)
if (major < 20) {
  console.error(`Node.js 20 or newer is needed (this is ${process.version}). See docs/WHATSAPP_WEB_BRIDGE.md.`)
  process.exit(1)
}

const config = loadConfig()
const log = pino({ level: config.logLevel })
if (!config.token) {
  log.error('BRIDGE_TOKEN is not set in .env; run the setup script or add one (any long random text)')
  process.exit(1)
}

const polls = new PollStore({ file: config.pollFile, ttlMs: config.pollTtlMs, log }).load()
const state = { connected: false, me: null, qr: null, lastError: null }
let sock = null
let attempts = 0
let stopping = false
let reconnectTimer = null

const transport = {
  status: () => ({ ...state }),
  async sendText(jid, text) {
    const sent = await sock.sendMessage(jid, { text })
    return sent?.key?.id ?? null
  },
  async sendImage(jid, image, caption) {
    const sent = await sock.sendMessage(jid, caption ? { image, caption } : { image })
    return sent?.key?.id ?? null
  },
  async sendPoll(jid, name, options) {
    // our own secret, so the poll store can hand it back to Baileys to decrypt votes
    const secret = randomBytes(32)
    const sent = await sock.sendMessage(jid, {
      poll: { name, values: options.map((o) => o.name), selectableCount: 1, messageSecret: secret },
    })
    const id = sent?.key?.id ?? null
    if (id) polls.add(id, { jid, name, options, secret: secret.toString('base64') })
    return id
  },
  async typing(jid, on) {
    if (!sock || !state.connected) return
    await sock.sendPresenceUpdate(on ? 'composing' : 'paused', jid)
  },
  // unlink this device: WhatsApp removes it from Linked devices, the close handler clears the
  // saved link and a fresh QR appears for the next link
  async logout() {
    if (sock && state.connected) {
      await sock.logout()
      return
    }
    // not linked (or the socket is down): forget any saved link and start over with a new QR
    state.connected = false
    state.me = null
    await rm(config.authDir, { recursive: true, force: true })
    scheduleReconnect(500)
  },
}

async function forward(payload, key) {
  const url = `${config.chuloUrl}/internal/whatsapp-web/inbound`
  for (let attempt = 1; attempt <= 4; attempt++) {
    try {
      const resp = await fetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-Bridge-Token': config.token },
        body: JSON.stringify(payload),
        signal: AbortSignal.timeout(10_000),
      })
      if (resp.ok) {
        if (key && config.markRead && sock) sock.readMessages([key]).catch(() => {})
        return
      }
      if (resp.status === 403 || resp.status === 404) {
        log.error({ status: resp.status }, 'Chulo refused the message: check BRIDGE_TOKEN, ' +
          'WHATSAPP_ENABLED=true and WHATSAPP_PROVIDER=web_bridge in .env, then restart the bot')
        return
      }
      log.warn({ status: resp.status, attempt }, 'Chulo did not accept the message; retrying')
    } catch (err) {
      log.warn({ err: String(err), attempt }, 'Chulo is not reachable; retrying')
    }
    await sleep(1000 * 2 ** attempt)
  }
  log.error({ id: payload.message_id }, 'message not delivered to Chulo')
}

function scheduleReconnect(delayMs) {
  clearTimeout(reconnectTimer)
  reconnectTimer = setTimeout(() => connect().catch(onConnectError), delayMs)
}

function onConnectError(err) {
  state.lastError = String(err)
  attempts += 1
  const delay = Math.min(60_000, 1000 * 2 ** attempts) + Math.floor(Math.random() * 1000)
  log.warn({ err: String(err), delay }, 'could not connect; retrying')
  scheduleReconnect(delay)
}

async function connect() {
  await mkdir(config.authDir, { recursive: true, mode: 0o700 })
  const { state: auth, saveCreds } = await useMultiFileAuthState(config.authDir)
  let version
  try {
    ({ version } = await fetchLatestBaileysVersion())
  } catch {
    version = undefined // fall back to the version bundled with Baileys
  }
  sock = makeWASocket({
    auth,
    version,
    logger: log.child({ module: 'baileys' }, { level: 'warn' }),
    browser: Browsers.macOS('Chrome'),
    markOnlineOnConnect: false,
    syncFullHistory: false,
    // poll votes are encrypted with the poll's secret; Baileys keeps the secrets of messages it
    // sent, and this hook gives it ours from the poll store as a fallback (e.g. after a relink)
    getMessage: async (key) => polls.messageFor(key?.id),
  })
  const current = sock
  current.ev.on('creds.update', saveCreds)

  current.ev.on('connection.update', async (update) => {
    if (current !== sock) return
    const { connection, lastDisconnect, qr } = update
    if (qr) {
      state.qr = qr
      console.log('\nScan this QR in WhatsApp > Linked devices > Link a device ' +
        `(or open http://${config.host}:${config.port}/qr):\n`)
      qrcodeTerminal.generate(qr, { small: true })
    }
    if (connection === 'open') {
      attempts = 0
      state.connected = true
      state.qr = null
      state.lastError = null
      state.me = (current.user?.id ?? '').replace(/[:@].*$/, '') || null
      log.info({ me: state.me }, 'WhatsApp linked and connected')
    }
    if (connection === 'close') {
      state.connected = false
      if (stopping) return
      const code = lastDisconnect?.error?.output?.statusCode
      state.lastError = `disconnected (${code ?? 'unknown'})`
      if (code === DisconnectReason.loggedOut) {
        log.warn('WhatsApp logged this device out; clearing the link. Scan the new QR to link again.')
        state.me = null
        await rm(config.authDir, { recursive: true, force: true })
        scheduleReconnect(1000)
      } else if (code === DisconnectReason.connectionReplaced) {
        log.error('Another bridge or WhatsApp Web session took over this link. ' +
          'Stop the other one, then restart this bridge.')
      } else if (code === DisconnectReason.restartRequired) {
        scheduleReconnect(0)
      } else {
        attempts += 1
        const delay = Math.min(60_000, 1000 * 2 ** attempts) + Math.floor(Math.random() * 1000)
        log.warn({ code, delay }, 'connection closed; reconnecting')
        scheduleReconnect(delay)
      }
    }
  })

  current.ev.on('messages.upsert', ({ messages, type }) => {
    for (const msg of messages ?? []) {
      let payload
      try {
        payload = toInbound(msg, type)
      } catch (err) {
        log.warn({ err: String(err) }, 'could not read an incoming message')
        continue
      }
      if (payload) forward(payload, msg.key)
    }
  })

  // a customer tapped an option of one of our polls: Baileys has decrypted the vote
  current.ev.on('messages.update', (updates) => {
    for (const { key, update } of updates ?? []) {
      if (!update?.pollUpdates?.length) continue
      const record = polls.get(key?.id)
      if (!record) {
        log.debug({ id: key?.id }, 'vote on an unknown or expired poll ignored')
        continue
      }
      for (const pollUpdate of update.pollUpdates) {
        const payload = voteToInbound(key.id, record, pollUpdate)
        if (payload) forward(payload, null)
      }
    }
  })
}

const server = createBridgeServer({
  config,
  transport,
  log,
  qrToDataUrl: (qr) => QRCode.toDataURL(qr, { margin: 1, width: 320 }),
})
server.listen(config.port, config.host, () => {
  log.info(`bridge listening on http://${config.host}:${config.port} ` +
    `(QR page: http://${config.host}:${config.port}/qr), forwarding to ${config.chuloUrl}`)
})
server.on('error', (err) => {
  log.error({ err: String(err) }, `cannot listen on port ${config.port}; is another bridge running?`)
  process.exit(1)
})

connect().catch(onConnectError)

for (const signal of ['SIGINT', 'SIGTERM']) {
  process.on(signal, () => {
    stopping = true
    clearTimeout(reconnectTimer)
    polls.flush()
    try {
      sock?.end(undefined)
    } catch {
      // already closed
    }
    server.close(() => process.exit(0))
    setTimeout(() => process.exit(0), 2000).unref()
  })
}
