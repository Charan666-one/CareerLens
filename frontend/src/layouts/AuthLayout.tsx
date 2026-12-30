import { Outlet } from "react-router-dom"
import ThemeToggle from "@/components/ThemeToggle"
import Wordmark from "@/components/Wordmark"

export default function AuthLayout() {
  return (
    <div className="relative min-h-screen bg-stone text-text font-body flex items-center justify-center px-6">
      {/* The switch belongs here too: somebody who prefers the cream
          theme should not have to sign in before they can have it. */}
      <div className="absolute right-5 top-5">
        <ThemeToggle />
      </div>
      <div className="w-full max-w-sm">
        <Wordmark badge={78} type="text-[1.7rem]" stacked tagline className="mb-8" />
        <Outlet />
      </div>
    </div>
  )
}
