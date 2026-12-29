import { useEffect, useRef, type ReactNode } from "react"

/**
 * A page header whose background layers drift slower than the content.
 *
 * Three layers at different rates — a teal wash, a grid, and a glow —
 * over the navy canvas, which is the palette's own ordering: teal as
 * the dominant mass, navy as structure, orange only in the rule beneath
 * the title.
 *
 * The transform is written straight to the node inside a rAF, same
 * reasoning as the progress bar. It stops entirely once the header has
 * scrolled past, because moving layers nobody can see still costs
 * compositing on every frame.
 */
export default function ParallaxHero({
  eyebrow,
  title,
  children,
}: {
  eyebrow?: string
  title: string
  children?: ReactNode
}) {
  const host = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const el = host.current
    if (!el) return
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return

    const layers = Array.from(
      el.querySelectorAll<HTMLElement>("[data-depth]"),
    )
    let frame = 0
    const paint = () => {
      frame = 0
      const top = el.getBoundingClientRect().top
      // Past the header: nothing to move.
      if (top < -el.offsetHeight) return
      for (const layer of layers) {
        const depth = Number(layer.dataset.depth ?? 0)
        layer.style.transform = `translate3d(0, ${(-top * depth).toFixed(2)}px, 0)`
      }
    }
    const onScroll = () => {
      if (!frame) frame = requestAnimationFrame(paint)
    }

    paint()
    window.addEventListener("scroll", onScroll, { passive: true })
    return () => {
      if (frame) cancelAnimationFrame(frame)
      window.removeEventListener("scroll", onScroll)
    }
  }, [])

  return (
    <div
      ref={host}
      className="relative isolate overflow-hidden border-b border-ink-line bg-ink"
    >
      {/* Teal wash — the dominant colour, carrying the most area. */}
      <div
        data-depth="0.22"
        aria-hidden="true"
        className="pointer-events-none absolute -inset-x-20 -top-28 h-[160%]
                   bg-[radial-gradient(70%_55%_at_18%_0%,rgb(var(--teal-rgb)/0.42),transparent_68%)]"
      />
      {/* Grid, drifting faster, to give the wash something to move against. */}
      <div
        data-depth="0.4"
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 opacity-[0.17]
                   [background-image:linear-gradient(rgb(var(--teal-rgb)/.5)_1px,transparent_1px),linear-gradient(90deg,rgb(var(--teal-rgb)/.5)_1px,transparent_1px)]
                   [background-size:52px_52px]"
      />
      {/* A single warm point, the accent, far right so it never sits
          behind the text. */}
      <div
        data-depth="0.1"
        aria-hidden="true"
        className="pointer-events-none absolute -right-24 top-0 h-[120%] w-[48%]
                   bg-[radial-gradient(50%_50%_at_60%_30%,rgb(var(--brass-rgb)/0.3),transparent_70%)]"
      />

      <div className="relative mx-auto w-full max-w-6xl px-5 pb-12 pt-14 sm:pb-16 sm:pt-20">
        {eyebrow && (
          <p className="mb-3 font-body text-[0.7rem] font-medium uppercase tracking-[0.22em] text-brass">
            {eyebrow}
          </p>
        )}
        <h1 className="h-page text-ink-text">{title}</h1>
        <div className="rule-accent mt-5 h-px w-28" />
        {children && (
          <div className="prose-serif mt-5 max-w-2xl text-ink-text-dim">
            {children}
          </div>
        )}
      </div>
    </div>
  )
}
