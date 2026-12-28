/**
 * The legend is not decoration. The map encodes two independent things —
 * colour for what a node is, line style for how well evidenced a
 * relationship is — and an unexplained dashed line is worse than no line
 * at all, because the reader assumes it means something it does not.
 */
export default function MultiverseLegend() {
  return (
    <div className="flex flex-wrap items-center gap-x-5 gap-y-2 text-[0.72rem] text-text-dim">
      <span className="inline-flex items-center gap-1.5">
        <span className="w-3 h-3 rounded-full bg-brass" /> You
      </span>
      <span className="inline-flex items-center gap-1.5">
        <span className="w-3 h-3 rounded-full bg-good" /> Role
      </span>
      <span className="inline-flex items-center gap-1.5">
        <span className="w-3 h-3 rounded-[2px] border border-text-dim bg-stone-raised" />
        Competency
      </span>
      <span className="inline-flex items-center gap-1.5">
        <span className="w-3 h-3 rotate-45 bg-warn" /> Your skill
      </span>
      <span className="w-px h-4 bg-stone-line" aria-hidden="true" />
      <span className="inline-flex items-center gap-1.5">
        <svg width="26" height="8" aria-hidden="true">
          <line x1="0" y1="4" x2="26" y2="4" stroke="currentColor" strokeWidth="1.6" />
        </svg>
        Published relation
      </span>
      <span className="inline-flex items-center gap-1.5">
        <svg width="26" height="8" aria-hidden="true">
          <line x1="0" y1="4" x2="26" y2="4" stroke="currentColor" strokeWidth="1.6"
                strokeDasharray="4 3" />
        </svg>
        Our mapping, unverified
      </span>
      <span className="w-px h-4 bg-stone-line" aria-hidden="true" />
      <span>Thicker edge = fewer other roles want it</span>
    </div>
  )
}
