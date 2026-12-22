import assert from 'node:assert/strict'
import { mkdtempSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { test } from 'node:test'

import { loadConfig, parseDotenv } from '../lib/config.js'

test('dotenv parsing handles comments and quotes', () => {
  assert.deepEqual(parseDotenv('# c\nA=1\nB="two words"\nC=x # note\nexport D=4\n'),
    { A: '1', B: 'two words', C: 'x', D: '4' })
})

test('config reads .env and lets the environment win', () => {
  const root = mkdtempSync(join(tmpdir(), 'bridge-'))
  writeFileSync(join(root, '.env'), 'BRIDGE_TOKEN=abc\nBRIDGE_PORT=3999\nAPP_PORT=8100\n')
  const cfg = loadConfig({ BRIDGE_PORT: '4000' }, root)
  assert.equal(cfg.token, 'abc')
  assert.equal(cfg.port, 4000)
  assert.equal(cfg.host, '127.0.0.1')
  assert.equal(cfg.chuloUrl, 'http://127.0.0.1:8100')
  assert.equal(cfg.authDir, join(root, 'data', 'wa-auth'))
  assert.equal(cfg.pollFile, join(root, 'data', 'wa-polls.json'))
  assert.equal(cfg.pollTtlMs, 24 * 60 * 60 * 1000)
})
