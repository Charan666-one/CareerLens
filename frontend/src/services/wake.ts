/**
 * Guarantees that at most one wake request is ever in flight.
 *
 * This is the difference between a sleeping backend being a slow login
 * and being a failed one.
 *
 * A Render free instance stops after about 15 minutes idle. Waking it
 * takes roughly 45 seconds, and -- the part that matters -- Render
 * *holds the request open* for that time and then answers 200. One
 * patient request therefore succeeds on its own. What does not succeed
 * is a burst: Render separately limits how often a hibernating
 * instance may be woken, answering `x-render-routing:
 * hibernate-rate-limited` with 429 in about 70ms to every request in
 * the burst. That 429 is what the login form was reporting.
 *
 * The app was generating the burst itself. The wake probe and the
 * sign-in were independent requests, each retrying, so one page load
 * could fire eight wake attempts within a few seconds and talk itself
 * into the limiter.
 *
 * So: one shared promise. Whoever needs the backend first starts it;
 * everyone else waits on it rather than issuing a wake of their own.
 * Exactly one request reaches a sleeping instance, it is held and
 * answered, and the queued calls then go out against a backend that is
 * already up.
 *
 * The probe is injected rather than imported, to keep this module free
 * of a cycle with the axios instance that uses it.
 */

type Probe = () => Promise<unknown>

let probe: Probe | null = null
let inFlight: Promise<void> | null = null
let lastSuccessAt = 0

/**
 * How long a *successful* wake is trusted before probing again. Well
 * under the ~15-minute sleep timer, so a tab left open re-checks
 * rather than assuming.
 *
 * Only success counts. Treating a refusal as a settled wake was the
 * bug this replaced: a `hibernate-rate-limited` 429 comes back in
 * about 70ms, and marking that as "checked" opened the window, let
 * every queued caller go at once, and rebuilt the burst.
 */
const TRUST_WINDOW_MS = 5 * 60 * 1000

/**
 * Gaps between wake attempts, long because the thing being waited for
 * is a rate limiter. Three attempts spread over roughly half a minute,
 * which with the request timeout stays inside the client's overall
 * budget.
 */
const WAKE_RETRY_GAPS_MS = [8000, 25000]

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms))

/** Called once by the API client, with a send-once health request. */
export function configureWake(fn: Probe): void {
  probe = fn
}

/**
 * Try until the backend answers, or the attempts run out.
 *
 * Serialised on purpose: one probe at a time, with a real gap between
 * them. A caller waiting here is a caller not adding to the burst.
 */
async function runWake(fn: Probe): Promise<void> {
  for (let attempt = 1; attempt <= WAKE_RETRY_GAPS_MS.length + 1; attempt++) {
    try {
      await fn()
      lastSuccessAt = Date.now()
      return
    } catch {
      const gap = WAKE_RETRY_GAPS_MS[attempt - 1]
      if (gap === undefined) return // out of attempts; callers proceed anyway
      await sleep(gap)
    }
  }
}

/**
 * Resolve once the backend has been given a real chance to wake.
 *
 * Never rejects. If the backend cannot be woken, callers are released
 * to try for themselves and see their own error - being unable to
 * confirm the backend is up is not a reason to refuse to contact it.
 */
export function ensureAwake(): Promise<void> {
  if (inFlight) return inFlight
  if (!probe) return Promise.resolve()
  if (Date.now() - lastSuccessAt < TRUST_WINDOW_MS) return Promise.resolve()

  const fn = probe
  inFlight = runWake(fn).finally(() => {
    inFlight = null
  })
  return inFlight
}

/** True while a wake is outstanding, so the interface can say so. */
export function isWaking(): boolean {
  return inFlight !== null
}

/** Test seam: forget any cached result. */
export function resetWakeState(): void {
  inFlight = null
  lastSuccessAt = 0
}
