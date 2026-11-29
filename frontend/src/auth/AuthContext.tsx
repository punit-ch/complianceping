import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { ApiError, api, setCsrfToken, setUnauthorizedHandler } from '../lib/api'
import type { Firm, User } from '../lib/types'

type AuthState =
  | { status: 'loading' }
  | { status: 'anonymous' }
  | { status: 'unavailable' } // server unreachable or failing: don't pretend the user is logged out
  | { status: 'authenticated'; user: User; firm: Firm }

interface AuthContextValue {
  state: AuthState
  login: (email: string, password: string) => Promise<void>
  logout: () => Promise<void>
  retry: () => void
}

const AuthContext = createContext<AuthContextValue | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<AuthState>({ status: 'loading' })
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    api
      .me(controller.signal)
      .then((session) => {
        if (controller.signal.aborted) return
        setCsrfToken(session.csrf_token)
        setState({ status: 'authenticated', user: session.user, firm: session.firm })
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        setState(error instanceof ApiError && error.status === 401 ? { status: 'anonymous' } : { status: 'unavailable' })
      })
    return () => controller.abort()
  }, [attempt])

  useEffect(() => {
    setUnauthorizedHandler(() => {
      setCsrfToken(null)
      setState({ status: 'anonymous' })
    })
    return () => setUnauthorizedHandler(null)
  }, [])

  const login = useCallback(async (email: string, password: string) => {
    const session = await api.login(email, password)
    setCsrfToken(session.csrf_token)
    setState({ status: 'authenticated', user: session.user, firm: session.firm })
  }, [])

  const logout = useCallback(async () => {
    try {
      await api.logout()
    } finally {
      // Whatever the server said, this browser no longer holds a usable session in the UI.
      setCsrfToken(null)
      setState({ status: 'anonymous' })
    }
  }, [])

  const retry = useCallback(() => {
    setState({ status: 'loading' })
    setAttempt((n) => n + 1)
  }, [])

  const value = useMemo(() => ({ state, login, logout, retry }), [state, login, logout, retry])
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext)
  if (!context) throw new Error('useAuth must be used inside <AuthProvider>')
  return context
}
