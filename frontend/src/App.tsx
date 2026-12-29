import { Route, Routes } from "react-router-dom"
import AppLayout from "@/layouts/AppLayout"
import AuthLayout from "@/layouts/AuthLayout"
import Dashboard from "@/pages/Dashboard"
import Jobs from "@/pages/Jobs"
import Login from "@/pages/Login"
import NotFound from "@/pages/NotFound"
import Register from "@/pages/Register"
import Roadmap from "@/pages/Roadmap"
import Discovery from "@/pages/Discovery"
import Multiverse from "@/pages/Multiverse"
import Opportunities from "@/pages/Opportunities"
import Pathways from "@/pages/Pathways"
import Alumni from './pages/Alumni'
import Roles from "@/pages/Roles"
import GuestOnlyRoute from "@/routes/GuestOnlyRoute"
import ProtectedRoute from "@/routes/ProtectedRoute"

export default function App() {
  return (
    <Routes>
      <Route element={<GuestOnlyRoute />}>
        <Route element={<AuthLayout />}>
          <Route path="/login" element={<Login />} />
          <Route path="/register" element={<Register />} />
        </Route>
      </Route>

      <Route element={<ProtectedRoute />}>
        <Route element={<AppLayout />}>
          <Route path="/" element={<Dashboard />} />
          <Route path="/jobs" element={<Jobs />} />
          <Route path="/roadmap" element={<Roadmap />} />
          <Route path="/roles" element={<Roles />} />
          <Route path="/multiverse" element={<Multiverse />} />
          <Route path="/discovery" element={<Discovery />} />
          <Route path="/opportunities" element={<Opportunities />} />
          <Route path="/pathways" element={<Pathways />} />
          <Route path="/alumni" element={<Alumni />} />
        </Route>
      </Route>

      <Route path="*" element={<NotFound />} />
    </Routes>
  )
}
