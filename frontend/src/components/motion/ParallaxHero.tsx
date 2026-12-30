import { useEffect, useRef, type ReactNode } from "react"

/**
 * The page header, and the single largest piece of teal in the product.
 *
 * It is a solid teal band rather than a navy one with a teal glow. That
 * is the whole correction: the palette gives teal the largest share,
 * and a wash at eight percent opacity over near-black is not that
 * share, it is a rumour of it. Here teal is the surface and everything
 * else sits on top of it.
 *
 * Only white is set on this band. Measured, orange reaches 2.26:1
 * against #157A7A and fails outright, so the accent appears as the rule
 * under the title and as a solid chip behind the eyebrow — a shape, not
 * a colour of text.
 *
 * Layers drift at different rates on scroll, written straight to the
 * node inside a rAF: a scroll handler that calls setState re-renders
 * the tree every frame.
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

    const layers = Array.from(el.querySelectorAll<HTMLElement>("[data-depth]"))
    let frame = 0
    const paint = () => {
      frame = 0
      const top = el.getBoundingClientRect().top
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
      className="relative isolate overflow-hidden bg-teal"
    >
      {/* Depth within the teal itself, so a large flat area still has
          somewhere for the eye to go. */}
      <div
        data-depth="0.18"
        aria-hidden="true"
        className="pointer-events-none absolute -inset-x-16 -top-24 h-[150%]
                   bg-[radial-gradient(60%_60%_at_15%_0%,rgb(var(--teal-deep-rgb)/0.55),transparent_70%)]"
      />
      <div
        data-depth="0.36"
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 opacity-[0.13]
                   [background-image:linear-gradient(rgba(255,255,255,.65)_1px,transparent_1px),linear-gradient(90deg,rgba(255,255,255,.65)_1px,transparent_1px)]
                   [background-size:56px_56px]"
      />
      <div
        data-depth="0.08"
        aria-hidden="true"
        className="pointer-events-none absolute -right-28 -top-10 h-[130%] w-[52%]
                   bg-[radial-gradient(50%_50%_at_60%_35%,rgb(var(--navy-rgb)/0.5),transparent_72%)]"
      />

      <div className="relative mx-auto w-full max-w-6xl px-5 pb-11 pt-12 sm:px-8 sm:pb-14 sm:pt-16">
        {eyebrow && (
          // The accent as a solid chip. Orange *text* on teal measures
          // 2.26:1; navy on orange is 7.46:1, so the colour arrives as
          // a shape instead.
          <span
            className="mb-4 inline-block rounded-full bg-ink-accent px-3 py-1
                       font-body text-[0.68rem] font-semibold uppercase
                       tracking-[0.18em] text-ink-accent-ink"
          >
            {eyebrow}
          </span>
        )}
        <h1 className="h-page text-white">{title}</h1>
        {children && (
          <div className="prose-serif mt-4 max-w-2xl text-white/85">
            {children}
          </div>
        )}
      </div>

      {/* A hard orange edge closing the band: the accent at its scarcest
          and most deliberate. */}
      <div aria-hidden="true" className="absolute inset-x-0 bottom-0 h-[3px] bg-ink-accent" />
    </div>
  )
}
