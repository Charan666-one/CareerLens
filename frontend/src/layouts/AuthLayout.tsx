import { Outlet } from "react-router-dom"
import Wordmark from "@/components/Wordmark"

export default function AuthLayout() {
  return (
    <div className="min-h-screen bg-stone text-text font-body flex items-center justify-center px-6">
      <div className="w-full max-w-sm">
        <Wordmark badge={78} type="text-[1.7rem]" stacked tagline className="mb-8" />
        <Outlet />
      </div>
    </div>
  )
}
