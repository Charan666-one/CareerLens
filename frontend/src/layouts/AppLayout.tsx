import { Link, Outlet, useLocation } from "react-router-dom"
import StageTracker from "@/components/pipeline/StageTracker"
import Wordmark from "@/components/Wordmark"
import ScrollProgress from "@/components/motion/ScrollProgress"
import ThemeToggle from "@/components/ThemeToggle"
import SiteFooter from "@/components/SiteFooter"
import { useBootstrapAuth } from "@/hooks/useBootstrapAuth"
import { useAuthStore } from "@/store/auth"
import { logoutAndReset } from "@/store/session"

/**
 * Nine destinations in one undivided row was the problem: first they
 * overlapped, then they scrolled and clipped "Pathways" to "Pathv".
 * Either way the reader cannot see where they can go.
 *
 * They are three different kinds of thing, so they are shown as three.
 * What the pipeline produced about you; what you can explore in the
 * graph; what exists in the world right now. The grouping is the
 * information architecture made visible, not decoration — and it
 * happens to give every label room to sit at full width.
 */
const NAV_GROUPS: { label: string; links: { to: string; label: string }[] }[] = [
  {
    label: "Your analysis",
    links: [
      { to: "/", label: "Overview" },
      { to: "/roadmap", label: "Roadmap" },
      { to: "/jobs", label: "Jobs" },
    ],
  },
  {
    label: "Explore",
    links: [
      { to: "/roles", label: "Roles" },
      { to: "/multiverse", label: "Multiverse" },
      { to: "/discovery", label: "Discovery" },
      { to: "/pathways", label: "Pathways" },
    ],
  },
  {
    label: "Real world",
    links: [
      { to: "/opportunities", label: "Openings" },
      { to: "/alumni", label: "Journeys" },
    ],
  },
]

export default function AppLayout() {
  useBootstrapAuth()
  const user = useAuthStore((s) => s.user)
  const location = useLocation()
  const who = user?.name ?? user?.email ?? ""

  return (
    <div className="min-h-screen bg-stone text-text font-body">
      <ScrollProgress />

      <header className="sticky top-0 z-40 bg-ink text-ink-text">
        {/* Row one: who and where. Kept short so it never competes with
            the destinations below. */}
        <div className="mx-auto flex h-[58px] max-w-[1180px] items-center
                        justify-between gap-4 px-5 sm:px-8">
          <Link to="/" aria-label="CareerLens home" className="shrink-0">
            <Wordmark badge={28} type="text-[1.2rem]" onDark />
          </Link>

          <div className="flex shrink-0 items-center gap-2.5 text-[0.82rem]">
            {/* While `me()` is in flight the store has no user, and on a
                cold backend that lasts the better part of a minute. A
                "?" avatar beside a blank name for that long reads as
                broken, so the slot holds a quiet placeholder until the
                name actually arrives. */}
            {who ? (
              <span
                title={who}
                className="hidden max-w-[14rem] truncate text-ink-text-dim sm:inline"
              >
                {who}
              </span>
            ) : (
              <span
                aria-hidden="true"
                className="hidden h-3 w-24 animate-pulse rounded bg-ink-text-dim/25 sm:inline-block"
              />
            )}
            <ThemeToggle />
            <div
              className="flex h-[28px] w-[28px] shrink-0 items-center justify-center
                         rounded-full bg-ink-active font-body text-[0.76rem]
                         font-semibold text-ink-active-text"
              aria-label={who || undefined}
            >
              {who ? (
                who.slice(0, 1).toUpperCase()
              ) : (
                <span className="h-2.5 w-2.5 animate-pulse rounded-full bg-ink-active-text/40" />
              )}
            </div>
            <button
              onClick={logoutAndReset}
              className="ml-1 whitespace-nowrap rounded border border-ink-line
                         px-2.5 py-1 text-ink-text-dim transition-colors
                         hover:border-ink-text hover:text-ink-text"
            >
              Log out
            </button>
          </div>
        </div>

        {/* Row two: the destinations, in their three groups. Wraps
            rather than scrolls, so a label is never half-visible. */}
        <div className="border-t border-ink-line/40 bg-ink-raised">
          <nav
            aria-label="Sections"
            className="mx-auto flex max-w-[1180px] flex-wrap items-center
                       gap-x-7 gap-y-1 px-5 py-2 sm:px-8"
          >
            {NAV_GROUPS.map((group, gi) => (
              // Grouping is carried by proximity and a rule, not by a
              // caption. Captions were tried and cannot fit: the nav is
              // capped at the 1180px content width, so even at a
              // 1600px viewport they pushed the third group onto a
              // second row while the first was half empty. Tight gaps
              // inside a group and a wide gap between them say the same
              // thing in the space that exists.
              <div key={group.label} className="flex items-center gap-x-4">
                {gi > 0 && (
                  <span
                    aria-hidden="true"
                    className="hidden h-5 w-px bg-ink-line/70 md:block"
                  />
                )}
                <div
                  className="flex items-center gap-x-1"
                  role="group"
                  aria-label={group.label}
                >
                  {group.links.map((link) => {
                    const active = location.pathname === link.to
                    return (
                      <Link
                        key={link.to}
                        to={link.to}
                        aria-current={active ? "page" : undefined}
                        className={`whitespace-nowrap rounded-full px-3 py-1
                                    text-[0.85rem] transition-colors ${
                                      active
                                        ? "bg-ink-active font-semibold text-ink-active-text"
                                        : "text-ink-text-dim hover:bg-ink-active/10 hover:text-ink-text"
                                    }`}
                      >
                        {link.label}
                      </Link>
                    )
                  })}
                </div>
              </div>
            ))}
          </nav>
        </div>
      </header>

      <StageTracker />

      <main className="mx-auto max-w-[1180px] px-5 py-10 sm:px-8">
        <Outlet />
      </main>

      <SiteFooter />
    </div>
  )
}
