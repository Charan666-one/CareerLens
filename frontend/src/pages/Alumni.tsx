import { useEffect, useState } from 'react'
import api from '../services/api'
import ParallaxHero from '../components/motion/ParallaxHero'
import { useReveal } from '../components/motion/useReveal'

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

  // Re-run once the data lands, so cards mounted after the first pass
  // are observed too.
  useReveal()

  return (
    <div className="-mx-5 -mt-10 sm:-mx-8">
      <ParallaxHero eyebrow="Professional network" title="Career journeys">
        Moves real people have made, in their own words. Everything here was
        contributed by someone who chose to share it, and can be withdrawn by
        them at any time.
      </ParallaxHero>

      <div className="mx-auto max-w-6xl px-5 py-10 sm:px-8">
        {error && (
          <p className="reveal rounded border border-warn/40 bg-warn/10 px-4 py-3
                        text-sm text-warn">
            {error}
          </p>
        )}

        {!error && !data && (
          <p className="text-sm text-text-dim">Loading…</p>
        )}

        {/* An empty list on its own reads as a failed request, so the
            empty state says what is actually true. */}
        {data && data.journeys.length === 0 && (
          <div className="reveal relative overflow-hidden rounded-lg border
                          border-dashed border-stone-line bg-stone-raised p-7">
            <div
              aria-hidden="true"
              className="pointer-events-none absolute inset-y-0 left-0 w-1 bg-orange/60"
            />
            <p className="prose-serif text-text">
              {data.message ?? 'No journeys yet.'}
            </p>
            <p className="mt-3 max-w-xl text-sm text-text-dim">
              Nothing is generated here. Until people contribute their own
              history, this stays empty — and the rest of CareerLens works
              without it.
            </p>
          </div>
        )}

        {data && data.journeys.length > 0 && (
          <>
            <p className="reveal mb-5 font-body text-[0.72rem] uppercase
                          tracking-[0.18em] text-text-dim">
              {data.network_size} documented{' '}
              {data.network_size === 1 ? 'move' : 'moves'}
            </p>
            <ul className="space-y-4">
              {data.journeys.map((j, i) => (
                <li
                  key={j.transition_id}
                  className="reveal group relative overflow-hidden rounded-lg
                             border border-stone-line bg-stone-raised p-5
                             transition-colors hover:border-orange/60"
                  // A short stagger so a list reads as arriving rather
                  // than snapping in all at once. Capped, because a
                  // long list would otherwise keep the reader waiting.
                  style={{ transitionDelay: `${Math.min(i, 6) * 55}ms` }}
                >
                  <div
                    aria-hidden="true"
                    className="pointer-events-none absolute inset-y-0 left-0 w-1
                               bg-orange/70 opacity-70 transition-opacity
                               group-hover:opacity-100"
                  />
                  <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-2">
                    <p className="h-card text-text">
                      {j.from_title}{' '}
                      <span className="text-brass">→</span> {j.to_title}
                    </p>
                    {/* Provenance is shown, never implied. A contributed
                        claim must not be able to read as a checked one. */}
                    <span
                      className={`shrink-0 rounded-full px-2.5 py-0.5 font-body
                                  text-[0.68rem] uppercase tracking-[0.1em] ${
                                    j.verification_status === 'verified'
                                      ? 'bg-good/15 text-good'
                                      : 'border border-dashed border-stone-line text-text-dim'
                                  }`}
                    >
                      {j.verification_status === 'verified'
                        ? 'verified'
                        : 'contributed, not verified'}
                    </span>
                  </div>
                  <p className="mt-1.5 font-body text-xs text-text-dim">
                    {j.display_name}
                    {j.headline ? ` · ${j.headline}` : ''}
                    {j.years_between ? ` · about ${j.years_between} years` : ''}
                  </p>
                  {j.note && (
                    <p className="prose-serif mt-3 text-text">{j.note}</p>
                  )}
                </li>
              ))}
            </ul>
          </>
        )}
      </div>
    </div>
  )
}
