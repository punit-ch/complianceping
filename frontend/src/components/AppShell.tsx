import { NavLink, Outlet } from 'react-router-dom'
import { useAuth } from '../auth/AuthContext'

const linkClass = ({ isActive }: { isActive: boolean }) =>
  `rounded px-3 py-1.5 text-sm ${isActive ? 'bg-blue-50 font-medium text-blue-800' : 'text-slate-600 hover:text-slate-900'}`

export function AppShell() {
  const { state, logout } = useAuth()
  if (state.status !== 'authenticated') return null
  const isAdmin = state.user.role === 'admin'

  return (
    <div className="min-h-screen">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-4 py-3">
          <div className="flex items-center gap-6">
            <span className="font-semibold text-blue-800">CompliancePing</span>
            <nav aria-label="Main" className="flex gap-1">
              <NavLink to="/clients" className={linkClass}>
                Clients
              </NavLink>
              <NavLink to="/tasks" className={linkClass}>
                Tasks
              </NavLink>
              <NavLink to="/compliance" className={linkClass}>
                Compliance
              </NavLink>
              {isAdmin && (
                <NavLink to="/team" className={linkClass}>
                  Team
                </NavLink>
              )}
              <NavLink to="/account" className={linkClass}>
                Account
              </NavLink>
            </nav>
          </div>
          <div className="flex items-center gap-4 text-sm">
            <span className="text-slate-600">
              {state.firm.name} · {state.user.full_name} ({state.user.role})
            </span>
            <button onClick={() => void logout()} className="rounded border border-slate-300 px-3 py-1.5 hover:bg-slate-50">
              Log out
            </button>
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-6xl px-4 py-6">
        <Outlet />
      </main>
    </div>
  )
}
