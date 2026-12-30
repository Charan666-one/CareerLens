import { Link, Outlet, useLocation } from "react-router-dom"
import StageTracker from "@/components/pipeline/StageTracker"
import Wordmark from "@/components/Wordmark"
import ScrollProgress from "@/components/motion/ScrollProgress"
import { useBootstrapAuth } from "@/hooks/useBootstrapAuth"
import { useAuthStore } from "@/store/auth"
import { logoutAndReset } from "@/store/session"

const NAV_LINKS = [
  { to: "/", label: "Overview" },
  { to: "/jobs", label: "Jobs" },
  { to: "/roadmap", label: "Roadmap" },
  { to: "/roles", label: "Roles" },
  { to: "/multiverse", label: "Multiverse" },
  { to: "/discovery", label: "Discovery" },
  { to: "/opportunities", label: "Openings" },
  { to: "/alumni", label: "Journeys" },
  { to: "/pathways", label: "Pathways" },
]

export default function AppLayout() {
  useBootstrapAuth()
  const user = useAuthStore((s) => s.user)
  const location = useLocation()
  const who = user?.name ?? user?.email ?? ""

  return (
    <div className="min-h-screen bg-stone text-text font-body">
      <ScrollProgress />

      {/* Sticky, because the nav is the only way between nine pages and
       * scrolling away from it on a long page made it unreachable. */}
      <header className="sticky top-0 z-40 bg-ink/95 text-ink-text backdrop-blur
                         supports-[backdrop-filter]:bg-ink/80 border-b border-ink-line">
        <nav className="mx-auto flex h-[68px] max-w-[1180px] items-center gap-5 px-5 sm:px-8">
          {/* shrink-0 on both ends: previously nothing could shrink, so
           * at a narrow width the wordmark ran into the first link and
           * "Pathways" ran into the user's name. */}
          <Link to="/" aria-label="CareerLens home" className="shrink-0">
            <Wordmark badge={30} type="text-[1.28rem]" />
          </Link>

          {/* The middle is allowed to shrink and scroll. Nine links will
           * not fit beside a long name on a laptop, and overflowing is
           * better than overlapping. */}
          <div
            className="-mb-px flex min-w-0 flex-1 gap-6 overflow-x-auto
                       text-[0.86rem] [scrollbar-width:none]
                       [&::-webkit-scrollbar]:hidden"
          >
            {NAV_LINKS.map((link) => {
              const active = location.pathname === link.to
              return (
                <Link
                  key={link.to}
                  to={link.to}
                  aria-current={active ? "page" : undefined}
                  className={`shrink-0 whitespace-nowrap border-b-2 pb-1.5 pt-1
                              transition-colors ${
                                active
                                  ? "border-brass text-brass"
                                  : "border-transparent text-ink-text-dim hover:text-ink-text"
                              }`}
                >
                  {link.label}
                </Link>
              )
            })}
          </div>

          <div className="flex shrink-0 items-center gap-2.5 text-[0.84rem] text-ink-text-dim">
            {/* Truncated with the full value in the title: a long name
             * used to push the whole row apart. Hidden below `sm`,
             * where the avatar already identifies the account. */}
            <span
              title={who}
              className="hidden max-w-[11rem] truncate sm:inline"
            >
              {who}
            </span>
            <div
              className="flex h-[30px] w-[30px] shrink-0 items-center justify-center
                         rounded-full bg-gradient-to-br from-brass to-brass-strong
                         font-body text-[0.78rem] font-semibold text-[#1a1207]"
            >
              {(who || "?").slice(0, 1).toUpperCase()}
            </div>
            <button
              onClick={logoutAndReset}
              className="ml-1 whitespace-nowrap underline underline-offset-2 hover:text-ink-text"
            >
              Log out
            </button>
          </div>
        </nav>
      </header>

      <StageTracker />

      <main className="mx-auto max-w-[1180px] px-5 py-10 sm:px-8">
        <Outlet />
      </main>
    </div>
  )
}
