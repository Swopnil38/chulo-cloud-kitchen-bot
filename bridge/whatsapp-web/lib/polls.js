// WhatsApp polls as tap-to-choose menus. A QR-linked number cannot send buttons or lists, but
// every WhatsApp app shows polls. Chulo sends one poll per choice; when the customer taps an
// option, Baileys decrypts the vote (it needs the poll's 32-byte message secret) and emits
// `messages.update` with `pollUpdates`. The vote carries SHA-256 hashes of the chosen option
// names, so the bridge keeps every poll it sent (options + secret) in a small JSON file and maps
// the hash back to the option. No Baileys import here, so it can be tested with `node --test`.
import { createHash } from 'node:crypto'
import { mkdirSync, readFileSync, renameSync, writeFileSync } from 'node:fs'
import { dirname } from 'node:path'

import { phoneOf } from './filter.js'

export const MIN_OPTIONS = 2
export const MAX_OPTIONS = 12
export const MAX_NAME = 255
export const MAX_OPTION = 100
export const MAX_PAYLOAD = 64
const DAY_MS = 24 * 60 * 60 * 1000

const badRequest = (message) => Object.assign(new Error(message), { status: 400 })

/** Hex SHA-256 of an option name: what a vote's `selectedOptions` entries hold. */
export function optionHash(name) {
  return createHash('sha256').update(Buffer.from(String(name))).digest('hex')
}

/**
 * Validate a /send-poll body: {to, name, options: [string | {name, id}], selectableCount: 1}.
 * Returns {name, options: [{name, id}]} or throws an error with status 400.
 */
export function parsePollBody(body) {
  const name = typeof body.name === 'string' ? body.name.trim() : ''
  if (!name) throw badRequest('name is required')
  if (!Array.isArray(body.options)) throw badRequest('options must be a list')
  if (body.options.length < MIN_OPTIONS || body.options.length > MAX_OPTIONS) {
    throw badRequest(`a poll needs ${MIN_OPTIONS} to ${MAX_OPTIONS} options`)
  }
  if (body.selectableCount !== undefined && body.selectableCount !== 1) {
    throw badRequest('only single-choice polls (selectableCount 1) are supported')
  }
  const seen = new Set()
  const options = body.options.map((raw) => {
    const optName = typeof raw === 'string' ? raw : raw?.name
    const id = typeof raw === 'object' && raw !== null && typeof raw.id === 'string' ? raw.id : null
    if (typeof optName !== 'string' || !optName.trim()) throw badRequest('every option needs a name')
    const clean = optName.trim().slice(0, MAX_OPTION)
    if (seen.has(clean)) throw badRequest(`option names must be different ("${clean}" twice)`)
    seen.add(clean)
    if (id !== null && (id.length > MAX_PAYLOAD || !/^[\x20-\x7e]+$/.test(id))) {
      throw badRequest('option id must be 1-64 printable ASCII characters')
    }
    return { name: clean, id }
  })
  return { name: name.slice(0, MAX_NAME), options }
}

/**
 * Remembers the polls the bridge sent, so votes can be decrypted and mapped back to options.
 * Persisted to a JSON file (written atomically, mode 600) and dropped after `ttlMs`.
 */
export class PollStore {
  constructor({ file = null, ttlMs = DAY_MS, max = 5000, now = () => Date.now(), log = console } = {}) {
    this.file = file
    this.ttlMs = ttlMs
    this.max = max
    this.now = now
    this.log = log
    this.polls = new Map()
    this.saveTimer = null
  }

  /** Read the file; missing or broken files give an empty store. */
  load() {
    if (!this.file) return this
    let data
    try {
      data = JSON.parse(readFileSync(this.file, 'utf8'))
    } catch (err) {
      if (err?.code !== 'ENOENT') this.log.warn?.({ err: String(err) }, 'poll store unreadable; starting empty')
      return this
    }
    for (const [id, record] of Object.entries(data?.polls ?? {})) {
      if (isRecord(record)) this.polls.set(id, record)
    }
    this.prune()
    return this
  }

