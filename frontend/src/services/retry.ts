import axios, { type AxiosError, type AxiosRequestConfig, type AxiosInstance, type InternalAxiosRequestConfig } from "axios"

/**
 * Two private flags carried on a request's own config.
 *
 * Declared on axios's type rather than cast in at each call site, so
 * the compiler checks them like any other option and nothing needs an
 * `as`.
 */
declare module "axios" {
  // eslint-disable-next-line @typescript-eslint/no-unused-vars
  export interface AxiosRequestConfig {
    /** Send exactly once; see noRetry(). */
    __noRetry?: boolean
    /** The shared wake probe, which must not wait on itself. */
    __isWakeProbe?: boolean
  }
}

/**
 * Retry transient API failures instead of showing the reader a dead end.
 *
 * The case this was written for: the backend sits behind Cloudflare, and
 * when Cloudflare decides to challenge traffic to the host it answers
 * every request with a 429 whose body is a challenge page. That page
 * carries no `Access-Control-Allow-Origin` header, so the browser throws
 * the response away before any status is readable -- from JavaScript it
 * is indistinguishable from the server being unplugged. Observed to last
 * a few minutes and then clear on its own, with nothing to fix at either
 * end. A single attempt turns a passing blip into a failed login; a few
 * spaced-out attempts ride straight over it.
 *
 * The same policy covers the other transient case, a Render free
 * instance waking from sleep, which answers 502/503 while it starts.
 */

/** Attempts in total, counting the first. */
export const MAX_ATTEMPTS = 4
const BASE_DELAY_MS = 900
const MAX_DELAY_MS = 8000

/**
 * Give up this long after the first attempt, however many are left.
 *
 * Attempts are cheap in the case this exists for -- a Cloudflare
 * challenge answers in well under a second, so four of them and their
 * backoff come to a few seconds. They are not cheap against a server
 * that accepts a connection and then says nothing: there each attempt
 * costs the full 90 s request timeout, and four of them would leave
 * someone watching a spinner for six minutes. This bounds that.
 */
const MAX_TOTAL_MS = 120_000

/** Statuses worth another attempt, as opposed to an actual answer. */
const RETRYABLE_STATUS = new Set([429, 502, 503, 504])

/**
 * Backoff for 429, which needs to be far longer than for anything else.
 *
 * A 429 is a rate limiter saying "too many requests". Retrying it a
 * second later is not waiting - it is another request inside the same
 * window, which on a counting limiter keeps the window open. Observed
 * on the deployed backend: a sleeping free instance answers
 * `x-render-routing: hibernate-rate-limited` in about 70ms, and
 * repeated attempts keep getting it.
 *
 * So a 429 waits in tens of seconds, not hundreds of milliseconds.
 * Three attempts at these intervals still fit inside MAX_TOTAL_MS.
 */
const RATE_LIMIT_BACKOFF_MS = [8000, 25000, 55000]

/**
 * Requests that may be repeated when the outcome is unknown.
 *
 * A failure with no response is ambiguous: the request may never have
 * arrived, or it may have been handled and the answer lost. Repeating is
 * only safe where a second identical call cannot do damage.
 *
 *   - login: returns a token, changes nothing.
 *   - pipeline stages: each writes its own column outright, so running
 *     one twice leaves exactly the state running it once does.
 *
 * Registration is deliberately absent. It creates a user, and a repeat
 * of a call that did arrive would answer "email already registered",
 * which reads as a failure to someone whose account was in fact made.
 */
const REPEATABLE_ON_UNKNOWN = ["/api/auth/login", "/api/pipeline/"]

export interface RetryNotice {
  /** 2 for the first retry, up to MAX_ATTEMPTS. */
  attempt: number
  max: number
  /** How long until that attempt goes out. */
  delayMs: number
}

type Listener = (notice: RetryNotice | null) => void
const listeners = new Set<Listener>()

/**
 * Watch retry activity, so the interface can say "reconnecting" rather
 * than leaving a spinner with no explanation. Fires with a notice before
 * each retry and with null once a request finally settles.
 *
 * One notice for the whole client, not one per request: with several
 * requests in flight the last one to settle clears the notice, so a
 * retry still running elsewhere can stop being mentioned. That is
 * tolerable where this is used -- the auth pages, which have at most
 * the wake probe and one submission going at once -- and keeping a
 * per-request registry would cost more than the precision is worth.
 */
