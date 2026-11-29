import { Link } from 'react-router-dom'

export function NotFoundPage() {
  return (
    <div className="mx-auto mt-24 max-w-md text-center">
      <h1 className="text-xl font-semibold">Page not found</h1>
      <p className="mt-2 text-slate-600">That page doesn’t exist.</p>
      <Link to="/clients" className="mt-4 inline-block text-blue-700 underline">
        Go to clients
      </Link>
    </div>
  )
}
