import axios from "axios"
import { installRetry, noRetry } from "@/services/retry"
import { configureWake, ensureAwake } from "@/services/wake"
import { logoutAndReset } from "@/store/session"

/**
 * Where the API lives, from the browser's point of view.
 *
 * Empty by default in a deployed build, which makes every call
 * same-origin and lets `vercel.json` forward /api and /health to the
 * backend. That is not a tidiness preference; it is the fix for a
 * failure users actually hit.
 *
 * Calling the backend's own host directly means the browser must do a
 * cross-origin request, and the host sits behind an edge that
 * periodically challenges clients. A challenge answers 429 with a page
 * carrying no Access-Control-Allow-Origin header, so the browser
 * discards it before any status is readable and the app can only say
 * "could not reach the server" -- while the same host answers fine to
 * anything the edge has not singled out. Routing through this origin
 * removes the cross-origin step entirely: there is no preflight, and
 * the edge sees Vercel rather than each visitor.
 *
 * VITE_API_BASE_URL still wins where it is set, so a local frontend can
 * point anywhere, and a deployment can be pinned back to the direct
 * host by setting it again.
 */
const API_BASE =
  import.meta.env.VITE_API_BASE_URL ??
  (import.meta.env.DEV ? "http://localhost:8000" : "")

const api = axios.create({
  baseURL: API_BASE,
  // Long enough for a free-tier instance to wake (~45 s observed) with
  // room to spare, short enough that a connection which will never
  // answer is given up on rather than left hanging until the browser's
  // own multi-minute limit. The retry policy takes it from there.
  timeout: 90_000,
})

// The one wake request the app will ever have outstanding. See
// services/wake.ts for why exactly one matters.
configureWake(() => api.get("/health", noRetry({ __isWakeProbe: true })))

api.interceptors.request.use(async (config) => {
  // Queue behind the shared wake rather than racing it. On a warm
  // backend this resolves immediately and costs nothing; on a sleeping
  // one it means a single request is held and answered instead of
  // several being refused as a burst. The probe itself is exempt, or
  // it would wait on itself forever.
  if (!config.__isWakeProbe) {
    await ensureAwake()
  }
  const token = localStorage.getItem("token")
  if (token) config.headers.Authorization = `Bearer ${token}`
  return config
})

// Signing in is the one place a 401 is an expected answer rather than an
// expired session: POST /api/auth/login returns 401 for a wrong password.
// Redirecting on those would tear the login form down mid-render, so the
// user would see a blank flash instead of "Incorrect email or password".
const AUTH_PATHS = ["/api/auth/login", "/api/auth/register"]

api.interceptors.response.use(
  (response) => response,
  (error) => {
    if (axios.isAxiosError(error) && error.response?.status === 401) {
      const url = error.config?.url ?? ""
      const isAuthAttempt = AUTH_PATHS.some((path) => url.includes(path))
      if (!isAuthAttempt) {
        // A 401 anywhere else means the token we sent is gone or expired.
        logoutAndReset()
        window.location.assign("/login")
      }
    }
    return Promise.reject(error)
  }
)

// Retries run after the handler above, because axios runs response
// interceptors in the order they were registered. That is harmless
// here: 401 is not a retryable status, so the handler above only ever
// acts on an answer that is final. Each retry re-enters the whole
// chain, so the token is re-attached and a 401 arriving on a later
// attempt still ends the session.
installRetry(api)

export default api
