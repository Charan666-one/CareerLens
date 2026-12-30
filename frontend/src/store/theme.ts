import { useEffect, useState } from "react"

export type Theme = "light" | "dark"

const KEY = "theme"

function current(): Theme {
  const attr = document.documentElement.dataset.theme
  return attr === "dark" ? "dark" : "light"
}

/**
 * The light/dark choice, shared with the inline script in index.html.
 *
 * That script has already set `data-theme` before React mounts, so this
 * hook reads the resolved value rather than deciding it again — which
 * is what keeps the first paint from flashing the wrong theme.
 *
 * A stored choice is explicit and sticks. Until someone makes one, the
 * system preference is followed live, so changing the OS setting moves
 * the site with it.
 */
export function useTheme() {
  const [theme, setTheme] = useState<Theme>(current)

  useEffect(() => {
    const mq = window.matchMedia("(prefers-color-scheme: dark)")
    const onSystemChange = () => {
      if (localStorage.getItem(KEY)) return // an explicit choice wins
      const next: Theme = mq.matches ? "dark" : "light"
      document.documentElement.dataset.theme = next
      setTheme(next)
    }
    mq.addEventListener("change", onSystemChange)
    return () => mq.removeEventListener("change", onSystemChange)
  }, [])

  const choose = (next: Theme) => {
    document.documentElement.dataset.theme = next
    try {
      localStorage.setItem(KEY, next)
    } catch {
      // A browser refusing storage should still switch the theme for
      // this visit rather than appear broken.
    }
    setTheme(next)
  }

  return { theme, toggle: () => choose(theme === "dark" ? "light" : "dark") }
}
