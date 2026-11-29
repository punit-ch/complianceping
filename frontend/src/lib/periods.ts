/**
 * Generates draft schedule periods from a rule the USER enters (frequency, start, how many, and
 * "due on day N, M months after the period ends"). Nothing here knows any real deadline: the
 * rule is the firm's own, shown as a preview and saved only after they confirm.
 *
 * Pure integer date arithmetic (no JS Date objects) so time zones and DST can never shift a date.
 */

export type GeneratedFrequency = 'monthly' | 'quarterly' | 'annual'

export interface PeriodRule {
  frequency: GeneratedFrequency
  startYear: number
  /** 1-12. Monthly: first month. Quarterly: any month inside the first quarter. Annual: month the year starts. */
  startMonth: number
  count: number
  dueMonthsAfter: number // 0 = due in the month the period ends
  dueDay: number // 1-31; clamped to the length of the due month (31 becomes 30, or 28/29 in February)
  sourceNote: string
}

export interface PeriodDraft {
  period_key: string
  label: string
  period_start: string
  period_end: string
  due_date: string
  source_note: string | null
}

const MONTH_NAMES = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']

const pad = (n: number) => String(n).padStart(2, '0')
const iso = (y: number, m: number, d: number) => `${y}-${pad(m)}-${pad(d)}`

export function daysInMonth(year: number, month: number): number {
  if (month === 2) return (year % 4 === 0 && year % 100 !== 0) || year % 400 === 0 ? 29 : 28
  return [4, 6, 9, 11].includes(month) ? 30 : 31
}

/** Adds whole months to a (year, month) pair; month is 1-12. */
function addMonths(year: number, month: number, delta: number): [number, number] {
  const index = year * 12 + (month - 1) + delta
  return [Math.floor(index / 12), (index % 12) + 1]
}

export type PeriodResult = { ok: true; drafts: PeriodDraft[] } | { ok: false; error: string }

export function generatePeriods(rule: PeriodRule): PeriodResult {
  const { frequency, startYear, startMonth, count, dueMonthsAfter, dueDay } = rule
  if (!Number.isInteger(count) || count < 1 || count > 60) return { ok: false, error: 'Number of periods must be between 1 and 60.' }
  if (!Number.isInteger(startYear) || startYear < 2000 || startYear > 2100) return { ok: false, error: 'Start year must be between 2000 and 2100.' }
  if (!Number.isInteger(startMonth) || startMonth < 1 || startMonth > 12) return { ok: false, error: 'Start month must be 1 to 12.' }
  if (!Number.isInteger(dueDay) || dueDay < 1 || dueDay > 31) return { ok: false, error: 'Due day must be between 1 and 31.' }
  if (!Number.isInteger(dueMonthsAfter) || dueMonthsAfter < 0 || dueMonthsAfter > 24) return { ok: false, error: 'Months after period end must be between 0 and 24.' }

  const note = rule.sourceNote.trim() === '' ? null : rule.sourceNote.trim()
  const monthsPerPeriod = frequency === 'monthly' ? 1 : frequency === 'quarterly' ? 3 : 12
  // Quarterly periods always begin in Jan/Apr/Jul/Oct, so snap any month inside a quarter to its start.
  const firstMonth = frequency === 'quarterly' ? Math.floor((startMonth - 1) / 3) * 3 + 1 : frequency === 'annual' ? startMonth : startMonth

  const drafts: PeriodDraft[] = []
  for (let i = 0; i < count; i++) {
    const [sy, sm] = addMonths(startYear, firstMonth, i * monthsPerPeriod)
    const [ey, em] = addMonths(sy, sm, monthsPerPeriod - 1)
    const [dy, dm] = addMonths(ey, em, dueMonthsAfter)
    if (dy > 2100) return { ok: false, error: 'These periods run past the year 2100.' }

    let key: string
    let label: string
    if (frequency === 'monthly') {
      key = `${sy}-${pad(sm)}`
      label = `${MONTH_NAMES[sm - 1]} ${sy}`
    } else if (frequency === 'quarterly') {
      const q = Math.floor((sm - 1) / 3) + 1
      key = `${sy}-Q${q}`
      label = `Q${q} ${sy}`
    } else if (sm === 1) {
      key = `${sy}`
      label = `Year ${sy}`
    } else {
      const tail = pad((sy + 1) % 100)
      key = `FY${sy}-${tail}`
      label = `FY ${sy}-${tail}`
    }

    drafts.push({
      period_key: key,
      label,
      period_start: iso(sy, sm, 1),
      period_end: iso(ey, em, daysInMonth(ey, em)),
      due_date: iso(dy, dm, Math.min(dueDay, daysInMonth(dy, dm))),
      source_note: note,
    })
  }
  return { ok: true, drafts }
}
