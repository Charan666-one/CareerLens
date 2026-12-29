import { useEffect, useRef } from "react"

/**
 * A thin accent line across the top showing how far down the page you are.
 *
 * Driven by direct style writes inside a rAF rather than React state:
 * a scroll handler that calls `setState` re-renders the tree on every
 * frame of every scroll, which is the usual way a progress bar ends up
 * being the slowest thing on the page.
 *
 * Hidden when the document is not actually scrollable — a full-width
 * bar on a page with nothing below the fold is just a decoration that
 * claims to mean something.
 */
export default function ScrollProgress() {
  const bar = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const el = bar.current
    if (!el) return
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      // The bar itself is information, not motion, so it stays — but
      // it should not animate its width.
      el.style.transition = "none"
    }

    let frame = 0
    const paint = () => {
      frame = 0
      const doc = document.documentElement
      const scrollable = doc.scrollHeight - window.innerHeight
      if (scrollable <= 24) {
        el.style.opacity = "0"
        el.style.transform = "scaleX(0)"
        return
      }
      el.style.opacity = "1"
      const ratio = Math.min(1, Math.max(0, window.scrollY / scrollable))
      el.style.transform = `scaleX(${ratio})`
    }
    const onScroll = () => {
      if (!frame) frame = requestAnimationFrame(paint)
    }

    paint()
    window.addEventListener("scroll", onScroll, { passive: true })
    window.addEventListener("resize", onScroll)
    return () => {
      if (frame) cancelAnimationFrame(frame)
      window.removeEventListener("scroll", onScroll)
      window.removeEventListener("resize", onScroll)
    }
  }, [])

  return (
    <div
      aria-hidden="true"
      className="fixed inset-x-0 top-0 z-50 h-[3px] pointer-events-none"
    >
      <div
        ref={bar}
        className="h-full origin-left rule-accent"
        style={{ transform: "scaleX(0)", transition: "opacity .25s ease" }}
      />
    </div>
  )
}
