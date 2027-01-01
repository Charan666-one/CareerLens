import type { RetryNotice } from "@/services/retry"

/**
 * Says what the app is doing while it waits on a slow or refusing API,
 * instead of leaving a spinner to speak for itself.
 *
 * Shown only once something is actually taking longer than it should:
 * on a warm backend the probe answers in well under a second and this
 * never renders.
 */
export default function ConnectionNotice({
  waking,
  retry,
}: {
  waking: boolean
  retry: RetryNotice | null
}) {
  if (retry) {
    return (
      <p className="text-text-dim text-sm" role="status" aria-live="polite">
        Reconnecting… attempt {retry.attempt} of {retry.max}. The server may be
        waking up or busy.
      </p>
    )
  }
  if (waking) {
    return (
      <p className="text-text-dim text-sm" role="status" aria-live="polite">
        Waking the server… first contact of the day can take up to a minute.
      </p>
    )
  }
  return null
}
