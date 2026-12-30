import { useTheme } from "@/store/theme"

/**
 * The light/dark switch.
 *
 * A single button rather than a three-way control: "system" is already
 * the behaviour before anyone touches this, so exposing it as a third
 * option would mostly offer people the state they are already in.
 *
 * `aria-pressed` carries the state, and the label says which theme the
 * press will produce — a toggle whose icon shows the *current* theme
 * and whose label describes the *next* one is the usual way these end
 * up ambiguous to a screen reader.
 */
export default function ThemeToggle() {
  const { theme, toggle } = useTheme()
  const next = theme === "dark" ? "light" : "dark"

  return (
    <button
      type="button"
      onClick={toggle}
      aria-pressed={theme === "dark"}
      aria-label={`Switch to ${next} theme`}
      title={`Switch to ${next} theme`}
      className="flex h-[28px] w-[28px] shrink-0 items-center justify-center
                 rounded-full border border-ink-line text-ink-text-dim
                 transition-colors hover:border-ink-text hover:text-ink-text"
    >
      {theme === "dark" ? (
        // Sun: pressing this returns to light.
        <svg width="15" height="15" viewBox="0 0 24 24" fill="none" aria-hidden="true">
          <circle cx="12" cy="12" r="4.2" fill="currentColor" />
          <g stroke="currentColor" strokeWidth="1.8" strokeLinecap="round">
            <path d="M12 2.6v2.2M12 19.2v2.2M2.6 12h2.2M19.2 12h2.2" />
            <path d="M5.4 5.4l1.6 1.6M17 17l1.6 1.6M18.6 5.4L17 7M7 17l-1.6 1.6" />
          </g>
        </svg>
      ) : (
        // Moon: pressing this goes dark.
        <svg width="15" height="15" viewBox="0 0 24 24" aria-hidden="true">
          <path
            d="M20 14.2A8.2 8.2 0 1 1 9.8 4a6.6 6.6 0 0 0 10.2 10.2z"
            fill="currentColor"
          />
        </svg>
      )}
    </button>
  )
}
