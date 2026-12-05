import { useCallback, useEffect, useState } from 'react'
import { api } from './api.js'
import AddForm from './AddForm.jsx'
import { fmtDate, fmtDateTime, fmtHours, fmtMoney, today } from './format.js'

function Detail({ label, children }) {
  if (children === null || children === undefined || children === '') return null
  return (
    <div className="detail">
      <dt>{label}</dt>
      <dd>{children}</dd>
    </div>
  )
}

export default function MatterPage({ meta, number }) {
  const [data, setData] = useState(null)
  const [error, setError] = useState('')

  const load = useCallback(() => {
    api.matter(number).then((d) => { setData(d); setError('') }).catch((e) => setError(e.message))
  }, [number])
  useEffect(load, [load])

  if (error) return <p className="error">{error} <a href="#/">Back to matters</a></p>
  if (!data) return <p className="muted">Loading…</p>

  const { matter: m, people, tasks, notes, time_entries: time, time_totals: totals, folder } = data
  const add = (kind) => async (d) => { await api.add(number, kind, d); load() }
  const toggleTask = async (t) => {
    await api.update(number, 'tasks', t.id, { status: t.status === 'Done' ? 'In Progress' : 'Done' })
    load()
  }
  const toggleBilled = async (e) => {
    await api.update(number, 'time', e.id, { billed: !e.billed })
    load()
  }
  const openTasks = tasks.filter((t) => t.status !== 'Done')
  const doneTasks = tasks.filter((t) => t.status === 'Done')

  return (
    <section>
      <p className="crumbs"><a href="#/">Matters</a> › {m.number}</p>
      <div className="page-head">
        <div>
          <h1>{m.title}</h1>
          <p className="subtitle">
            {m.title.startsWith(m.number) ? '' : `${m.number} · `}{m.client} · {m.matter_type} ·{' '}
            <span className={`status status-${m.status.replace(/[^a-z]+/gi, '-').toLowerCase()}`}>{m.status}</span>
          </p>
        </div>
        <div className="head-actions">
          {meta.copilot && <a className="button secondary" href={`#/ask/${m.number}`}>Ask about this matter</a>}
          <a className="button secondary" href={`#/matters/${m.number}/edit`}>Edit matter</a>
        </div>
      </div>

      <div className="card">
        {m.next_step && <p className="next-step"><strong>Next step:</strong> {m.next_step}</p>}
        {m.summary && <p className="summary">{m.summary}</p>}
        <dl className="details">
          <Detail label="Client">{m.client}</Detail>
          <Detail label="Responsible attorney">{m.responsible_attorney}</Detail>
          <Detail label="Opened">{fmtDate(m.opened)}</Detail>
          <Detail label="Closed">{fmtDate(m.closed)}</Detail>
          <Detail label="Flat fee">{fmtMoney(m.flat_fee)}</Detail>
          <Detail label="Paid to date">{fmtMoney(m.paid_to_date)}</Detail>
          <Detail label="Review meeting">{fmtDate(m.review_meeting)}</Detail>
          <Detail label="Signing">{fmtDate(m.signing_date)}</Detail>
        </dl>
        <div className="conflict-record">
          <strong>Conflict check:</strong>{' '}
          {m.conflict_checked_on
            ? <>checked {fmtDate(m.conflict_checked_on)}{m.conflict_checked_by && ` by ${m.conflict_checked_by}`}.
              {m.conflict_notes && ` ${m.conflict_notes}`}</>
            : <span className="muted">not recorded yet. <a href="#/conflicts">Search names</a>, then record your conclusion with Edit matter.</span>}
        </div>
      </div>

      <div className="card">
        <h2>Tasks <span className="count">{openTasks.length} open</span></h2>
        {tasks.length === 0 && <p className="empty">No tasks yet.</p>}
        <ul className="tasks">
          {[...openTasks, ...doneTasks].map((t) => (
            <li key={t.id} className={t.status === 'Done' ? 'done' : ''}>
              <label>
                <input type="checkbox" checked={t.status === 'Done'} onChange={() => toggleTask(t)}
                  aria-label={`Mark "${t.title}" ${t.status === 'Done' ? 'not done' : 'done'}`} />
                <span className="task-title">{t.title}</span>
              </label>
              <span className="task-meta">
                {t.overdue && <span className="overdue">Overdue</span>}
                {t.due && <span className={t.overdue ? 'overdue-date' : ''}>Due {fmtDate(t.due)}</span>}
                {t.status !== 'Done' && t.status !== 'Not Started' && <span className="pill">{t.status}</span>}
                {t.status === 'Done' && t.completed && <span className="muted">Done {fmtDate(t.completed)}</span>}
              </span>
            </li>
          ))}
        </ul>
        <AddForm title="Add task" onSave={add('tasks')} fields={[
          { name: 'title', label: 'Task', required: true },
          { name: 'due', label: 'Due', kind: 'date' },
          { name: 'status', label: 'Status', kind: 'choice', options: meta.task_statuses, required: true, initial: 'Not Started' },
          { name: 'assigned_to', label: 'Assigned to' },
          { name: 'notes', label: 'Notes', kind: 'long' },
        ]} />
      </div>

      <div className="card">
        <h2>People</h2>
        {people.length === 0 && <p className="empty">No people yet.</p>}
        {people.length > 0 && (
          <table className="list plain">
            <thead><tr><th>Name</th><th>Role</th><th>Contact</th><th>Notes</th></tr></thead>
            <tbody>
              {people.map((p) => (
                <tr key={p.id}>
                  <td>{p.name}{p.relationship && <div className="muted small">{p.relationship}</div>}</td>
                  <td>{p.role}</td>
                  <td className="small">
                    {p.email && <div><a href={`mailto:${p.email}`}>{p.email}</a></div>}
                    {p.phone && <div>{p.phone}</div>}
                    {p.address && <div className="muted">{p.address}</div>}
                  </td>
                  <td className="small">{p.notes}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <AddForm title="Add person" onSave={add('people')} fields={[
          { name: 'name', label: 'Full name', required: true },
          { name: 'role', label: 'Role', kind: 'choice', options: meta.person_roles, required: true, initial: 'Client' },
          { name: 'relationship', label: 'Relationship' },
          { name: 'email', label: 'Email' },
          { name: 'phone', label: 'Phone' },
          { name: 'address', label: 'Address', kind: 'long' },
          { name: 'notes', label: 'Notes', kind: 'long' },
        ]} />
      </div>

      <div className="card">
        <h2>Notes</h2>
        {notes.length === 0 && <p className="empty">No notes yet.</p>}
        {notes.map((n) => (
          <article key={n.id} className="note">
            <div className="note-head">
              <strong>{n.subject}</strong>
              <span className="muted small">{n.kind} · {fmtDateTime(n.when)}{n.author && ` · ${n.author}`}</span>
            </div>
            {n.body && <p>{n.body}</p>}
          </article>
        ))}
        <AddForm title="Add note" onSave={add('notes')} fields={[
          { name: 'subject', label: 'Subject', required: true },
          { name: 'kind', label: 'Kind', kind: 'choice', options: meta.note_kinds, required: true, initial: 'Call' },
          { name: 'body', label: 'Note', kind: 'long' },
          { name: 'author', label: 'Your name' },
        ]} />
      </div>

      <div className="card">
        <h2>Time</h2>
        <div className="totals">
          <div><span>Total</span><strong>{fmtHours(totals.hours)}</strong></div>
          <div><span>Billable</span><strong>{fmtHours(totals.billable_hours)}</strong></div>
          <div><span>Not yet billed</span><strong>{fmtMoney(totals.unbilled_amount)}</strong></div>
          <div><span>Billed</span><strong>{fmtMoney(totals.billed_amount)}</strong></div>
        </div>
        {time.length === 0 && <p className="empty">No time logged yet.</p>}
        {time.length > 0 && (
          <table className="list plain">
            <thead>
              <tr><th>Date</th><th>Description</th><th className="num">Hours</th><th className="num">Rate</th>
                <th className="num">Amount</th><th>Billing</th></tr>
            </thead>
            <tbody>
              {time.map((e) => (
                <tr key={e.id}>
                  <td className="nowrap">{fmtDate(e.date)}</td>
                  <td>{e.description}{e.timekeeper && <div className="muted small">{e.timekeeper}</div>}</td>
                  <td className="num">{e.hours}</td>
                  <td className="num">{e.rate ? fmtMoney(e.rate) : '—'}</td>
                  <td className="num">{e.rate ? fmtMoney(e.amount) : '—'}</td>
                  <td className="small">
                    {!e.billable ? <span className="muted">No charge</span> : (
                      <label className="inline-check">
                        <input type="checkbox" checked={e.billed} onChange={() => toggleBilled(e)} /> Billed
                      </label>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <p className="muted small">Amounts are for drafting invoices only. Invoices and payments stay in your accounting system.</p>
        <AddForm title="Log time" onSave={add('time')} fields={[
          { name: 'description', label: 'What was the time for?', required: true },
          { name: 'date', label: 'Date', kind: 'date', initial: today() },
          { name: 'hours', label: 'Hours', kind: 'number', step: '0.1', required: true },
          { name: 'rate', label: 'Hourly rate ($)', kind: 'number', step: '0.01' },
          { name: 'billable', label: 'Billable', kind: 'bool', initial: true },
          { name: 'timekeeper', label: 'Timekeeper' },
        ]} />
      </div>

      <div className="card">
        <h2>Documents</h2>
        <p>
          Folder:{' '}
          {folder.url
            ? <a href={folder.url} target="_blank" rel="noreferrer"><code>{folder.path}</code></a>
            : <code>{folder.path}</code>}
        </p>
        <ul className="folders">
          {folder.subfolders.map((s) => <li key={s}>{s}</li>)}
        </ul>
        {!folder.url && (
          <p className="muted small">
            {meta.storage === 'fake'
              ? 'Demo mode has no real document library. Connected to SharePoint, this opens the matter folder.'
              : 'This folder isn’t in the document library yet.'}
          </p>
        )}
      </div>
    </section>
  )
}
