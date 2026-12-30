import Card from "@/components/ui/Card"
import Pill from "@/components/ui/Pill"
import type { Opportunity } from "@/services/graph"

function when(iso: string | null): string | null {
  if (!iso) return null
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? null : d.toLocaleDateString()
}

/**
 * One real posting.
 *
 * Three things here are obligations rather than decoration. The title
 * links to the original posting, because both feeds require that any
 * apply action leads to their URL. The source is credited, which is the
 * other condition of use. And the verified date is shown, because "this
 * job is real" without "as of when" is a weaker claim than it looks — a
 * posting is only known to exist as of the last time it was seen in its
 * feed.
 */
export default function OpportunityCard({ o }: { o: Opportunity }) {
  const verified = when(o.verified_at)
  const expires = when(o.expires_at)

  return (
    <Card className="p-4 flex flex-col gap-3">
      <div>
        <a
          href={o.source_url}
          target="_blank"
          rel="noopener noreferrer"
          className="font-display text-[1.125rem] leading-snug hover:text-brass-strong"
        >
          {o.title}
        </a>
        <p className="text-[0.84rem] text-text-dim mt-0.5">
          {[o.organisation, o.location, o.seniority, o.job_type]
            .filter(Boolean)
            .join(" · ")}
        </p>
        {o.salary_text && (
          <p className="text-[0.82rem] text-text-dim">{o.salary_text}</p>
        )}
      </div>

      {o.matched.length > 0 && (
        <div>
          <span className="block text-[0.68rem] tracking-[0.12em] uppercase text-text-dim mb-1.5">
            Wants what you have
          </span>
          <ul className="flex flex-wrap gap-1.5">
            {o.matched.map((m) => (
              <li key={m}>
                <Pill variant="matched">{m}</Pill>
              </li>
            ))}
          </ul>
        </div>
      )}

      {o.gaps.length > 0 && (
        <div>
          <span className="block text-[0.68rem] tracking-[0.12em] uppercase text-text-dim mb-1.5">
            Also wants
          </span>
          <ul className="flex flex-wrap gap-1.5">
            {o.gaps.slice(0, 6).map((g) => (
              <li key={g}>
                <Pill variant="missing">{g}</Pill>
              </li>
            ))}
          </ul>
        </div>
      )}

      <footer className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[0.74rem] text-text-dim border-t border-stone-line pt-2.5">
        <a
          href={o.source_url}
          target="_blank"
          rel="noopener noreferrer"
          className="text-brass-strong hover:underline"
        >
          {o.attribution} ↗
        </a>
        {verified && <span>Confirmed listed {verified}</span>}
        {expires && <span>Closes {expires}</span>}
      </footer>
    </Card>
  )
}
