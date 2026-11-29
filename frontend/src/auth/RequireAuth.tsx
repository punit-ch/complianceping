import { Navigate, Outlet, useLocation } from 'react-router-dom'
import { useAuth } from './AuthContext'

export function RequireAuth() {
  const { state, retry } = useAuth()
  const location = useLocation()

  if (state.status === 'loading') {
    return (
      <p role="status" className="p-8 text-slate-600">
        Loading…
      </p>
    )
  }
  if (state.status === 'unavailable') {
    return (
      <div role="alert" className="mx-auto mt-24 max-w-md rounded-lg border border-red-200 bg-red-50 p-6 text-center">
        <p className="font-medium text-red-800">Can’t reach the server.</p>
        <p className="mt-1 text-sm text-red-700">Check your connection and try again.</p>
        <button onClick={retry} className="mt-4 rounded bg-red-700 px-4 py-2 text-white hover:bg-red-800">
          Retry
        </button>
      </div>
    )
  }
  if (state.status === 'anonymous') {
    return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />
  }
  return <Outlet />
}
