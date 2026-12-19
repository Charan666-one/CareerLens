import { Outlet } from "react-router-dom"

export default function AuthLayout() {
  return (
    <div className="min-h-screen bg-stone text-text font-body flex items-center justify-center px-6">
      <div className="w-full max-w-sm">
        {/* The logo is authored on a black ground it genuinely depends on - the
            cap, the wordmark and the tagline are white, and the swoosh carries
            a glow. Keying that ground out erases them against the light theme,
            so it is presented as its own dark plate instead. */}
        <img
          src="/logo-lockup.webp"
          alt="CareerLens — Discover. Plan. Upskill. Succeed."
          width={560}
          height={372}
          className="w-[260px] h-auto mx-auto mb-8 rounded"
        />
        <Outlet />
      </div>
    </div>
  )
}
