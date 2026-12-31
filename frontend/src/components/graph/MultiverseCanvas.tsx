import cytoscape from "cytoscape"
import fcose from "cytoscape-fcose"
import { useEffect, useRef } from "react"
import { edgeWidth, multiverseStyle } from "@/components/graph/multiverseStyle"
import type { GraphExpansion, GraphNode } from "@/services/graph"

// fcose, not cytoscape's built-in cose, for one reason that decides
// whether this map is readable: `nodeDimensionsIncludeLabels`. cose
// spaces the 16px dots and knows nothing about the ~100px label chips
// hanging off them, so it packs neighbours close enough that their names
// are drawn on top of each other. fcose lays out the node *and its
// label* as one box, which is the only way overlapping role names stop
// happening by construction rather than by luck.
//
// Registered once at module scope: cytoscape.use() throws if the same
// extension is registered twice, and this module is imported once.
cytoscape.use(fcose)

/**
 * Shared layout settings.
 *
 * `nodeDimensionsIncludeLabels` is the point of the exercise; the rest
 * is spacing chosen so a seed of ~20 nodes fills the canvas instead of
 * huddling in the middle with empty margins all round.
 */
const LAYOUT_BASE = {
  name: "fcose",
  quality: "proof",
  nodeDimensionsIncludeLabels: true,
  uniformNodeDimensions: false,
  randomize: false,
  animate: true,
  animationDuration: 520,
  animationEasing: "ease-out",
  fit: false,
  padding: 60,
  // Keeps dense competency clusters from collapsing into a blob. fcose
  // reserves the label box, but only up to the separation it is given;
  // at 130 a long two-line name still clipped its neighbour about one
  // run in three, which a reader sees as a bug rather than as tight
  // spacing.
  nodeSeparation: 165,
  gravity: 0.18,
  gravityRange: 3.0,
  numIter: 2500,
} as const

export interface CanvasHandle {
  /** Merge an expansion into the canvas, keeping existing positions. */
  absorb: (expansion: GraphExpansion, focus?: boolean) => void
  focusNode: (kind: string, id: string) => void
  reset: () => void
}

function key(kind: string, id: string) {
  return `${kind}:${id}`
}

