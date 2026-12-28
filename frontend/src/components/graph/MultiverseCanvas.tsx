import cytoscape from "cytoscape"
import { useEffect, useRef } from "react"
import { edgeWidth, multiverseStyle } from "@/components/graph/multiverseStyle"
import type { GraphExpansion, GraphNode } from "@/services/graph"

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
            minNodeSpacing: 46,
            padding: 48,
            animate: false,
            fit: true,
          } as unknown as cytoscape.LayoutOptions).run()
          // Then relax it so edges, not just ring membership, shape the
          // picture — but keep the rings as the starting point.
          const seedLayout = cy.layout({
            name: "cose", animate: true, animationDuration: 500,
            randomize: false, fit: false, padding: 60,
            nodeRepulsion: () => 32000, idealEdgeLength: () => 175,
            nodeOverlap: 40, gravity: 0.22,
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
            x: origin.x + Math.cos(i * step) * 165,
            y: origin.y + Math.sin(i * step) * 165,
          })
        })
        // Settle only the new nodes; locking the rest keeps the existing
        // map still while the new arrivals find room.
        const settled = cy.nodes().difference(ring)
        settled.lock()
        cy.layout({
          name: "cose", animate: true, animationDuration: 420,
          randomize: false, fit: false, nodeRepulsion: () => 14000,
          idealEdgeLength: () => 120, nodeOverlap: 20,
        } as unknown as cytoscape.LayoutOptions).run()
        settled.unlock()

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
