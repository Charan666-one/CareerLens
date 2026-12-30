import { useCallback, useEffect, useState } from "react"
import ParallaxHero from '../components/motion/ParallaxHero'
import { useReveal } from '../components/motion/useReveal'
import { useNavigate } from "react-router-dom"
import Card from "@/components/ui/Card"
import Pill from "@/components/ui/Pill"
import {
  explainSuggestion,
  runDiscovery,
  type DiscoveryResult,
  type Explanation,
  type Suggestion,
} from "@/services/graph"

const BANDS: { key: keyof DiscoveryResult; label: string; blurb: string }[] = [
  {
    key: "closely_related",
    label: "Closely related",
    blurb: "Roles doing much the same work as the ones you already match most closely.",
  },
  {
    key: "adjacent",
    label: "Adjacent",
    blurb: "Related work, but not the same job — a step sideways rather than along.",
  },
  {
    key: "unexpected",
    // Not "unexpected" in the user's words. The band means the work
    // overlaps least with their closest matches, which is a different
    // claim from the suggestion being surprising.
    label: "Further afield",
    blurb:
      "Work that overlaps least with your closest matches, but still wants something " +
      "distinctive you have. Only shown when that link is genuinely uncommon.",
  },
]

function errorMessage(err: unknown, fallback: string): string {
  const detail = (err as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
  if (typeof detail === "string") return detail
  if (detail && typeof detail === "object" && "message" in detail) {
    return String((detail as { message: unknown }).message)
  }
  return fallback
}

function SuggestionRow({
  s,
  selected,
  onSelect,
  onOpen,
}: {
  s: Suggestion
  selected: boolean
  onSelect: () => void
  onOpen: () => void
}) {
  return (
    <li>
      <button
        type="button"
        onClick={onSelect}
        className={`w-full text-left px-3 py-2.5 rounded border transition-colors ${
          selected ? "border-brass/60 bg-stone" : "border-transparent hover:bg-stone"
        }`}
      >
        <div className="flex items-baseline justify-between gap-3">
          <span className="text-[0.95rem]">{s.title}</span>
          <span className="font-mono text-[0.7rem] text-text-dim shrink-0">
            {s.shared_count} shared
          </span>
        </div>
        {/*
          The anchor is the reason this row is here at all, so it is shown
          on the row rather than hidden behind the explanation panel.
        */}
        {s.anchor_label && (
          <span className="block text-[0.76rem] text-text-dim mt-0.5">
            via {s.anchor_label} — wanted by {s.anchor_degree}{" "}
            {s.anchor_degree === 1 ? "role" : "roles"}
          </span>
        )}
      </button>
      {selected && (
        <button
          type="button"
          onClick={onOpen}
          className="ml-3 mb-1 font-mono text-[0.7rem] text-brass-strong hover:underline"
        >
          Open role detail →
        </button>
      )}
    </li>
  )
}

export default function Discovery() {
  const navigate = useNavigate()
  const [result, setResult] = useState<DiscoveryResult | null>(null)
  const [loading, setLoading] = useState(false)
  const [note, setNote] = useState<string | null>(null)
  const [selected, setSelected] = useState<Suggestion | null>(null)
  const [explanation, setExplanation] = useState<Explanation | null>(null)
  const [explaining, setExplaining] = useState(false)

  const run = useCallback(() => {
    setLoading(true)
    setNote(null)
    runDiscovery(5)
      .then((data) => {
        setResult(data)
        setSelected(null)
        setExplanation(null)
      })
      .catch((err) =>
        setNote(
          errorMessage(
            err,
            "Could not run discovery. Build your graph position on the Multiverse first."
          )
        )
      )
      .finally(() => setLoading(false))
  }, [])

  useEffect(() => {
    run()
  }, [run])

  useEffect(() => {
    if (!selected) {
      setExplanation(null)
      return
    }
    setExplaining(true)
    explainSuggestion(selected.id)
      .then(setExplanation)
      .catch(() => setExplanation(null))
      .finally(() => setExplaining(false))
  }, [selected])

  // Re-run when the data lands, so cards mounted after the
  // first pass are observed too.
  useReveal()

  return (
    <div className="-mx-5 -mt-10 sm:-mx-8">
      <ParallaxHero eyebrow="Discovery" title="Where your competencies could take you">
        Suggestions in three bands, ranked by how distinctive the competencies you share are — not by how many. Every one can be traced back to the specific relations it rests on.
      </ParallaxHero>

      <div className="reveal-group mx-auto max-w-6xl px-5 py-10 sm:px-8 flex flex-col gap-6">

      {result?.stale && (
        <Card className="p-4" accent="warn">
          <p className="text-[0.9rem]">
            Your profile has changed since your graph position was built, so these
            suggestions were ranked from your previous resume. Rebuild it on the
            Multiverse to re-rank them.
          </p>
        </Card>
      )}

      {note && (
        <Card className="p-4" accent="warn">
          <p className="text-[0.9rem]">{note}</p>
        </Card>
      )}

      {result && (
        <p className="text-[0.8rem] text-text-dim">
          Scored {result.considered} roles that share at least two of your
          competencies.
          {result.dropped_unanchored > 0 && (
            <>
              {" "}
              {result.dropped_unanchored} further-afield roles were set aside because
              they shared only competencies that most roles want — a link like that
              connects almost anything to anything.
            </>
          )}
        </p>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-[1fr_360px] gap-5 items-start">
        <div className="flex flex-col gap-5">
          {loading && <p className="text-sm text-text-dim">Scoring roles…</p>}
          {result &&
            BANDS.map(({ key, label, blurb }) => {
              const items = result[key] as Suggestion[]
              return (
                <section key={key}>
                  <h2 className="font-display text-lg mb-1">{label}</h2>
                  <p className="text-[0.82rem] text-text-dim mb-2 max-w-[58ch]">
                    {blurb}
                  </p>
                  {items.length === 0 ? (
                    <p className="text-[0.84rem] text-text-dim italic">
                      Nothing qualified for this band.
                    </p>
                  ) : (
                    <ul className="flex flex-col gap-0.5">
                      {items.map((s) => (
                        <SuggestionRow
                          key={s.id}
                          s={s}
                          selected={selected?.id === s.id}
                          onSelect={() => setSelected(s)}
                          onOpen={() => navigate(`/roles?open=${s.occupation_id}`)}
                        />
                      ))}
                    </ul>
                  )}
                </section>
              )
            })}
        </div>

        <Card className="p-5">
          {!selected && (
            <p className="text-[0.88rem] text-text-dim">
              Pick a suggestion to see exactly why it appeared — the competencies it
              rests on, how uncommon they are, and what the score was built from.
            </p>
          )}
          {selected && explaining && (
            <p className="text-sm text-text-dim">Assembling the explanation…</p>
          )}
          {explanation && (
            <div className="flex flex-col gap-4">
              <div>
                <span className="block text-[0.68rem] tracking-[0.14em] uppercase text-brass-strong mb-1">
                  {explanation.band_label}
                </span>
                <h3 className="font-display text-lg leading-snug">
                  {explanation.title}
                </h3>
              </div>

              <ul className="flex flex-col gap-2">
                {explanation.reasons.map((r) => (
                  <li key={r} className="text-[0.86rem] leading-relaxed">
                    {r}
                  </li>
                ))}
              </ul>

              <div>
                <span className="block text-[0.7rem] tracking-[0.12em] uppercase text-text-dim mb-1.5">
                  Shared competencies
                </span>
                <ul className="flex flex-wrap gap-1.5">
                  {explanation.shared.map((c) => (
                    <li key={c.id}>
                      <Pill variant={c.wanted_by_roles <= 20 ? "matched" : "neutral"}>
                        {c.label} · {c.wanted_by_roles}
                      </Pill>
                    </li>
                  ))}
                </ul>
              </div>

              {explanation.caveats.length > 0 && (
                <div className="border-t border-stone-line pt-3">
                  {explanation.caveats.map((c) => (
                    <p key={c} className="text-[0.78rem] text-text-dim mb-1.5">
                      {c}
                    </p>
                  ))}
                </div>
              )}
            </div>
          )}
        </Card>
      </div>
      </div>
    </div>
  )
}
