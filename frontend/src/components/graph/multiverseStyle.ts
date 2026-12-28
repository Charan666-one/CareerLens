import type cytoscape from "cytoscape"

/**
 * Node and edge styling for the Multiverse.
 *
 * Two things are encoded, and they are kept visually independent so
 * neither can be mistaken for the other:
 *
 *   - **Colour is kind.** Candidate, occupation, competency, skill.
 *   - **Edge line is evidence.** A solid line is a verified relation from
 *     the published taxonomy; a dashed line is something CareerLens
 *     curated or inferred. The product rule is that an inferred
 *     relationship must never masquerade as a verified fact, and on a
 *     map the only way to honour that is to draw it differently.
 *
 * Colours come from the app's own CSS custom properties rather than being
 * hard-coded, so the map follows the light and dark themes like every
 * other surface.
 */

function cssVar(name: string, fallback: string): string {
  if (typeof window === "undefined") return fallback
  const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim()
  return v || fallback
}

/**
 * Build an rgb() string Cytoscape can actually parse.
 *
 * The theme stores channels space-separated (`--brass-rgb: 184 134 63`)
 * so Tailwind can slot an alpha in with `rgb(var(--brass-rgb) / <alpha>)`.
 * That is CSS Color Level 4 syntax, and Cytoscape's own colour parser does
 * not implement it: it silently fails to match and falls back to white,
 * so every node renders the same colour with no error anywhere. Verified
 * against cytoscape 3.35 — `rgb(79 125 106)` yields `rgb(255,255,255)`,
 * `rgb(79, 125, 106)` yields the colour.
 */
function rgbVar(name: string, fallback: string): string {
  const channels = cssVar(name, fallback).trim().split(/[\s,]+/).slice(0, 3)
  return `rgb(${channels.join(", ")})`
}

export function multiverseStyle(): cytoscape.StylesheetJson {
  const text = cssVar("--text", "#1b1b19")
  const dim = cssVar("--text-dim", "#6b6b66")
  const line = cssVar("--stone-line", "#d6d6d0")
  const surface = cssVar("--stone-raised", "#ffffff")
  const brass = rgbVar("--brass-rgb", "176 141 87")
  const good = rgbVar("--good-rgb", "60 120 90")
  const warn = rgbVar("--warn-rgb", "170 90 60")

  return [
    {
      selector: "node",
      style: {
        "background-color": surface,
        "border-width": 1.5,
        "border-color": line,
        label: "data(label)",
        "font-family": "Helvetica Neue, Helvetica, Arial, sans-serif",
        "font-size": 10,
        color: text,
        "text-valign": "bottom",
        "text-margin-y": 4,
        "text-wrap": "ellipsis",
        "text-max-width": "92px",
        // Labels sit on a plate of the canvas colour. In a force layout
        // they routinely overlap neighbouring labels and edges, and two
        // overlapping role names are not merely untidy — they are
        // unreadable, which defeats the point of drawing the map.
        "text-background-color": surface,
        "text-background-opacity": 0.82,
        "text-background-padding": "2px",
        "text-background-shape": "roundrectangle",
        width: 18,
        height: 18,
      },
    },
    // Colour is kind.
    { selector: 'node[kind = "candidate"]',
      style: { "background-color": brass, "border-color": brass,
               width: 34, height: 34, "font-size": 13, "z-index": 10 } },
    { selector: 'node[kind = "occupation"]',
      style: { "background-color": good, "border-color": good, width: 24, height: 24 } },
    { selector: 'node[kind = "competency"]',
      style: { "background-color": surface, "border-color": dim, shape: "round-rectangle" } },
    { selector: 'node[kind = "skill"]',
      style: { "background-color": warn, "border-color": warn, shape: "diamond" } },

    // A node whose neighbours are not on the canvas yet is ringed, so
    // "there is more here" is visible without clicking everything.
    { selector: "node[?expandable]",
      style: { "border-width": 3, "border-style": "double" } },

    { selector: "node:selected",
      style: { "border-color": brass, "border-width": 4, "font-weight": "bold" } },

    {
      selector: "edge",
      style: {
        width: "data(width)",
        "line-color": dim,
        "curve-style": "bezier",
        opacity: 0.45,
      },
    },
    // Line style is evidence. Never merged with colour.
    { selector: 'edge[verification = "verified"]', style: { "line-style": "solid" } },
    { selector: 'edge[verification = "unverified"]',
      style: { "line-style": "dashed", "line-dash-pattern": [4, 3], opacity: 0.6 } },
    { selector: 'edge[rel = "REQUIRES_SKILL"]', style: { opacity: 0.55 } },
    { selector: 'edge[rel = "PREFERS_SKILL"]', style: { opacity: 0.3 } },
    { selector: 'edge[rel = "HAS_COMPETENCY"]', style: { "line-color": brass, opacity: 0.9 } },
    { selector: 'edge[rel = "MAPS_TO"]', style: { "line-color": warn } },
    { selector: "edge:selected", style: { "line-color": brass, opacity: 1, width: 3 } },
  ] as unknown as cytoscape.StylesheetJson
}

/** Thicker edges for more distinctive competencies. */
export function edgeWidth(specificity: number | null): number {
  if (specificity == null) return 1.2
  // IDF runs roughly 2.4 (near-universal) to 7.3 (two roles).
  const t = Math.max(0, Math.min(1, (specificity - 2.4) / (7.3 - 2.4)))
  return 0.8 + t * 2.6
}
