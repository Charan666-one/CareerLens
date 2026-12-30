import { useCallback, useEffect, useState } from "react"
import ParallaxHero from '../components/motion/ParallaxHero'
import { useReveal } from '../components/motion/useReveal'
import OpportunityCard from "@/components/opportunities/OpportunityCard"
import Card from "@/components/ui/Card"
import { searchOpportunities, type OpportunitySearch } from "@/services/graph"

function errorMessage(err: unknown, fallback: string): string {
  const detail = (err as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
  if (typeof detail === "string") return detail
  if (detail && typeof detail === "object" && "message" in detail) {
    return String((detail as { message: unknown }).message)
  }
  return fallback
}

export default function Opportunities() {
  const [data, setData] = useState<OpportunitySearch | null>(null)
  const [loading, setLoading] = useState(false)
  const [note, setNote] = useState<string | null>(null)

  const run = useCallback(() => {
    setLoading(true)
    setNote(null)
    searchOpportunities(12)
      .then(setData)
      .catch((err) =>
        setNote(
          errorMessage(
            err,
            "Could not search opportunities. Build your graph position on the Multiverse first."
          )
        )
      )
      .finally(() => setLoading(false))
  }, [])

  useEffect(() => {
    run()
  }, [run])

  // Re-run when the data lands, so cards mounted after the
  // first pass are observed too.
  useReveal()

  return (
    <div className="-mx-5 -mt-10 sm:-mx-8">
      <ParallaxHero eyebrow="Opportunities" title="Real openings that want what you have">
        Every posting here is a live listing from a public job feed, matched against your competencies rather than your keywords. Each one links back to its source, and says when it was last confirmed listed.
      </ParallaxHero>

      <div className="reveal-group mx-auto max-w-6xl px-5 py-10 sm:px-8 flex flex-col gap-6">

      {data?.stale && (
        <Card className="p-4" accent="warn">
          <p className="text-[0.9rem]">
            Your profile has changed since your graph position was built, so these
            matches reflect your previous resume. Rebuild it on the Multiverse to
            re-match.
          </p>
        </Card>
      )}

      {note && (
        <Card className="p-4" accent="warn">
          <p className="text-[0.9rem]">{note}</p>
        </Card>
      )}

      {loading && <p className="text-sm text-text-dim">Matching postings…</p>}

      {data && (
        <>
          <p className="text-[0.8rem] text-text-dim">
            {data.results.length} of {data.total_stored} stored postings. Listings are
            fetched on a schedule, not on demand — the feeds ask for that, and a
            posting is only ever shown with the date it was last seen.
          </p>
          {data.results.length === 0 ? (
            <Card className="p-5">
              <p className="text-[0.9rem] text-text-dim">
                Nothing in the current feed wants the competencies on your profile.
                That is a statement about today's listings, not about you — the feeds
                are remote-work focused and refresh daily.
              </p>
            </Card>
          ) : (
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
              {data.results.map((o) => (
                <OpportunityCard key={o.id} o={o} />
              ))}
            </div>
          )}
        </>
      )}
      </div>
    </div>
  )
}