export function onRetry(listener: Listener): () => void {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

function announce(notice: RetryNotice | null) {
  listeners.forEach((l) => l(notice))
}

function backoffMs(attempt: number, status?: number): number {
  if (status === 429) {
    const i = Math.min(attempt - 1, RATE_LIMIT_BACKOFF_MS.length - 1)
    const base = RATE_LIMIT_BACKOFF_MS[i]
    return base / 2 + Math.random() * (base / 2)
  }
  const ceiling = Math.min(BASE_DELAY_MS * 2 ** (attempt - 1), MAX_DELAY_MS)
  // Half fixed, half random: spaced out, but two tabs waking together do
  // not land on the edge in the same millisecond and get challenged as a
  // burst, which is the very thing being waited out.
  return ceiling / 2 + Math.random() * (ceiling / 2)
}

function isRetryable(err: AxiosError): boolean {
  if (err.code === "ERR_CANCELED") return false
  // An explicit opt-out, for a request whose whole point is to be one
  // cheap attempt. See `noRetry` below.
  if ((err.config as Tracked | undefined)?.__noRetry) return false

  const worthRetrying = err.response
    ? RETRYABLE_STATUS.has(err.response.status)
    : true // no readable answer at all
  if (!worthRetrying) return false

  // Reading a status does NOT establish that the request went
  // unhandled. A 502/503/504 is typically produced by something in
  // front of the application, which cannot say whether the application
  // already did the work before the answer was lost on the way back.
  // So the repeatability rule applies to every failure, readable or
  // not, and only the method and path decide.
  const method = (err.config?.method ?? "get").toLowerCase()
  if (method === "get" || method === "head") return true
  const url = err.config?.url ?? ""
  return REPEATABLE_ON_UNKNOWN.some((path) => url.includes(path))
}

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))

type Tracked = InternalAxiosRequestConfig & {
  __attempt?: number
  __firstAt?: number
}

/**
 * Mark a request as send-once.
 *
 * For the backend wake probe. Retrying it is worse than useless: each
 * attempt is another request against a limiter that is already
 * refusing, and the probe is best-effort anyway -- whatever it does
 * not achieve, the user's own request will. One page load was firing
 * up to eight wake attempts in a few seconds between the probe and the
 * sign-in; this makes it at most one plus the sign-in's own.
 */
export function noRetry(config: AxiosRequestConfig = {}): AxiosRequestConfig {
  return { ...config, __noRetry: true }
}

/** Attach the retry policy to an axios instance. */
export function installRetry(instance: AxiosInstance): void {
  // Stamp the clock as the request goes out, not when it first fails.
  // Started on failure, the deadline excludes the attempt that just
  // consumed the full 90s request timeout, so a stalled server could
  // run three attempts -- about 270s -- before a 120s budget noticed.
  instance.interceptors.request.use((config) => {
    const tracked = config as Tracked
    if (tracked.__firstAt === undefined) tracked.__firstAt = Date.now()
    return tracked
  })

  instance.interceptors.response.use(
    (response) => {
      announce(null)
      return response
    },
    async (error: unknown) => {
      if (!axios.isAxiosError(error) || !error.config) {
        announce(null)
        return Promise.reject(error)
      }

      const config = error.config as Tracked
      const attempt = config.__attempt ?? 1
      const firstAt = config.__firstAt ?? Date.now()  // set above, on the way out
      const elapsed = Date.now() - firstAt

      if (attempt >= MAX_ATTEMPTS || elapsed >= MAX_TOTAL_MS || !isRetryable(error)) {
        announce(null)
        return Promise.reject(error)
      }

      const next = attempt + 1
      const delay = backoffMs(attempt, error.response?.status)
      announce({ attempt: next, max: MAX_ATTEMPTS, delayMs: Math.round(delay) })
      await sleep(delay)

      config.__attempt = next
      config.__firstAt = firstAt
      return instance.request(config)
    }
  )
}
