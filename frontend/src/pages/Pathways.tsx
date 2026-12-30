import { useCallback, useEffect, useState } from "react"
import ParallaxHero from '../components/motion/ParallaxHero'
import { useReveal } from '../components/motion/useReveal'
import { useSearchParams } from "react-router-dom"
import Card from "@/components/ui/Card"
import {
  fetchPathways,
  searchGraph,
  simulatePathways,
  type GraphNode,
  type PathwayResult,
  type Route,
} from "@/services/graph"

function errorMessage(err: unknown, fallback: string): string {
  const detail = (err as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
  if (typeof detail === "string") return detail
  if (detail && typeof detail === "object" && "message" in detail) {
    return String((detail as { message: unknown }).message)
  }
  return fallback
}

function RouteCard({ route, simulated }: { route: Route; simulated: boolean }) {
  return (
    <Card
      className={`p-4 ${simulated ? "border-dashed border-brass/60" : ""}`}
      accent={route.kind === "direct" ? "none" : "good"}
    >
      <div className="flex items-baseline justify-between gap-3 mb-3">
        <span className="text-[0.68rem] tracking-[0.14em] uppercase text-brass-strong">
          {route.kind === "direct" ? "Straight there" : "Through a stepping stone"}
        </span>
        <span className="font-mono text-[0.72rem] text-text-dim">
          {route.total_missing} to learn in total
        </span>
      </div>

      <ol className="flex flex-col gap-3">
        {route.steps.map((s, i) => (
          <li key={s.occupation_id + i} className="flex gap-3">
            <span className="font-mono text-[0.72rem] text-text-dim mt-0.5 shrink-0">
              {i + 1}
            </span>
            <div className="min-w-0">
              <span className="block text-[0.95rem]">{s.title}</span>
              <span className="block text-[0.78rem] text-text-dim">
                {s.effort.describe}
              </span>
              {s.remaining_after > 0 && (
                <span className="block text-[0.78rem] text-text-dim mt-0.5">
                  A real job in its own right — and only {s.remaining_after} areas
                  remain to the target from here.
                </span>
              )}
            </div>
          </li>
        ))}
      </ol>
    </Card>
  )
}

export default function Pathways() {
  const [params, setParams] = useSearchParams()
  const [query, setQuery] = useState("")
  const [results, setResults] = useState<GraphNode[]>([])
  const [data, setData] = useState<PathwayResult | null>(null)
  const [note, setNote] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)

  // Competencies the user is pretending to have. Held apart from
  // anything real, so nothing can confuse the two.
  const [hypothetical, setHypothetical] = useState<GraphNode[]>([])
  const [simQuery, setSimQuery] = useState("")
  const [simResults, setSimResults] = useState<GraphNode[]>([])

  const load = useCallback(
    (targetId: string, extra: GraphNode[]) => {
      setLoading(true)
      setNote(null)
      const call = extra.length
        ? simulatePathways(targetId, extra.map((c) => c.id), 3)
        : fetchPathways(targetId, 3)
      call
        .then(setData)
        .catch((err) =>
          setNote(
            errorMessage(
              err,
              "Could not build pathways. Build your graph position on the Multiverse first."
            )
          )
        )
        .finally(() => setLoading(false))
    },
    []
  )

  useEffect(() => {
    const t = params.get("target")
    if (t) load(t, hypothetical)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [params, hypothetical])

  useEffect(() => {
    const term = query.trim()
    if (term.length < 2) return setResults([])
    const h = window.setTimeout(
      () => searchGraph(term, "occupation").then(setResults).catch(() => setResults([])),
      250
    )
    return () => window.clearTimeout(h)
  }, [query])

  useEffect(() => {
    const term = simQuery.trim()
    if (term.length < 2) return setSimResults([])
    const h = window.setTimeout(
      () => searchGraph(term, "competency").then(setSimResults).catch(() => setSimResults([])),
      250
    )
    return () => window.clearTimeout(h)
  }, [simQuery])

  // Re-run when the data lands, so cards mounted after the
  // first pass are observed too.
  useReveal()

  return (
    <div className="-mx-5 -mt-10 sm:-mx-8">
      <ParallaxHero eyebrow="Pathways" title="How you could get from here to there">
        Pick a role you want. A staged route usually costs more in total than going straight at it — the point is that each stop is a job you could actually hold, with a smaller gap left from there.
      </ParallaxHero>

      <div className="reveal-group mx-auto max-w-6xl px-5 py-10 sm:px-8 flex flex-col gap-6">

      <input
        type="search"
        value={query}
        onChange={(e) => setQuery(e.target.value)}
        placeholder="Which role do you want to reach?"
        className="w-full bg-stone-raised border border-stone-line rounded px-4 py-2.5 text-[0.95rem] placeholder:text-text-dim focus:outline-none focus:border-brass/60"
      />
      {results.length > 0 && (
        <Card className="p-2">
          <ul>
            {results.slice(0, 6).map((n) => (
              <li key={n.id}>
                <button
                  type="button"
                  onClick={() => {
                    setQuery("")
                    setResults([])
                    setParams({ target: n.id }, { replace: true })
                  }}
                  className="w-full text-left px-3 py-1.5 rounded hover:bg-stone text-[0.92rem]"
                >
                  {n.label}
                </button>
              </li>
            ))}
          </ul>
        </Card>
      )}

      {note && (
        <Card className="p-4" accent="warn">
          <p className="text-[0.9rem]">{note}</p>
        </Card>
      )}
      {loading && <p className="text-sm text-text-dim">Working out routes…</p>}

      {data && (
        <>
          {/*
            The simulation notice is deliberately loud and sits above
            everything it affects. A "what if" that reads like a fact is
            worse than not offering one, so this never renders quietly.
          */}
          {data.simulated && (
            <Card className="p-4 border-dashed border-brass" accent="warn">
              <p className="text-[0.9rem] mb-2">
                <strong>Simulated.</strong> These routes assume you have learned{" "}
                {data.simulated_competencies.join(", ")}. You have not — nothing
                below is a record of your actual position.
              </p>
              <button
                type="button"
                onClick={() => setHypothetical([])}
                className="font-mono text-xs text-brass-strong hover:underline"
              >
                Clear the simulation
              </button>
            </Card>
          )}

          <div>
            <h2 className="font-display text-xl mb-1">{data.target_title}</h2>
            <p className="text-[0.86rem] text-text-dim">
              {data.direct_missing.length} knowledge areas you do not yet hold.
            </p>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            {data.routes.map((r, i) => (
              <RouteCard key={i} route={r} simulated={data.simulated} />
            ))}
          </div>

          <Card className="p-4">
            <span className="block text-[0.68rem] tracking-[0.14em] uppercase text-brass-strong mb-2">
              What if I learned something?
            </span>
            <input
              type="search"
              value={simQuery}
              onChange={(e) => setSimQuery(e.target.value)}
              placeholder="Add a competency hypothetically…"
              className="w-full bg-stone border border-stone-line rounded px-3 py-2 text-[0.9rem] placeholder:text-text-dim focus:outline-none focus:border-brass/60"
            />
            {simResults.length > 0 && (
              <ul className="mt-2">
                {simResults.slice(0, 5).map((c) => (
                  <li key={c.id}>
                    <button
                      type="button"
                      onClick={() => {
                        setSimQuery("")
                        setSimResults([])
                        setHypothetical((prev) =>
                          prev.some((p) => p.id === c.id) ? prev : [...prev, c]
                        )
                      }}
                      className="w-full text-left px-2 py-1.5 rounded hover:bg-stone text-[0.88rem]"
                    >
                      {c.label}
                    </button>
                  </li>
                ))}
              </ul>
            )}
            {hypothetical.length > 0 && (
              <ul className="flex flex-wrap gap-2 mt-3">
                {hypothetical.map((c) => (
                  <li key={c.id}>
                    {/* Dashed, never solid: the same treatment the
                        simulation banner uses, so a hypothetical is
                        recognisable wherever it appears. */}
                    <span className="font-mono text-xs px-2.5 py-0.5 rounded-full border border-dashed border-brass text-brass-strong">
                      {c.label} · simulated
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </>
      )}
      </div>
    </div>
  )
}
