import { useEffect } from "react"

/**
 * Reveal `.reveal` elements, and the children of `.reveal-group`, as
 * they enter the viewport.
 *
 * The hard requirement here is not the animation — it is that content
 * must never stay hidden. Elements start at `opacity: 0` in CSS, so
 * anything this hook fails to reach is invisible to the reader, which
 * is far worse than no animation at all. The first version keyed its
 * re-run on a single state variable and a page whose content was
 * driven by a *different* variable rendered completely blank.
 *
 * So there are three independent ways an element gets revealed, and
 * all of them have to fail before anything is lost:
 *
 *   1. The IntersectionObserver, in the normal case.
 *   2. A MutationObserver, which picks up nodes added after the first
 *      pass — no guessing which piece of state produced them.
 *   3. A timer that reveals everything still hidden after a moment,
 *      whatever went wrong.
 *
 * Reduced motion, or a browser without IntersectionObserver, skips
 * straight to fully visible.
 */
const FAILSAFE_MS = 1500

export function useReveal() {
  useEffect(() => {
    const show = (el: Element) => el.classList.add("is-visible")
    const all = () =>
      Array.from(
        document.querySelectorAll<HTMLElement>(".reveal, .reveal-group > *"),
      )

    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches
    if (reduced || typeof IntersectionObserver === "undefined") {
      all().forEach(show)
      return
    }

    const seen = new WeakSet<Element>()
    const io = new IntersectionObserver(
      (entries) => {
        for (const e of entries) {
          if (e.isIntersecting) {
            show(e.target)
            io.unobserve(e.target)
          }
        }
      },
      // Fire slightly before the element reaches the fold, so it has
      // finished moving by the time it is properly in view.
      { rootMargin: "0px 0px -8% 0px", threshold: 0.05 },
    )

    const sweep = () => {
      for (const el of all()) {
        if (seen.has(el) || el.classList.contains("is-visible")) continue
        seen.add(el)
        io.observe(el)
      }
    }
    sweep()

    // Anything rendered later — a list that arrived with its fetch, an
    // error panel, an empty state — is picked up here rather than by
    // naming the state that produced it.
    const mo = new MutationObserver(sweep)
    mo.observe(document.body, { childList: true, subtree: true })

    // Last resort. If observation has somehow not reached an element,
    // it becomes visible anyway: a missed animation is a blemish, a
    // permanently blank page is a broken product.
    const failsafe = window.setTimeout(() => all().forEach(show), FAILSAFE_MS)

    return () => {
      io.disconnect()
      mo.disconnect()
      window.clearTimeout(failsafe)
    }
  }, [])
}
