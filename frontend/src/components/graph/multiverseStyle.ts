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
        "font-family": "Inter, Helvetica Neue, Helvetica, Arial, sans-serif",
        "font-size": 10,
        "font-weight": 500,
        color: text,
        "text-valign": "bottom",
        "text-margin-y": 5,
        // Wrapped, not truncated. Ellipsis turned half the map into
        // "natural language …" and "data warehouse d…", which names
        // nothing: a reader cannot tell two truncations apart. Wrapping
        // costs vertical space, and the layout below reserves it.
        "text-wrap": "wrap",
        "text-max-width": "104px",
        "line-height": 1.25,
        // Labels sit on an opaque chip. At 0.82 the label underneath
        // still showed through wherever two chips met, which is exactly
        // the case the plate exists to fix.
        "text-background-color": surface,
        "text-background-opacity": 0.95,
        "text-background-padding": "2px",
        "text-background-shape": "roundrectangle",
        "text-border-width": 1,
        "text-border-color": line,
        "text-border-opacity": 0.7,
        // Below this on-screen size the text is unreadable anyway, and
        // drawing it turns a zoomed-out map into grey mush. Hiding it
        // lets the shape and colour of the graph carry the overview.
        "min-zoomed-font-size": 7,
        width: 16,
        height: 16,
      },
    },
    // Colour is kind.
    { selector: 'node[kind = "candidate"]',
      style: { "background-color": brass, "border-color": surface, "border-width": 3,
               width: 32, height: 32, "font-size": 13, "font-weight": 700,
               "text-margin-y": 7, "z-index": 30 } },
    { selector: 'node[kind = "occupation"]',
      style: { "background-color": good, "border-color": surface, "border-width": 2,
               width: 22, height: 22, "font-size": 11, "z-index": 20 } },
    { selector: 'node[kind = "competency"]',
      style: { "background-color": surface, "border-color": dim, "border-width": 1.5,
               shape: "round-rectangle", width: 15, height: 15, "z-index": 10 } },
    { selector: 'node[kind = "skill"]',
      style: { "background-color": warn, "border-color": surface, "border-width": 1.5,
               shape: "diamond", width: 18, height: 18, "z-index": 20 } },

    // A node whose neighbours are not on the canvas yet wears a soft
    // halo, so "there is more here" is visible without clicking
    // everything. An outline, not a dotted border: a dotted stroke on a
    // 16px circle renders as a ring of spikes, which read as noise
    // rather than as an affordance.
    { selector: "node[?expandable]",
      style: { "outline-width": 3, "outline-color": brass,
               "outline-opacity": 0.3, "outline-offset": 2 } },

    // Selection is a ring around the node, not a thick border on it. A
    // 4px border on a 22px dot covers most of the fill, and the fill is
    // what says which kind of thing the node is - a selected occupation
    // came out looking like the candidate.
    { selector: "node:selected",
      style: { "border-color": brass, "border-width": 2, "border-style": "solid",
               "outline-width": 4, "outline-color": brass, "outline-opacity": 0.6,
               "outline-offset": 2, "font-weight": 700, "z-index": 40 } },

    {
      selector: "edge",
      style: {
        width: "data(width)",
        // The dim text colour, not the hairline colour: against a cream
        // canvas a --stone-line edge is all but invisible, which left
        // the verified relations looking like empty space next to the
        // dashed ones.
        "line-color": dim,
        "curve-style": "bezier",
        opacity: 0.4,
        // Edges belong behind every node and every label chip. Without
        // this they are drawn across the chips, and a line through the
        // middle of a role name is as bad as an overlapping label.
        "z-index": 1,
      },
    },
    // Line style is evidence. Never merged with colour.
    { selector: 'edge[verification = "verified"]', style: { "line-style": "solid" } },
    { selector: 'edge[verification = "unverified"]',
      style: { "line-style": "dashed", "line-dash-pattern": [3, 4], opacity: 0.45 } },
    { selector: 'edge[rel = "REQUIRES_SKILL"]', style: { opacity: 0.5 } },
    { selector: 'edge[rel = "PREFERS_SKILL"]', style: { opacity: 0.28 } },
    { selector: 'edge[rel = "HAS_COMPETENCY"]', style: { "line-color": brass, opacity: 0.75 } },
    { selector: 'edge[rel = "MAPS_TO"]', style: { "line-color": warn, opacity: 0.5 } },
    { selector: "edge:selected",
      style: { "line-color": brass, opacity: 1, width: 3, "z-index": 2 } },
  ] as unknown as cytoscape.StylesheetJson
}

/** Thicker edges for more distinctive competencies. */
export function edgeWidth(specificity: number | null): number {
  if (specificity == null) return 1.2
  // IDF runs roughly 2.4 (near-universal) to 7.3 (two roles).
  const t = Math.max(0, Math.min(1, (specificity - 2.4) / (7.3 - 2.4)))
  return 0.8 + t * 2.6
}