export default function MultiverseCanvas({
  onSelect,
  onExpandRequest,
  onReady,
  hiddenKinds,
}: {
  onSelect: (node: GraphNode | null) => void
  onExpandRequest: (node: GraphNode) => void
  onReady: (handle: CanvasHandle) => void
  hiddenKinds: Set<string>
}) {
  const boxRef = useRef<HTMLDivElement | null>(null)
  const cyRef = useRef<cytoscape.Core | null>(null)
  // Callbacks are read through a ref so re-renders never tear down the
  // graph: rebuilding the instance would throw away the user's layout,
  // their zoom, and everything they had expanded.
  const cbRef = useRef({ onSelect, onExpandRequest })
  cbRef.current = { onSelect, onExpandRequest }

  useEffect(() => {
    if (!boxRef.current) return
    const cy = cytoscape({
      container: boxRef.current,
      style: multiverseStyle(),
      minZoom: 0.2,
      maxZoom: 2.5,
      wheelSensitivity: 0.25,
    })
    cyRef.current = cy

    // Dev only, and stripped from the production bundle by Vite's
    // constant folding. Exposes the live instance so an automated check
    // can ask cytoscape itself whether any two label boxes overlap,
    // rather than a human squinting at a screenshot.
    if (import.meta.env.DEV) {
      ;(window as unknown as { __cy?: cytoscape.Core }).__cy = cy
    }

    cy.on("tap", "node", (evt) => {
      const d = evt.target.data()
      cbRef.current.onSelect({
        kind: d.kind, id: d.nodeId, label: d.label,
        detail: d.detail ?? null, degree: d.degree ?? null,
      })
    })
    cy.on("dbltap", "node", (evt) => {
      const d = evt.target.data()
      cbRef.current.onExpandRequest({
        kind: d.kind, id: d.nodeId, label: d.label,
        detail: d.detail ?? null, degree: d.degree ?? null,
      })
    })
    cy.on("tap", (evt) => {
      if (evt.target === cy) cbRef.current.onSelect(null)
    })

    const handle: CanvasHandle = {
      absorb(expansion, focus = false) {
        const centre = expansion.node
        const centreKey = key(centre.kind, centre.id)
        const added: cytoscape.ElementDefinition[] = []
        // Elements are queued and added in one batch, so "is it there?"
        // has to mean "in the graph OR already queued". Checking only the
        // graph silently drops every edge whose endpoint is in this same
        // batch — which is all of the second hop, since the competencies
        // it attaches to are queued moments earlier.
        const pending = new Set<string>()
        const has = (id: string) => pending.has(id) || cy.getElementById(id).nonempty()
        const queue = (el: cytoscape.ElementDefinition) => {
          added.push(el)
          pending.add(String(el.data.id))
        }

        if (!has(centreKey)) {
          queue({
            data: {
              id: centreKey, nodeId: centre.id, kind: centre.kind,
              label: centre.label, detail: centre.detail, degree: centre.degree,
            },
          })
        }
        for (const n of expansion.neighbours) {
          const k = key(n.node.kind, n.node.id)
          if (!has(k)) {
            queue({
              data: {
                id: k, nodeId: n.node.id, kind: n.node.kind, label: n.node.label,
                detail: n.node.detail, degree: n.node.degree,
                expandable: (n.node.degree ?? 0) > 0,
              },
            })
          }
          const from = n.outgoing ? centreKey : k
          const to = n.outgoing ? k : centreKey
          const edgeId = `${from}->${to}:${n.rel_type}`
          if (!has(edgeId)) {
            queue({
              data: {
                id: edgeId, source: from, target: to, rel: n.rel_type,
                verification: n.verification_status, provenance: n.provenance,
                width: edgeWidth(n.specificity),
              },
            })
          }
        }
        // Roles reached through the candidate's competencies. Each is
        // attached to the competency it actually came through, so the
        // drawn line is the stored relation — never a shortcut edge from
        // the candidate straight to a role, which would assert a
        // connection the data does not contain.
        for (const h of expansion.second_hop ?? []) {
          const roleKey = key(h.node.kind, h.node.id)
          if (!has(roleKey)) {
            queue({
              data: {
                id: roleKey, nodeId: h.node.id, kind: h.node.kind,
                label: h.node.label, detail: h.node.detail,
                degree: h.node.degree, expandable: true,
              },
            })
          }
          const viaKey = key("competency", h.via_id)
          const edgeId = `${roleKey}->${viaKey}:${h.rel_type}`
          if (has(viaKey) && !has(edgeId)) {
            queue({
              data: {
                id: edgeId, source: roleKey, target: viaKey, rel: h.rel_type,
                verification: h.verification_status, provenance: h.provenance,
                width: 1.2,
              },
            })
          }
        }

        // The expanded node is no longer a frontier node.
        cy.getElementById(centreKey).data("expandable", false)

        if (!added.length) {
          if (focus) {
            cy.animate({ center: { eles: cy.getElementById(centreKey) } },
                       { duration: 320 })
          }
          return
        }

        const firstDraw = cy.nodes().length === 0
        const fresh = cy.add(added)

        if (firstDraw) {
          // The seed is laid out as a whole, in rings outward from the
          // candidate: you at the centre, your competencies around you,
          // the roles they lead to beyond. A force layout on an empty
          // canvas settles wherever it likes, which for the one view a
          // user always sees first is not good enough.
          cy.layout({
            name: "concentric",
            concentric: (n: cytoscape.NodeSingular) =>
              n.data("kind") === "candidate" ? 3
              : n.data("kind") === "competency" ? 2
              : 1,
            levelWidth: () => 1,
            minNodeSpacing: 90,
            padding: 48,
            animate: false,
            fit: true,
          } as unknown as cytoscape.LayoutOptions).run()
          // Then relax it so edges, not just ring membership, shape the
          // picture — but keep the rings as the starting point.
          const seedLayout = cy.layout({
            ...LAYOUT_BASE,
            // Longer for the relations that carry the story (you → your
            // competencies → the roles that want them) than for the rest,
            // so the three bands stay visually distinct instead of
            // settling into one even cloud.
            idealEdgeLength: (e: cytoscape.EdgeSingular) =>
              e.data("rel") === "HAS_COMPETENCY" ? 150 : 210,
            edgeElasticity: () => 0.4,
          } as unknown as cytoscape.LayoutOptions)
          // Fit after the layout settles, not during it. cose's own
          // `fit` measures mid-animation, which on the seed left nodes
          // sitting outside the viewport with no way to know they were
          // there.
          seedLayout.one("layoutstop", () => {
            // One frame after layoutstop. Fitting inside the handler
            // measures positions the renderer has not committed yet, and
            // the seed ends up sitting off-centre in the frame.
            requestAnimationFrame(() => {
            cy.fit(undefined, 55)
            // Cap the zoom so a two-node seed is not blown up absurdly,
            // then re-centre: the numeric setter zooms about the viewport
            // centre, where the anchored form left the graph off-frame.
            // The cap is generous because the usual seed is ~15 nodes and
            // a tighter one just wastes the canvas.
            if (cy.zoom() > 1.4) cy.zoom(1.4)
            cy.center()
            })
          })
          seedLayout.run()
          return
        }

        // Incremental expansion: place only what is new, in a ring
        // around the node that was expanded, and leave everything else
        // exactly where the reader last saw it. A full relayout on every
        // click makes the map jump and loses their place, which is the
        // single thing that makes a graph view feel unusable.
        const anchor = cy.getElementById(centreKey)
        const origin = anchor.position()
        const ring = fresh.nodes().filter((n) => n.id() !== centreKey)
        const step = (2 * Math.PI) / Math.max(ring.length, 1)
        ring.forEach((n, i) => {
          n.position({
            x: origin.x + Math.cos(i * step) * 190,
            y: origin.y + Math.sin(i * step) * 190,
          })
        })
        // Pin the far map; let the expansion's own neighbourhood breathe.
        //
        // Pinning *everything* already on screen keeps the map perfectly
        // still, and that is what this did at first. It also leaves
        // fcose nowhere to put ten new nodes and their label chips:
        // measured over five successive expansions, 25 pairs of labels
        // ended up overlapping, which is the one thing this layout
        // exists to prevent. Unpinning everything cures that and throws
        // away the reader's place instead.
        //
        // So: a node further than RELIEF from the expanded one stays
        // exactly put, a node within it may shift to make room, and the
        // expanded node itself is pinned either way, so the thing just
        // clicked never moves out from under the pointer.
        //
        // Over the same five expansions (21 -> 64 nodes): overlapping
        // label pairs 0, 1, 0, 2, 8, 6 against 0, 1, 8, 20, 24, 25 when
        // everything was pinned, and the clicked node moving 10 px.
        // Both `fixedNodeConstraint` and lock() are used: a locked node
        // still takes part in the force model, while the constraint is
        // honoured outright.
        const RELIEF = 420
        const settled = cy.nodes().difference(ring)
        const far = settled.filter((n: cytoscape.NodeSingular) =>
          n.id() === centreKey ||
          Math.hypot(n.position().x - origin.x, n.position().y - origin.y) >= RELIEF)
        const fixed = far.map((n: cytoscape.NodeSingular) => ({
          nodeId: n.id(),
          position: { ...n.position() },
        }))
        far.lock()
        cy.layout({
          ...LAYOUT_BASE,
          animationDuration: 420,
          // Inherits `quality: "proof"` rather than dropping to
          // "default" for speed. fcose's own documentation says
          // `nodeDimensionsIncludeLabels` is "valid in proof quality",
          // so "default" is not a setting this layout can rely on.
          //
          // Measured honestly: switching this one call between the two
          // changed the overlap counts not at all, so the quality
          // setting was never the cause of the overlapping labels above
          // -- the pinning was. Proof stays because the documentation
          // says the option needs it, not because it was observed to
          // matter here.
          idealEdgeLength: () => 150,
          fixedNodeConstraint: fixed,
        } as unknown as cytoscape.LayoutOptions).run()
        far.unlock()

        if (focus) {
          cy.animate({ center: { eles: anchor }, zoom: Math.max(cy.zoom(), 0.9) },
                     { duration: 320 })
        }
      },
      focusNode(kind, id) {
        const el = cy.getElementById(key(kind, id))
        if (el.empty()) return
        cy.animate({ center: { eles: el }, zoom: 1.2 }, { duration: 320 })
        cy.elements().unselect()
        el.select()
      },
      reset() {
        cy.elements().remove()
      },
    }
    onReady(handle)
    return () => {
      cy.destroy()
      cyRef.current = null
    }
    // Mounted once on purpose — see the ref note above.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // Type filters hide rather than remove, so unhiding restores the map
  // exactly as it was instead of forcing the user to expand again.
  useEffect(() => {
    const cy = cyRef.current
    if (!cy) return
    cy.nodes().forEach((n) => {
      const hidden = hiddenKinds.has(n.data("kind"))
      n.style("display", hidden ? "none" : "element")
    })
  }, [hiddenKinds])

  return <div ref={boxRef} className="w-full h-full" />
}
