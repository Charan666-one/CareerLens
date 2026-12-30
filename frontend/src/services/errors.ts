import axios from "axios"

export type NormalizedError =
  | { kind: "auth"; message: string }
  | { kind: "conflict"; message: string; missingPrerequisite: string }
  | { kind: "validation"; message: string }
  | { kind: "unreachable"; message: string }
  | { kind: "unavailable"; message: string }
  | { kind: "unknown"; message: string }

interface ConflictDetail {
  error: string
  missing_prerequisite: string
  message: string
}

/**
 * Turn an axios failure into something a reader can act on.
 *
 * Every infrastructure failure used to land on the same sentence —
 * "Something went wrong." — so a browser blocked by CORS, a server
 * returning 429, a cold start timing out and a genuine bug were
 * indistinguishable on screen. That is not a wording problem: it cost
 * a live debugging session to discover that the API was being refused
 * at its edge, because the only symptom the product could show was
 * four words that rule nothing out.
 *
 * The three cases below are separated because each needs a different
 * response from the reader: wait, try later, or report it.
 */
export function normalizeApiError(err: unknown): NormalizedError {
  if (!axios.isAxiosError(err)) {
    return { kind: "unknown", message: "Something went wrong." }
  }

  // No response at all. The request never completed: the browser was
  // offline, the host refused the connection, or — the case that
  // actually happened here — an error page came back without CORS
  // headers, so the browser discarded it before any status was
  // readable. From JavaScript these are indistinguishable, so the
  // message covers them honestly rather than guessing.
  if (!err.response) {
    const timedOut = err.code === "ECONNABORTED" || err.code === "ETIMEDOUT"
    return {
      kind: "unreachable",
      message: timedOut
        ? "The server did not respond in time. It may be waking up — this can take up to a minute on the first request."
        : "Could not reach the server. It may be asleep, restarting, or refusing requests right now.",
    }
  }

  const status = err.response.status
  const detail = err.response.data?.detail as string | ConflictDetail | undefined

  if (status === 401) {
    return {
      kind: "auth",
      message: typeof detail === "string" ? detail : "Please log in again.",
    }
  }

  if (status === 409 && detail && typeof detail === "object") {
    return {
      kind: "conflict",
      message: detail.message ?? "A prior stage needs to run first.",
      missingPrerequisite: detail.missing_prerequisite,
    }
  }

  if (status === 400 || status === 413 || status === 422) {
    return {
      kind: "validation",
      message: typeof detail === "string" ? detail : "Invalid request.",
    }
  }

  // The server answered, but with its own unavailability rather than an
  // answer about the request. Worth separating from a bug: there is
  // nothing to fix at this end and retrying later is the right move.
  if (status === 429) {
    return {
      kind: "unavailable",
      message:
        "The server is refusing requests at the moment (rate limited). This is not something your account did — try again shortly.",
    }
  }

  if (status === 502 || status === 503 || status === 504) {
    return {
      kind: "unavailable",
      message:
        "The server is unavailable or still starting up. Give it a minute and try again.",
    }
  }

  return {
    kind: "unknown",
    message: typeof detail === "string" ? detail : "Something went wrong.",
  }
}
