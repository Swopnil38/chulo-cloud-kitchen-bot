import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { existsSync, mkdtempSync, readFileSync, statSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { test } from 'node:test'

import { PollStore, chosenIndex, optionHash, parsePollBody, voteToInbound } from '../lib/polls.js'

const sha = (s) => createHash('sha256').update(s).digest()
const record = {
  jid: '9779800000001@s.whatsapp.net',
  name: 'Choose a category:',
  options: [{ name: '1. Momo', id: 'CAT:momo' }, { name: '2. Drinks', id: 'CAT:drinks' },
    { name: '0. Back', id: null }],
  secret: Buffer.alloc(32, 7).toString('base64'),
}
const vote = (names, extra = {}) => ({
  pollUpdateMessageKey: { id: 'VOTE1', remoteJid: record.jid, fromMe: false, ...extra },
  vote: { selectedOptions: names.map(sha) },
  senderTimestampMs: 1766400000000,
})

test('option hash is the hex SHA-256 of the option name', () => {
  assert.equal(optionHash('1. Momo'), sha('1. Momo').toString('hex'))
})

test('a vote maps back to the chosen option', () => {
  assert.equal(chosenIndex(record, { selectedOptions: [sha('2. Drinks')] }), 1)
  assert.equal(chosenIndex(record, { selectedOptions: [new Uint8Array(sha('0. Back'))] }), 2)
  assert.equal(chosenIndex(record, { selectedOptions: [] }), -1)       // vote withdrawn
  assert.equal(chosenIndex(record, { selectedOptions: [sha('nope')] }), -1)
})

test('vote -> Chulo inbound JSON with number and payload', () => {
  assert.deepEqual(voteToInbound('POLL1', record, vote(['2. Drinks'])), {
    message_id: 'poll.VOTE1',
    from: record.jid,
    phone: '9779800000001',
    name: null,
    text: '2',
    payload: 'CAT:drinks',
    option: '2. Drinks',
    poll_id: 'POLL1',
    timestamp: 1766400000,
    type: 'poll_vote',
  })
  const back = voteToInbound('POLL1', record, vote(['0. Back']))
  assert.equal(back.text, '3')
  assert.equal(back.payload, null)
})

test('own votes, withdrawn votes and unknown polls are ignored', () => {
  assert.equal(voteToInbound('POLL1', record, vote(['1. Momo'], { fromMe: true })), null)
  assert.equal(voteToInbound('POLL1', record, vote([])), null)
  assert.equal(voteToInbound('POLL1', null, vote(['1. Momo'])), null)
})

test('LID chats take the phone number from the vote key when known', () => {
  const lid = { ...record, jid: '123456789@lid' }
  const v = voteToInbound('P', lid, vote(['1. Momo'], { remoteJidAlt: '9779800000002@s.whatsapp.net' }))
  assert.equal(v.from, '123456789@lid')
  assert.equal(v.phone, '9779800000002')
})

test('poll body validation', () => {
  assert.deepEqual(parsePollBody({ name: ' Q ', options: ['a', { name: 'b', id: 'X:1' }] }),
    { name: 'Q', options: [{ name: 'a', id: null }, { name: 'b', id: 'X:1' }] })
  assert.throws(() => parsePollBody({ name: 'Q', options: ['a', { name: 'b', id: 'é' }] }), /ASCII/)
  assert.throws(() => parsePollBody({ name: 'Q', options: 'a,b' }), /list/)
  assert.equal(parsePollBody({ name: 'Q', options: ['x'.repeat(150), 'b'] }).options[0].name.length, 100)
})

test('store persists across restarts and forgets old polls', () => {
  const dir = mkdtempSync(join(tmpdir(), 'polls-'))
  const file = join(dir, 'data', 'wa-polls.json')
  let now = 1_000_000
  const a = new PollStore({ file, ttlMs: 1000, now: () => now, log: {} })
  a.add('POLL1', record)
  a.flush()
  assert.ok(existsSync(file))
  assert.equal(statSync(file).mode & 0o777, 0o600)
  const b = new PollStore({ file, ttlMs: 1000, now: () => now, log: {} }).load()
  assert.equal(b.get('POLL1').name, record.name)
  const msg = b.messageFor('POLL1')
  assert.equal(msg.messageContextInfo.messageSecret.length, 32)
  assert.deepEqual(msg.pollCreationMessageV3.options.map((o) => o.optionName),
    ['1. Momo', '2. Drinks', '0. Back'])
  now += 1001
  assert.equal(b.get('POLL1'), null)
  assert.equal(b.messageFor('POLL1'), undefined)
  const c = new PollStore({ file, ttlMs: 1000, now: () => now, log: {} }).load()
  assert.equal(c.size, 0)
})

test('store keeps at most max polls and survives a broken file', () => {
  const dir = mkdtempSync(join(tmpdir(), 'polls-'))
  const file = join(dir, 'wa-polls.json')
  const s = new PollStore({ file, max: 2, log: {} })
  s.add('A', record)
  s.add('B', record)
  s.add('C', record)
  assert.equal(s.get('A'), null)
  assert.ok(s.get('C'))
  s.flush()
  assert.equal(Object.keys(JSON.parse(readFileSync(file, 'utf8')).polls).length, 2)
  writeFileSync(file, '{not json')
  assert.equal(new PollStore({ file, log: {} }).load().size, 0)
})
