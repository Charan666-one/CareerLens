import { useEffect, useState } from 'react'
import api from '../services/api'

type Journey = {
  transition_id: string
  display_name: string
  headline: string | null
  from_title: string
  to_title: string
  years_between: number | null
  note: string | null
  verification_status: string
  provenance: string
}

type DiscoverResponse = {
  journeys: Journey[]
  network_size: number
  message: string | null
}

export default function Alumni() {
  const [data, setData] = useState<DiscoverResponse | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    api
      .get<DiscoverResponse>('/api/alumni/discover')
      .then((r) => setData(r.data))
      .catch(() => setError('Could not load journeys.'))
  }, [])

  if (error) return <p className="text-sm text-rust">{error}</p>
  if (!data) return <p className="text-sm text-ink/50">Loading…</p>

  return (
    <div className="space-y-6">
      <header>
        <h1 className="font-serif text-2xl text-ink">Career journeys</h1>
        <p className="mt-1 max-w-2xl text-sm text-ink/60">
          Moves real people have made, in their own words. Everything here
          was contributed by someone who chose to share it, and can be
          withdrawn by them at any time.
        </p>
      </header>

      {/* An empty list on its own reads as a failed request, so the
          empty state says what is actually true. */}
      {data.journeys.length === 0 ? (
        <div className="rounded-lg border border-dashed border-ink/20 p-6">
          <p className="text-sm text-ink/70">
            {data.message ?? 'No journeys yet.'}
          </p>
          <p className="mt-2 text-xs text-ink/50">
            Nothing is generated here. Until people contribute their own
            history, this stays empty — and the rest of CareerLens works
            without it.
          </p>
        </div>
      ) : (
        <ul className="space-y-3">
          {data.journeys.map((j) => (
            <li
              key={j.transition_id}
              className="rounded-lg border border-ink/10 bg-paper p-4"
            >
              <div className="flex items-baseline justify-between gap-3">
                <p className="font-medium text-ink">
                  {j.from_title} → {j.to_title}
                </p>
                {/* Provenance is shown, never implied. A contributed
                    claim must not be able to read as a checked one. */}
                <span
                  className={`shrink-0 rounded-full px-2 py-0.5 text-[11px] ${
                    j.verification_status === 'verified'
                      ? 'bg-moss/15 text-moss'
                      : 'border border-dashed border-ink/25 text-ink/55'
                  }`}
                >
                  {j.verification_status === 'verified'
                    ? 'verified'
                    : 'contributed, not verified'}
                </span>
              </div>
              <p className="mt-1 text-xs text-ink/55">
                {j.display_name}
                {j.headline ? ` · ${j.headline}` : ''}
                {j.years_between ? ` · about ${j.years_between} years` : ''}
              </p>
              {j.note && (
                <p className="mt-2 text-sm text-ink/70">{j.note}</p>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
