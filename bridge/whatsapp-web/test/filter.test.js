import assert from 'node:assert/strict'
import { test } from 'node:test'

import { contentOf, isPersonalChat, phoneOf, toInbound, toJid } from '../lib/filter.js'

const PN = '9779800000001@s.whatsapp.net'

function msg(message, key = {}, extra = {}) {
  return {
    key: { remoteJid: PN, fromMe: false, id: 'ABC123', ...key },
    message,
    pushName: 'Sita',
    messageTimestamp: 1766400000,
    ...extra,
  }
}

test('plain text from a person is forwarded', () => {
  const out = toInbound(msg({ conversation: 'hi' }))
  assert.deepEqual(out, {
    message_id: 'ABC123', from: PN, phone: '9779800000001', name: 'Sita',
    text: 'hi', timestamp: 1766400000, type: 'text',
  })
})

test('extended text, ephemeral and edited wrappers are unwrapped', () => {
  assert.equal(toInbound(msg({ extendedTextMessage: { text: '2' } })).text, '2')
  assert.equal(toInbound(msg({ ephemeralMessage: { message: { conversation: 'menu' } } })).text, 'menu')
  assert.equal(contentOf({ viewOnceMessageV2: { message: { conversation: 'x' } } }).text, 'x')
})

test('own messages, groups, status, broadcasts and newsletters are ignored', () => {
  assert.equal(toInbound(msg({ conversation: 'hi' }, { fromMe: true })), null)
  assert.equal(toInbound(msg({ conversation: 'hi' }, { remoteJid: '1203630@g.us' })), null)
  assert.equal(toInbound(msg({ conversation: 'hi' }, { remoteJid: 'status@broadcast' })), null)
  assert.equal(toInbound(msg({ conversation: 'hi' }, { remoteJid: '12345@broadcast' })), null)
  assert.equal(toInbound(msg({ conversation: 'hi' }, { remoteJid: '1203@newsletter' })), null)
})

test('reactions, protocol messages, stubs and history sync are ignored', () => {
  assert.equal(toInbound(msg({ reactionMessage: { text: '👍' } })), null)
  assert.equal(toInbound(msg({ protocolMessage: { type: 0 } })), null)
  assert.equal(toInbound(msg({ senderKeyDistributionMessage: {}, messageContextInfo: {} })), null)
  assert.equal(toInbound(msg(null)), null)
  assert.equal(toInbound(msg({ conversation: 'hi' }, {}, { messageStubType: 1 })), null)
  assert.equal(toInbound(msg({ conversation: 'hi' }), 'append'), null)
})

test('images and voice notes go on as unsupported', () => {
  const img = toInbound(msg({ imageMessage: { caption: 'look' } }))
  assert.equal(img.type, 'unsupported')
  assert.equal(img.media, 'image')
  assert.equal(img.text, '')
  assert.equal(toInbound(msg({ audioMessage: { ptt: true } })).media, 'audio')
})

test('LID chats use the alternate phone JID when WhatsApp gives one', () => {
  const out = toInbound(msg({ conversation: 'hi' },
    { remoteJid: '123456789012345@lid', remoteJidAlt: PN }))
  assert.equal(out.from, '123456789012345@lid')
  assert.equal(out.phone, '9779800000001')
  const hidden = toInbound(msg({ conversation: 'hi' }, { remoteJid: '123456789012345@lid' }))
  assert.equal(hidden.phone, null)
})

test('long timestamps are converted', () => {
  const out = toInbound(msg({ conversation: 'hi' }, {}, { messageTimestamp: { toNumber: () => 42 } }))
  assert.equal(out.timestamp, 42)
})

test('jid helpers', () => {
  assert.equal(isPersonalChat(PN), true)
  assert.equal(isPersonalChat('9779800000001:3@s.whatsapp.net'), true)
  assert.equal(isPersonalChat('x@g.us'), false)
  assert.equal(phoneOf('9779800000001:3@s.whatsapp.net'), '9779800000001')
  assert.equal(toJid('9779800000001'), PN)
  assert.equal(toJid('123@lid'), '123@lid')
  assert.equal(toJid('1203630@g.us'), null)
  assert.equal(toJid('status@broadcast'), null)
  assert.equal(toJid('+977 98'), null)
})
