// Per-chat send limits and a human-like pause, to keep the linked number low-key.

export class ChatRateLimiter {
  constructor(perMinute = 20, windowMs = 60_000, now = () => Date.now()) {
    this.perMinute = perMinute
    this.windowMs = windowMs
    this.now = now
    this.sent = new Map()
  }

  /** True (and counted) when this chat may get one more message now. */
  take(chat) {
    if (this.perMinute <= 0) return true
    const t = this.now()
    const recent = (this.sent.get(chat) ?? []).filter((x) => t - x < this.windowMs)
    if (recent.length >= this.perMinute) {
      this.sent.set(chat, recent)
      return false
    }
    recent.push(t)
    this.sent.set(chat, recent)
    if (this.sent.size > 5000) {
      for (const [k, v] of this.sent) if (!v.some((x) => t - x < this.windowMs)) this.sent.delete(k)
    }
    return true
  }
}

/** Random whole milliseconds in [min, max]. */
export function humanDelayMs(min, max, random = Math.random) {
  if (max <= min) return min
  return Math.round(min + random() * (max - min))
}

export const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms))

/** Run tasks for one key one after another (keeps a chat's messages in order). */
export class KeyedQueue {
  constructor() {
    this.tails = new Map()
  }

  run(key, task) {
    const prev = this.tails.get(key) ?? Promise.resolve()
    const next = prev.catch(() => {}).then(task)
    const tail = next.catch(() => {})
    this.tails.set(key, tail)
    tail.then(() => {
      if (this.tails.get(key) === tail) this.tails.delete(key)
    })
    return next
  }
}
