import { Link, Outlet } from 'react-router-dom'
import { useAuth } from './AuthContext'

/** UI convenience only: the server enforces admin-only actions regardless of what this shows. */
export function RequireAdmin() {
  const { state } = useAuth()
  if (state.status === 'authenticated' && state.user.role === 'admin') return <Outlet />
  return (
    <div role="alert" className="mx-auto mt-16 max-w-md rounded-lg border border-slate-200 bg-white p-6 text-center">
      <p className="font-medium">Administrator access required</p>
      <p className="mt-1 text-sm text-slate-600">Ask an administrator at your firm if you need this.</p>
      <Link to="/clients" className="mt-4 inline-block text-blue-700 underline">
        Back to clients
      </Link>
    </div>
  )
}
