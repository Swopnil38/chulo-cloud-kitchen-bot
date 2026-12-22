// Decide which WhatsApp messages go to Chulo, and in what shape. No Baileys import here,
// so the rules can be tested with plain `node --test`.

const WRAPPERS = [
  'ephemeralMessage',
  'viewOnceMessage',
  'viewOnceMessageV2',
  'viewOnceMessageV2Extension',
  'documentWithCaptionMessage',
  'editedMessage',
]

// keys that carry no customer content (receipts, keys, reactions, polls, edits...)
const IGNORED = new Set([
  'protocolMessage',
  'senderKeyDistributionMessage',
  'messageContextInfo',
  'reactionMessage',
  'pollUpdateMessage',
  'keepInChatMessage',
  'pinInChatMessage',
  'encReactionMessage',
  'encEventResponseMessage',
  'callLogMesssage',
  'bcallMessage',
  'deviceSentMessage',
  'peerDataOperationRequestMessage',
  'peerDataOperationRequestResponseMessage',
  'appStateSyncKeyShareMessage',
  'appStateSyncKeyRequestMessage',
  'initialSecurityNotificationSettingSync',
  'appStateFatalExceptionNotification',
])

const MEDIA = {
  imageMessage: 'image',
  audioMessage: 'audio',
  videoMessage: 'video',
  documentMessage: 'document',
  stickerMessage: 'sticker',
  locationMessage: 'location',
  liveLocationMessage: 'location',
  contactMessage: 'contact',
  contactsArrayMessage: 'contact',
  ptvMessage: 'video',
}

/** Only one-to-one chats with a person: phone-number or LID addressing. */
export function isPersonalChat(jid) {
  if (typeof jid !== 'string') return false
  return /^\d+(:\d+)?@(s\.whatsapp\.net|lid)$/.test(jid)
}

/** Digits of a phone-number JID ("9779800000001@s.whatsapp.net" -> "9779800000001"). */
export function phoneOf(jid) {
  if (typeof jid !== 'string') return null
  const m = jid.match(/^(\d{6,15})(:\d+)?@s\.whatsapp\.net$/)
  return m ? m[1] : null
}

/** Remove view-once / ephemeral / edit wrappers. */
export function unwrap(message) {
  let m = message
  for (let i = 0; i < 5 && m && typeof m === 'object'; i++) {
    const key = WRAPPERS.find((k) => m[k]?.message)
    if (!key) break
    m = m[key].message
  }
  return m && typeof m === 'object' ? m : null
}

function toSeconds(ts) {
  if (ts == null) return Math.floor(Date.now() / 1000)
  if (typeof ts === 'number') return ts
  if (typeof ts === 'object' && typeof ts.toNumber === 'function') return ts.toNumber()
  const n = Number(ts)
  return Number.isFinite(n) ? n : Math.floor(Date.now() / 1000)
}

/** Text and type of a message's content; null when it carries nothing for the bot. */
export function contentOf(message) {
  const m = unwrap(message)
  if (!m) return null
  if (typeof m.conversation === 'string' && m.conversation.trim()) {
    return { type: 'text', text: m.conversation }
  }
  if (typeof m.extendedTextMessage?.text === 'string' && m.extendedTextMessage.text.trim()) {
    return { type: 'text', text: m.extendedTextMessage.text }
  }
  const buttonText = m.buttonsResponseMessage?.selectedDisplayText ||
    m.templateButtonReplyMessage?.selectedDisplayText ||
    m.listResponseMessage?.title
  if (buttonText) return { type: 'text', text: String(buttonText) }
  const keys = Object.keys(m).filter((k) => m[k] != null)
  for (const k of keys) {
    if (MEDIA[k]) return { type: 'unsupported', media: MEDIA[k], text: '' }
  }
  const meaningful = keys.filter((k) => !IGNORED.has(k))
  if (meaningful.length === 0) return null
  return { type: 'unsupported', media: meaningful[0], text: '' }
}

/**
 * One Baileys WAMessage -> the JSON Chulo expects, or null to ignore it.
 * Ignored: own messages, groups, broadcasts/status, newsletters, reactions, protocol
 * messages and history sync. Images, voice notes and the like go on as type "unsupported".
 */
export function toInbound(msg, upsertType = 'notify') {
  if (upsertType !== 'notify') return null
  const key = msg?.key
  if (!key || key.fromMe || !key.id) return null
  const jid = key.remoteJid
  if (!isPersonalChat(jid)) return null
  if (msg.messageStubType) return null
  const content = contentOf(msg.message)
  if (!content) return null
  const phone = phoneOf(jid) ?? phoneOf(key.remoteJidAlt) ?? phoneOf(key.senderPn)
  return {
    message_id: String(key.id),
    from: jid.replace(/:\d+@/, '@'),
    phone,
    name: typeof msg.pushName === 'string' ? msg.pushName.slice(0, 80) : null,
    text: content.type === 'text' ? content.text.slice(0, 4096) : '',
    timestamp: toSeconds(msg.messageTimestamp),
    type: content.type,
    ...(content.media ? { media: content.media } : {}),
  }
}

/** Chulo's `to` (phone digits or a person JID) -> a JID to send to; null if refused. */
export function toJid(to) {
  if (typeof to !== 'string') return null
  const t = to.trim()
  if (/^\d{6,15}$/.test(t)) return `${t}@s.whatsapp.net`
  if (isPersonalChat(t)) return t.replace(/:\d+@/, '@')
  return null
}
