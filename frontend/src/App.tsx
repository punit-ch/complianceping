import { Navigate, Route, Routes } from 'react-router-dom'
import { RequireAdmin } from './auth/RequireAdmin'
import { RequireAuth } from './auth/RequireAuth'
import { AppShell } from './components/AppShell'
import { AccountPage } from './pages/AccountPage'
import { ClientFormPage } from './pages/ClientFormPage'
import { ClientImportPage } from './pages/ClientImportPage'
import { ClientsPage } from './pages/ClientsPage'
import { CompliancePage } from './pages/CompliancePage'
import { ComplianceTypePage } from './pages/ComplianceTypePage'
import { LoginPage } from './pages/LoginPage'
import { NotFoundPage } from './pages/NotFoundPage'
import { TasksPage } from './pages/TasksPage'
import { TeamPage } from './pages/TeamPage'

export function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route element={<RequireAuth />}>
        <Route element={<AppShell />}>
          <Route index element={<Navigate to="/clients" replace />} />
          <Route path="/clients" element={<ClientsPage />} />
          <Route path="/clients/new" element={<ClientFormPage />} />
          <Route path="/clients/import" element={<ClientImportPage />} />
          <Route path="/clients/:id" element={<ClientFormPage />} />
          <Route path="/tasks" element={<TasksPage />} />
          <Route path="/compliance" element={<CompliancePage />} />
          <Route path="/compliance/:id" element={<ComplianceTypePage />} />
          <Route path="/account" element={<AccountPage />} />
          <Route element={<RequireAdmin />}>
            <Route path="/team" element={<TeamPage />} />
          </Route>
        </Route>
      </Route>
      <Route path="*" element={<NotFoundPage />} />
    </Routes>
  )
}
