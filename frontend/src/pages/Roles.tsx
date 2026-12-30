import { useCallback, useEffect, useState } from "react"
import ParallaxHero from '../components/motion/ParallaxHero'
import { useReveal } from '../components/motion/useReveal'
import { useSearchParams } from "react-router-dom"
import RoleDetailPanel from "@/components/graph/RoleDetailPanel"
import Card from "@/components/ui/Card"
import EmptyState from "@/components/ui/EmptyState"
import Pill from "@/components/ui/Pill"
import {
  fetchCandidateGraph,
  fetchRole,
  refreshCandidateGraph,
  searchRoles,
  type CandidateGraph,
  type RoleDetail,
  type RoleSummary,
} from "@/services/graph"

function errorMessage(err: unknown, fallback: string): string {
  const detail = (err as { response?: { data?: { detail?: unknown } } })?.response?.data
    ?.detail
  if (typeof detail === "string") return detail
  if (detail && typeof detail === "object" && "message" in detail) {
    return String((detail as { message: unknown }).message)
  }
  return fallback
}

export default function Roles() {
  const [searchParams, setSearchParams] = useSearchParams()
  const [query, setQuery] = useState("")
  const [results, setResults] = useState<RoleSummary[]>([])
  const [searching, setSearching] = useState(false)
  const [role, setRole] = useState<RoleDetail | null>(null)
  const [roleError, setRoleError] = useState<string | null>(null)
  const [candidate, setCandidate] = useState<CandidateGraph | null>(null)
  const [candidateNote, setCandidateNote] = useState<string | null>(null)
  const [rebuilding, setRebuilding] = useState(false)

  // The panel highlights which of *your* competencies reach a role, so the
  // candidate's graph position has to exist before a role is opened. A 409
  // here is the documented "no profile yet" answer, not a failure.
  useEffect(() => {
    let cancelled = false
    fetchCandidateGraph()
      .then((data) => !cancelled && setCandidate(data))
      .catch((err) => {
        if (cancelled) return
        setCandidateNote(
          errorMessage(err, "Could not load your graph position.")
        )
      })
    return () => {
      cancelled = true
    }
  }, [])

  useEffect(() => {
    const term = query.trim()
    if (term.length < 2) {
      setResults([])
      return
    }
    // Debounced: 3,039 roles behind an ILIKE, and a keystroke per request
    // would make the list flicker between stale answers.
    setSearching(true)
    const handle = window.setTimeout(() => {
      searchRoles(term)
        .then(setResults)
        .catch(() => setResults([]))
        .finally(() => setSearching(false))
    }, 250)
    return () => window.clearTimeout(handle)
  }, [query])

  const openRole = useCallback((id: string) => {
    setRoleError(null)
    fetchRole(id)
      .then((data) => {
        setRole(data)
        window.scrollTo({ top: 0, behavior: "smooth" })
      })
      .catch((err) => setRoleError(errorMessage(err, "Could not load that role.")))
  }, [])

  // The Multiverse links here as /roles?open=<id>. Without this the
  // button opened an empty page, which is worse than not offering it:
  // the control advertised an action it did not perform.
  useEffect(() => {
    const wanted = searchParams.get("open")
    if (!wanted) return
    openRole(wanted)
    // Clear it so a later reload or back-navigation does not keep
    // re-opening the same role over whatever the user moved on to.
    const next = new URLSearchParams(searchParams)
    next.delete("open")
    setSearchParams(next, { replace: true })
  }, [searchParams, openRole, setSearchParams])

  const buildPosition = useCallback(() => {
    setRebuilding(true)
    refreshCandidateGraph()
      .then((data) => {
        setCandidate(data)
        setCandidateNote(null)
        if (role) openRole(role.id)
      })
      .catch((err) =>
        setCandidateNote(errorMessage(err, "Could not build your graph position."))
      )
      .finally(() => setRebuilding(false))
  }, [role, openRole])

  // Re-run when the data lands, so cards mounted after the
  // first pass are observed too.
  useReveal()

  return (
    <div className="-mx-5 -mt-10 sm:-mx-8">
      <ParallaxHero eyebrow="Career landscape" title="What a role actually involves">
        3,039 occupations from the ESCO taxonomy, each with the competencies it requires and the ones it merely prefers. Search for one, and the panel marks which of your own skills reach it.
      </ParallaxHero>

      <div className="reveal-group mx-auto max-w-6xl px-5 py-10 sm:px-8 flex flex-col gap-9">

      <section>
        <label htmlFor="role-search" className="sr-only">
          Search roles
        </label>
        <input
          id="role-search"
          type="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search roles — try “data”, “embedded”, “vision”"
          className="w-full bg-stone-raised border border-stone-line rounded px-4 py-2.5 text-[0.95rem] placeholder:text-text-dim focus:outline-none focus:border-brass/60"
        />

        {searching && <p className="text-sm text-text-dim mt-2">Searching…</p>}

        {!searching && query.trim().length >= 2 && results.length === 0 && (
          <p className="text-sm text-text-dim mt-2">
            No role matches “{query.trim()}”. The taxonomy may name it differently —
            there is no “machine learning engineer”, for instance, but there is an
            “artificial intelligence engineer”.
          </p>
        )}

        {results.length > 0 && (
          <ul className="mt-3 flex flex-col gap-1">
            {results.map((r) => (
              <li key={r.id}>
                <button
                  type="button"
                  onClick={() => openRole(r.id)}
                  className="w-full text-left py-2 px-3 -mx-3 rounded hover:bg-stone transition-colors"
                >
                  <span className="text-[0.95rem]">{r.title}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>

      {/*
        The rebuild control is always available, not only after a failed
        fetch. Uploading a new resume rewrites the profile but leaves this
        node untouched, so the highlights below would keep answering from
        the previous resume with no way to correct them from this page.
        When the API can tell that has happened, say so rather than leaving
        it to the user to suspect it.
      */}
      {(candidateNote || candidate?.stale) && (
        <Card className="p-4" accent="warn">
          <p className="text-[0.9rem] mb-2">
            {candidateNote ??
              "Your profile has changed since these matches were built, so they " +
                "reflect your previous resume."}
          </p>
          <button
            type="button"
            onClick={buildPosition}
            disabled={rebuilding}
            className="font-mono text-xs text-brass-strong hover:underline disabled:opacity-50"
          >
            {rebuilding
              ? "Rebuilding…"
              : candidateNote
                ? "Build my graph position"
                : "Rebuild from my current profile"}
          </button>
        </Card>
      )}

      {candidate && candidate.unmapped_skills.length > 0 && (
        <Card className="p-4">
          <p className="text-[0.86rem] text-text-dim mb-2">
            {candidate.unmapped_skills.length} of your skills have no equivalent in the
            taxonomy, so they cannot be matched against a role. They are not lost — the
            taxonomy simply describes what people do rather than the tools they use.
          </p>
          <ul className="flex flex-wrap gap-2">
            {candidate.unmapped_skills.map((name) => (
              <li key={name}>
                <Pill variant="neutral">{name}</Pill>
              </li>
            ))}
          </ul>
        </Card>
      )}

      {roleError && <p className="text-warn text-sm">{roleError}</p>}

      {role ? (
        <RoleDetailPanel role={role} onOpenRole={openRole} />
      ) : (
        <EmptyState
          title="No role open"
          message="Search above and pick a role to see what the work involves."
        />
      )}
      </div>
    </div>
  )
}