  prune() {
    const cutoff = this.now() - this.ttlMs
    for (const [id, record] of this.polls) {
      if (record.at < cutoff) this.polls.delete(id)
    }
    while (this.polls.size > this.max) {
      this.polls.delete(this.polls.keys().next().value) // oldest first (insertion order)
    }
  }

  /** record: {jid, name, options: [{name, id}], secret (base64 of 32 bytes)} */
  add(id, record) {
    if (!id) return
    this.polls.set(String(id), { ...record, at: this.now() })
    this.prune()
    this.scheduleSave()
  }

  get(id) {
    const record = this.polls.get(String(id ?? ''))
    if (!record) return null
    if (record.at < this.now() - this.ttlMs) {
      this.polls.delete(String(id))
      return null
    }
    return record
  }

  get size() {
    return this.polls.size
  }

  /**
   * The poll creation message for Baileys' `getMessage` hook: Baileys needs the poll's
   * message secret to decrypt a vote when its own secret store does not have it.
   */
  messageFor(id) {
    const record = this.get(id)
    if (!record) return undefined
    return {
      messageContextInfo: { messageSecret: Buffer.from(record.secret, 'base64') },
      pollCreationMessageV3: {
        name: record.name,
        selectableOptionsCount: 1,
        options: record.options.map((o) => ({ optionName: o.name })),
      },
    }
  }

  scheduleSave() {
    if (!this.file || this.saveTimer) return
    this.saveTimer = setTimeout(() => {
      this.saveTimer = null
      this.save()
    }, 200)
    this.saveTimer.unref?.()
  }

  save() {
    if (!this.file) return
    try {
      mkdirSync(dirname(this.file), { recursive: true, mode: 0o700 })
      const tmp = `${this.file}.tmp`
      writeFileSync(tmp, JSON.stringify({ version: 1, polls: Object.fromEntries(this.polls) }),
        { mode: 0o600 })
      renameSync(tmp, this.file)
    } catch (err) {
      this.log.warn?.({ err: String(err) }, 'could not save the poll store')
    }
  }

  flush() {
    clearTimeout(this.saveTimer)
    this.saveTimer = null
    this.save()
  }
}

function isRecord(r) {
  return r && typeof r === 'object' && typeof r.at === 'number' && typeof r.secret === 'string' &&
    typeof r.jid === 'string' && Array.isArray(r.options) &&
    r.options.every((o) => o && typeof o.name === 'string')
}

/** Index of the option a vote chose, or -1 (vote withdrawn, or a hash we do not know). */
export function chosenIndex(record, vote) {
  const selected = vote?.selectedOptions ?? []
  if (!selected.length) return -1
  const hashes = record.options.map((o) => optionHash(o.name))
  for (const raw of selected) {
    const hex = Buffer.from(raw).toString('hex')
    const index = hashes.indexOf(hex)
    if (index >= 0) return index
  }
  return -1
}

function toSeconds(ms) {
  const n = Number(ms?.toNumber ? ms.toNumber() : ms)
  return Number.isFinite(n) && n > 0 ? Math.floor(n / 1000) : Math.floor(Date.now() / 1000)
}

/**
 * One decrypted poll vote (an entry of `messages.update[].update.pollUpdates`) -> the JSON Chulo
 * expects, or null. `text` is the option's number (1-based) so it works like a typed number;
 * `payload` is the option id Chulo sent, which Chulo prefers. The customer is the chat the poll
 * was sent to (one-to-one chats only); votes by the kitchen's own phone are ignored.
 */
export function voteToInbound(pollId, record, pollUpdate) {
  const key = pollUpdate?.pollUpdateMessageKey
  if (!record || !key?.id || key.fromMe) return null
  const index = chosenIndex(record, pollUpdate.vote)
  if (index < 0) return null
  const option = record.options[index]
  return {
    message_id: `poll.${key.id}`,
    from: record.jid,
    phone: phoneOf(record.jid) ?? phoneOf(key.remoteJidAlt) ?? phoneOf(key.senderPn),
    name: null,
    text: String(index + 1),
    payload: option.id ?? null,
    option: option.name,
    poll_id: String(pollId),
    timestamp: toSeconds(pollUpdate.senderTimestampMs),
    type: 'poll_vote',
  }
}
