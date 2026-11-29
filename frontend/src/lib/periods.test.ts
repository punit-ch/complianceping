import { describe, expect, it } from 'vitest'
import { daysInMonth, generatePeriods, type PeriodRule } from './periods'

const base: PeriodRule = { frequency: 'monthly', startYear: 2026, startMonth: 9, count: 1, dueMonthsAfter: 1, dueDay: 20, sourceNote: '' }
const drafts = (rule: Partial<PeriodRule>) => {
  const r = generatePeriods({ ...base, ...rule })
  if (!r.ok) throw new Error(r.error)
  return r.drafts
}

describe('daysInMonth', () => {
  it('handles leap years correctly, including the century rules', () => {
    expect(daysInMonth(2024, 2)).toBe(29)
    expect(daysInMonth(2025, 2)).toBe(28)
    expect(daysInMonth(1900, 2)).toBe(28) // divisible by 100 but not 400
    expect(daysInMonth(2000, 2)).toBe(29) // divisible by 400
    expect([daysInMonth(2026, 4), daysInMonth(2026, 12)]).toEqual([30, 31])
  })
})

describe('monthly periods', () => {
  it('builds period, label, key and a due date in the following month', () => {
    expect(drafts({})).toEqual([
      { period_key: '2026-09', label: 'September 2026', period_start: '2026-09-01', period_end: '2026-09-30', due_date: '2026-10-20', source_note: null },
    ])
  })

  it('rolls over the year end for periods and for due dates', () => {
    const d = drafts({ startMonth: 11, count: 3 })
    expect(d.map((x) => x.period_key)).toEqual(['2026-11', '2026-12', '2027-01'])
    expect(d[1]!.due_date).toBe('2027-01-20') // December's return is due in January
    expect(d[2]!.period_end).toBe('2027-01-31')
  })

  it('uses real month lengths for February, including leap years', () => {
    expect(drafts({ startYear: 2027, startMonth: 2 })[0]!.period_end).toBe('2027-02-28')
    expect(drafts({ startYear: 2028, startMonth: 2 })[0]!.period_end).toBe('2028-02-29')
  })

  it('clamps a day that does not exist in the due month instead of overflowing into the next', () => {
    expect(drafts({ startYear: 2026, startMonth: 1, dueDay: 31 })[0]!.due_date).toBe('2026-02-28')
    expect(drafts({ startYear: 2028, startMonth: 1, dueDay: 31 })[0]!.due_date).toBe('2028-02-29')
    expect(drafts({ startYear: 2026, startMonth: 3, dueDay: 31 })[0]!.due_date).toBe('2026-04-30')
  })

  it('supports a due date inside the period itself (0 months after)', () => {
    const d = drafts({ dueMonthsAfter: 0, dueDay: 15 })[0]!
    expect(d.due_date).toBe('2026-09-15')
    expect(d.due_date < d.period_end).toBe(true)
  })

  it('trims the source note and stores null when blank', () => {
    expect(drafts({ sourceNote: '  per notice 12  ' })[0]!.source_note).toBe('per notice 12')
    expect(drafts({ sourceNote: '   ' })[0]!.source_note).toBeNull()
  })

  it('produces consecutive, non-overlapping periods and unique keys', () => {
    const d = drafts({ count: 24 })
    expect(new Set(d.map((x) => x.period_key)).size).toBe(24)
    for (let i = 1; i < d.length; i++) {
      const prevEnd = new Date(`${d[i - 1]!.period_end}T00:00:00Z`).getTime()
      const start = new Date(`${d[i]!.period_start}T00:00:00Z`).getTime()
      expect(start - prevEnd).toBe(24 * 3600 * 1000) // starts the very next day
    }
  })
})

describe('quarterly periods', () => {
  it('snaps any start month to its quarter and spans three months', () => {
    const d = drafts({ frequency: 'quarterly', startMonth: 5, count: 2, dueMonthsAfter: 1, dueDay: 15 })
    expect(d.map((x) => [x.period_key, x.period_start, x.period_end, x.due_date])).toEqual([
      ['2026-Q2', '2026-04-01', '2026-06-30', '2026-07-15'],
      ['2026-Q3', '2026-07-01', '2026-09-30', '2026-10-15'],
    ])
  })

  it('rolls from Q4 into the next year', () => {
    const d = drafts({ frequency: 'quarterly', startMonth: 10, count: 2 })
    expect(d.map((x) => x.period_key)).toEqual(['2026-Q4', '2027-Q1'])
    expect(d[0]!.due_date).toBe('2027-01-20')
  })
})

describe('annual periods', () => {
  it('builds calendar years when the year starts in January', () => {
    const d = drafts({ frequency: 'annual', startMonth: 1, count: 2, dueMonthsAfter: 1, dueDay: 31 })
    expect(d.map((x) => [x.period_key, x.label, x.period_start, x.period_end, x.due_date])).toEqual([
      ['2026', 'Year 2026', '2026-01-01', '2026-12-31', '2027-01-31'],
      ['2027', 'Year 2027', '2027-01-01', '2027-12-31', '2028-01-31'],
    ])
  })

  it('builds April-to-March financial years with FY keys', () => {
    const d = drafts({ frequency: 'annual', startMonth: 4, count: 2, dueMonthsAfter: 4, dueDay: 31 })
    expect(d[0]).toMatchObject({ period_key: 'FY2026-27', label: 'FY 2026-27', period_start: '2026-04-01', period_end: '2027-03-31' })
    expect(d[0]!.due_date).toBe('2027-07-31')
    expect(d[1]).toMatchObject({ period_key: 'FY2027-28', period_end: '2028-03-31' })
  })

  it('writes the century boundary of a financial year correctly', () => {
    expect(drafts({ frequency: 'annual', startYear: 2099, startMonth: 4, dueMonthsAfter: 0 })[0]!.period_key).toBe('FY2099-00')
  })
})

describe('validation', () => {
  const error = (rule: Partial<PeriodRule>) => {
    const r = generatePeriods({ ...base, ...rule })
    return r.ok ? null : r.error
  }

  it('rejects out-of-range inputs with a plain message', () => {
    expect(error({ count: 0 })).toMatch(/between 1 and 60/)
    expect(error({ count: 61 })).toMatch(/between 1 and 60/)
    expect(error({ count: 1.5 })).toMatch(/between 1 and 60/)
    expect(error({ startYear: 1999 })).toMatch(/2000 and 2100/)
    expect(error({ startMonth: 13 })).toMatch(/1 to 12/)
    expect(error({ dueDay: 0 })).toMatch(/1 and 31/)
    expect(error({ dueDay: 32 })).toMatch(/1 and 31/)
    expect(error({ dueMonthsAfter: -1 })).toMatch(/0 and 24/)
    expect(error({ dueMonthsAfter: 25 })).toMatch(/0 and 24/)
    expect(error({ startYear: Number.NaN })).toMatch(/2000 and 2100/)
  })

  it('refuses a run whose dates would pass the year 2100 (the server would reject them)', () => {
    expect(error({ startYear: 2100, startMonth: 12, count: 2 })).toMatch(/2100/)
  })
})
