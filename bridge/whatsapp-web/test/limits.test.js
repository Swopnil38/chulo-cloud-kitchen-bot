import assert from 'node:assert/strict'
import { test } from 'node:test'

import { ChatRateLimiter, KeyedQueue, humanDelayMs } from '../lib/limits.js'

test('per-chat limit refuses the extra message inside a minute', () => {
  let now = 0
  const limiter = new ChatRateLimiter(2, 60_000, () => now)
  assert.equal(limiter.take('a'), true)
  assert.equal(limiter.take('a'), true)
  assert.equal(limiter.take('a'), false)
  assert.equal(limiter.take('b'), true)
  now = 60_001
  assert.equal(limiter.take('a'), true)
})

test('human delay stays inside the range', () => {
  assert.equal(humanDelayMs(500, 2000, () => 0), 500)
  assert.equal(humanDelayMs(500, 2000, () => 1), 2000)
  assert.equal(humanDelayMs(0, 0), 0)
})

test('keyed queue keeps order per key', async () => {
  const q = new KeyedQueue()
  const seen = []
  const slow = q.run('a', async () => { await new Promise((r) => setTimeout(r, 20)); seen.push(1) })
  const fast = q.run('a', async () => { seen.push(2) })
  await Promise.all([slow, fast])
  assert.deepEqual(seen, [1, 2])
})
