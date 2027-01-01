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
let lastSettledAt = 0

/**
 * How long a completed wake is trusted before the next call probes
 * again. Well under the ~15-minute sleep timer, so a tab left open
 * re-checks rather than assuming.
 */
const TRUST_WINDOW_MS = 5 * 60 * 1000

/** Called once by the API client, with a send-once health request. */
export function configureWake(fn: Probe): void {
  probe = fn
}

/**
 * Resolve once the backend has been given a chance to wake.
 *
 * Never rejects: a failed probe says nothing reliable about whether
 * the caller's own request will work, so it must not stop them trying.
 */
export function ensureAwake(): Promise<void> {
  if (inFlight) return inFlight
  if (!probe) return Promise.resolve()
  if (Date.now() - lastSettledAt < TRUST_WINDOW_MS) return Promise.resolve()

  inFlight = probe()
    .then(() => undefined)
    .catch(() => undefined)
    .finally(() => {
      lastSettledAt = Date.now()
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
  lastSettledAt = 0
}
