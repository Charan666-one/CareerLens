import { useCallback, useEffect, useRef, useState } from "react"
import { useNavigate } from "react-router-dom"
import MultiverseCanvas, { type CanvasHandle } from "@/components/graph/MultiverseCanvas"
import MultiverseLegend from "@/components/graph/MultiverseLegend"
import NodeInspector from "@/components/graph/NodeInspector"
import Card from "@/components/ui/Card"
import {
  expandNode,
  fetchCandidateGraph,
  refreshCandidateGraph,
  searchGraph,
  type GraphExpansion,
  type GraphNode,
} from "@/services/graph"

const KINDS: { key: string; label: string }[] = [
  { key: "occupation", label: "Roles" },
  { key: "competency", label: "Competencies" },
  { key: "skill", label: "Your skills" },
]

function errorMessage(err: unknown, fallback: string): string {
  const detail = (err as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
  if (typeof detail === "string") return detail
  if (detail && typeof detail === "object" && "message" in detail) {
    return String((detail as { message: unknown }).message)
  }
  return fallback
}

export default function Multiverse() {
  const navigate = useNavigate()
  const handleRef = useRef<CanvasHandle | null>(null)
  const [selected, setSelected] = useState<GraphNode | null>(null)
  const [expansion, setExpansion] = useState<GraphExpansion | null>(null)
  const [loading, setLoading] = useState(false)
  const [note, setNote] = useState<string | null>(null)
  const [query, setQuery] = useState("")
  const [results, setResults] = useState<GraphNode[]>([])
  const [hiddenKinds, setHiddenKinds] = useState<Set<string>>(new Set())
  const [seeded, setSeeded] = useState(false)
  const [stale, setStale] = useState(false)

  const expand = useCallback(
    async (node: GraphNode, focus = false) => {
      setLoading(true)
      try {
        const data = await expandNode(node.kind, node.id, 12)
        handleRef.current?.absorb(data, focus)
        setSelected(data.node)
        setExpansion(data)
        setNote(null)
      } catch (err) {
        setNote(errorMessage(err, "Could not expand that node."))
      } finally {
        setLoading(false)
      }
    },
    []
  )

  // The map opens on the candidate and grows outward, never by rendering
  // the whole graph: 3,039 roles and 13,939 competencies drawn at once is
  // not a view of anything.
  const onReady = useCallback(
    (handle: CanvasHandle) => {
      handleRef.current = handle
      if (seeded) return
      setSeeded(true)
      fetchCandidateGraph()
        .then((candidate) => {
          // Phase 2 added this flag so a position built from an older
          // resume is never presented as current. The roles page honours
          // it; drawing a whole map from stale edges without saying so
          // would be the same omission, only harder to notice.
          if (candidate.stale) {
            setStale(true)
          }
          return expand(
            { kind: "candidate", id: candidate.node_id, label: "You",
              detail: candidate.primary_domain, degree: null },
            true
          )
        })
        .catch((err) => {
          setNote(
            errorMessage(
              err,
              "No graph position yet — run the profile stage, then open Roles to build it."
            )
          )
        })
    },
    [expand, seeded]
  )

  useEffect(() => {
    const term = query.trim()
    if (term.length < 2) {
      setResults([])
      return
    }
    const t = window.setTimeout(() => {
      searchGraph(term).then(setResults).catch(() => setResults([]))
    }, 250)
    return () => window.clearTimeout(t)
  }, [query])

  const toggleKind = (kind: string) =>
    setHiddenKinds((prev) => {
      const next = new Set(prev)
      if (next.has(kind)) next.delete(kind)
      else next.add(kind)
      return next
    })

  return (
    <div className="flex flex-col gap-5">
      <header>
        <span className="block text-[0.7rem] tracking-[0.14em] uppercase text-brass-strong mb-1.5">
          Career multiverse
        </span>
        <h1 className="font-display text-[1.7rem] text-balance mb-2">
          How your skills connect to the world of work
        </h1>
        <p className="text-[0.92rem] text-text-dim max-w-[64ch]">
          One connected map over 3,039 occupations and 13,939 competencies. It opens on
          your own position and grows only where you ask it to — double-click a node to
          expand it. Every line is a real relation from the taxonomy or a mapping of
          ours, and the two are drawn differently.
        </p>
      </header>

      <div className="flex flex-wrap items-center gap-3">
        <input
          type="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Find a role or competency to open…"
          className="flex-1 min-w-[260px] bg-stone-raised border border-stone-line rounded px-3.5 py-2 text-[0.92rem] placeholder:text-text-dim focus:outline-none focus:border-brass/60"
        />
        <div className="flex items-center gap-1.5">
          {KINDS.map((k) => {
            const on = !hiddenKinds.has(k.key)
            return (
              <button
                key={k.key}
                type="button"
                onClick={() => toggleKind(k.key)}
                aria-pressed={on}
                className={`font-mono text-xs px-2.5 py-1.5 rounded border transition-colors ${
                  on
                    ? "border-brass/50 text-brass-strong"
                    : "border-stone-line text-text-dim line-through"
                }`}
              >
                {k.label}
              </button>
            )
          })}
        </div>
      </div>

      {results.length > 0 && (
        <Card className="p-2">
          <ul className="flex flex-col">
            {results.slice(0, 8).map((n) => (
              <li key={`${n.kind}:${n.id}`}>
                <button
                  type="button"
                  onClick={() => {
                    setQuery("")
                    setResults([])
                    expand(n, true)
                  }}
                  className="w-full text-left px-3 py-1.5 rounded hover:bg-stone flex items-baseline justify-between gap-3"
                >
                  <span className="text-[0.9rem]">{n.label}</span>
                  <span className="font-mono text-[0.7rem] text-text-dim shrink-0">
                    {n.kind}
                    {n.degree != null && n.degree > 0 ? ` · ${n.degree} roles` : ""}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </Card>
      )}

      {stale && (
        <Card className="p-4" accent="warn">
          <p className="text-[0.9rem] mb-2">
            Your profile has changed since this map was built, so the connections
            below reflect your previous resume.
          </p>
          <button
            type="button"
            onClick={() => {
              refreshCandidateGraph()
                .then((c) => {
                  setStale(false)
                  handleRef.current?.reset()
                  return expand(
                    { kind: "candidate", id: c.node_id, label: "You",
                      detail: c.primary_domain, degree: null },
                    true
                  )
                })
                .catch((err) =>
                  setNote(errorMessage(err, "Could not rebuild your position."))
                )
            }}
            className="font-mono text-xs text-brass-strong hover:underline"
          >
            Rebuild and redraw
          </button>
        </Card>
      )}

      {note && (
        <Card className="p-4" accent="warn">
          <p className="text-[0.9rem]">{note}</p>
        </Card>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-[1fr_340px] gap-5 items-start">
        <Card className="overflow-hidden">
          <div className="h-[560px] bg-stone">
            <MultiverseCanvas
              onSelect={(n) => {
                setSelected(n)
                if (!n) setExpansion(null)
              }}
              onExpandRequest={(n) => expand(n)}
              onReady={onReady}
              hiddenKinds={hiddenKinds}
            />
          </div>
          <div className="px-4 py-3 border-t border-stone-line">
            <MultiverseLegend />
          </div>
        </Card>

        <NodeInspector
          node={selected}
          expansion={expansion && selected && expansion.node.id === selected.id
            ? expansion
            : null}
          loading={loading}
          onExpand={(n) => expand(n)}
          onOpenRole={(id) => navigate(`/roles?open=${id}`)}
        />
      </div>
    </div>
  )
}
