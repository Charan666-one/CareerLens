interface WordmarkProps {
  /** True when the mark sits on the app's dark chrome rather than on a
   * page surface that follows the colour scheme. */
  onDark?: boolean
  /** Rendered size of the emblem badge, in px. */
  badge: number
  /** Tailwind text-size class for the "CareerLens" type. */
  type: string
  /** Stack the badge above the wordmark instead of setting them side by side. */
  stacked?: boolean
  /** Show the DISCOVER · PLAN · UPSKILL · SUCCEED strapline. */
  tagline?: boolean
  className?: string
}

/**
 * The CareerLens lockup: emblem badge + wordmark.
 *
 * The wordmark is live text in the site's display serif rather than pixels
 * from the source artwork. That is what keeps this reading as a logo instead
 * of a pasted screenshot - it inherits the page's colour, scales without
 * blurring, and stays selectable. "Lens" takes the brass accent, which is how
 * the original artwork splits it too (white "Career", orange "Lens").
 *
 * Only the emblem ships as a raster, because it is modelled 3D artwork that
 * no amount of CSS reproduces.
 */
export default function Wordmark({
  badge,
  type,
  stacked = false,
  tagline = false,
  className = "",
  onDark = false,
}: WordmarkProps) {
  return (
    <div
      className={`flex ${
        stacked ? "flex-col items-center gap-3" : "flex-row items-center gap-2.5"
      } ${className}`}
    >
      <img
        src="/logo-mark.png"
        alt=""
        aria-hidden="true"
        width={256}
        height={256}
        style={{ width: badge, height: badge }}
        className="flex-none"
      />
      <div className={stacked ? "text-center" : ""}>
        <div className={`font-display leading-none ${type}`}>
          Career
          {/* Which accent depends on what is behind it, and this mark
            * appears on two very different surfaces. On the app's deep
            * teal chrome the accent must stay at full strength, because
            * `--brass` darkens for light backgrounds and would render
            * dark on dark. On the auth page it sits on `--stone`, which
            * is near-white in the light scheme, where that same full
            * strength orange measures about 2:1 and is unreadable.
            * Hence the prop rather than one fixed colour. */}
          <span className={onDark ? "text-ink-accent" : "text-brass"}>
            Lens
          </span>
        </div>
        {tagline && (
          <div className="mt-2 text-[0.5rem] font-semibold tracking-[0.3em] text-text-dim">
            DISCOVER · PLAN · UPSKILL · SUCCEED
          </div>
        )}
      </div>
    </div>
  )
}
