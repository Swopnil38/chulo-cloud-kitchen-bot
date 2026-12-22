// Settings for the bridge: environment variables first, then the repo's .env file.
import { existsSync, readFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const HERE = dirname(fileURLToPath(import.meta.url))
export const REPO_ROOT = resolve(HERE, '..', '..', '..')

/** Parse KEY=VALUE lines (comments, blank lines, optional quotes). */
export function parseDotenv(text) {
  const out = {}
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim()
    if (!line || line.startsWith('#')) continue
    const eq = line.indexOf('=')
    if (eq <= 0) continue
    const key = line.slice(0, eq).trim().replace(/^export\s+/, '')
    let value = line.slice(eq + 1).trim()
    const quoted = value.match(/^(['"])(.*)\1$/)
    if (quoted) value = quoted[2]
    else value = value.replace(/\s+#.*$/, '')
    out[key] = value
  }
  return out
}

function intOr(value, fallback) {
  const n = Number.parseInt(value ?? '', 10)
  return Number.isFinite(n) ? n : fallback
}

export function loadConfig(env = process.env, root = REPO_ROOT) {
  const envFile = resolve(root, '.env')
  const fileVars = existsSync(envFile) ? parseDotenv(readFileSync(envFile, 'utf8')) : {}
  const get = (key, fallback = '') => env[key] ?? fileVars[key] ?? fallback
  const appPort = intOr(get('APP_PORT'), 8000)
  const authDir = get('WA_AUTH_DIR', 'data/wa-auth')
  const minDelay = Math.max(0, intOr(get('BRIDGE_MIN_DELAY_MS'), 500))
  return {
    token: get('BRIDGE_TOKEN'),
    port: intOr(get('BRIDGE_PORT'), 3001),
    host: '127.0.0.1',
    chuloUrl: get('CHULO_URL', `http://127.0.0.1:${appPort}`).replace(/\/+$/, ''),
    authDir: resolve(root, authDir),
    filesRoot: resolve(root, get('BRIDGE_FILES_ROOT', '.')),
    minDelayMs: minDelay,
    maxDelayMs: Math.max(minDelay, intOr(get('BRIDGE_MAX_DELAY_MS'), 2000)),
    perChatPerMinute: intOr(get('BRIDGE_PER_CHAT_PER_MINUTE'), 20),
    markRead: get('BRIDGE_MARK_READ', 'true').toLowerCase() !== 'false',
    logLevel: get('BRIDGE_LOG_LEVEL', 'info'),
    // polls the bridge sent (options + secret), so taps on them can be read after a restart
    pollFile: resolve(root, get('BRIDGE_POLL_FILE', 'data/wa-polls.json')),
    pollTtlMs: Math.max(1, intOr(get('BRIDGE_POLL_TTL_HOURS'), 24)) * 60 * 60 * 1000,
  }
}
