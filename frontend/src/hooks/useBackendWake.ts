import { useEffect, useState } from "react"
import api from "@/services/api"
import { noRetry, onRetry, type RetryNotice } from "@/services/retry"

/**
 * Start waking the backend as soon as an auth page is shown, and report
 * whether the API is answering yet.
 *
 * A free Render instance sleeps after ~15 minutes idle and takes around
 * 45 seconds to wake. Without this, that wait is paid by the login
 * request -- so someone types their password, presses the button, and
 * watches a spinner for the best part of a minute. Firing a health
 * probe on mount moves the wake into the time they spend typing, which
 * they were going to spend anyway.
 *
 * Deliberately fire-and-forget: the probe failing proves nothing about
 * whether the user's own sign-in will, so it must never block the form
 * or put an error in front of someone who has not done anything yet.
 */
/**
 * How long the probe may take before the wait is worth mentioning. A
 * warm instance answers in well under this, so the notice never appears
 * in the ordinary case -- it would only be a flash of text blaming the
 * server for nothing.
 */
const MENTION_AFTER_MS = 1200

export function useBackendWake(): { waking: boolean; retry: RetryNotice | null } {
  const [waking, setWaking] = useState(false)
  const [retry, setRetry] = useState<RetryNotice | null>(null)

  useEffect(() => {
    let alive = true
    const stop = onRetry((notice) => {
      if (alive) setRetry(notice)
    })
    const slowTimer = setTimeout(() => {
      if (alive) setWaking(true)
    }, MENTION_AFTER_MS)

    api
      // Send-once: see noRetry(). A sleeping instance that is refusing
      // wake requests must not be asked four more times by a probe the
      // user did not ask for.
      .get("/health", noRetry())
      .catch(() => undefined)
      .finally(() => {
        clearTimeout(slowTimer)
        if (alive) setWaking(false)
      })

    return () => {
      alive = false
      clearTimeout(slowTimer)
      stop()
    }
  }, [])

  return { waking, retry }
}
