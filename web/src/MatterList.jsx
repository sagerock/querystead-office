import { useEffect, useState } from 'react'
import { api } from './api.js'
import { fmtDate, today } from './format.js'

export default function MatterList({ meta }) {
  const [status, setStatus] = useState('open')
  const [q, setQ] = useState('')
  const [matters, setMatters] = useState(null)
  const [error, setError] = useState('')

  useEffect(() => {
    const t = setTimeout(() => {
      api.matters({ status, q })
        .then((d) => { setMatters(d.matters); setError('') })
        .catch((e) => setError(e.message))
    }, 150)
    return () => clearTimeout(t)
  }, [status, q])

  return (
    <section>
      <div className="page-head">
        <h1>Matters</h1>
        <a className="button" href="#/new">+ New matter</a>
      </div>

      <div className="filters">
        <label>
          Show
          <select value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="open">Open matters</option>
            <option value="all">All matters</option>
            {meta.matter_statuses.map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
        </label>
        <label className="grow">
          Search
          <input type="search" value={q} onChange={(e) => setQ(e.target.value)}
            placeholder="Name, matter number, or next step" />
        </label>
      </div>

      {error && <p className="error">{error}</p>}
      {matters === null && !error && <p className="muted">Loading…</p>}
      {matters?.length === 0 && <p className="empty">No matters match.</p>}
      {matters?.length > 0 && (
        <table className="list">
          <thead>
            <tr>
              <th>Matter</th>
              <th>Client</th>
              <th>Status</th>
              <th>Next step</th>
              <th>Tasks</th>
            </tr>
          </thead>
          <tbody>
            {matters.map((m) => (
              <tr key={m.number} onClick={() => { window.location.hash = `/matters/${m.number}` }}>
                <td>
                  <a href={`#/matters/${m.number}`}>{m.title}</a>
                  <div className="muted small">
                    {m.title.startsWith(m.number) ? m.matter_type : `${m.number} · ${m.matter_type}`}
                  </div>
                </td>
                <td>{m.client}</td>
                <td><span className={`status status-${m.status.replace(/[^a-z]+/gi, '-').toLowerCase()}`}>{m.status}</span></td>
                <td>{m.next_step}</td>
                <td className="nowrap">
                  {m.overdue_tasks > 0 && <span className="overdue">{m.overdue_tasks} overdue</span>}
                  {m.overdue_tasks > 0 && m.open_tasks > m.overdue_tasks && <br />}
                  {m.open_tasks > m.overdue_tasks && (
                    <span className="muted small">
                      {m.open_tasks - m.overdue_tasks} {m.overdue_tasks > 0 ? 'more ' : ''}open
                      {m.next_due && m.next_due >= today() ? `, next ${fmtDate(m.next_due)}` : ''}
                    </span>
                  )}
                  {m.open_tasks === 0 && <span className="muted small">None open</span>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  )
}
