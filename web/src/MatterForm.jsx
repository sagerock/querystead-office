import { useEffect, useState } from 'react'
import { api } from './api.js'
import Field from './Field.jsx'

const EMPTY = {
  title: '', number: '', client: '', matter_type: 'Estate plan - trust', status: 'Consult scheduled',
  responsible_attorney: '', flat_fee: '', paid_to_date: '', opened: '', review_meeting: '', signing_date: '', closed: '',
  next_step: '', summary: '',
  conflict_checked_by: '', conflict_checked_on: '', conflict_notes: '',
}

export default function MatterForm({ meta, number }) {
  const editing = !!number
  const [form, setForm] = useState(editing ? null : EMPTY)
  const [errors, setErrors] = useState({})
  const [message, setMessage] = useState('')
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    if (!editing) return
    api.matter(number)
      .then((d) => setForm(Object.fromEntries(Object.keys(EMPTY).map((k) => [k, d.matter[k] ?? '']))))
      .catch((e) => setMessage(e.message))
  }, [editing, number])

  if (!form) return message ? <p className="error">{message}</p> : <p className="muted">Loading…</p>

  const set = (k, v) => setForm((f) => ({ ...f, [k]: v }))

  async function save(e) {
    e.preventDefault()
    setSaving(true)
    setErrors({})
    setMessage('')
    const data = { ...form }
    if (editing) delete data.number
    else {
      delete data.closed
      if (!data.number) delete data.number
    }
    try {
      const r = editing ? await api.updateMatter(number, data) : await api.createMatter(data)
      window.location.hash = `/matters/${r.matter.number}`
    } catch (err) {
      setErrors(err.fields || {})
      setMessage(err.message)
      setSaving(false)
    }
  }

  const f = (name, label, kind = 'text', extra = {}) => (
    <Field name={name} label={label} kind={kind} value={form[name]} onChange={set} error={errors[name]} {...extra} />
  )

  return (
    <section>
      <p className="crumbs">
        <a href="#/">Matters</a> › {editing ? <><a href={`#/matters/${number}`}>{number}</a> › Edit</> : 'New matter'}
      </p>
      <h1>{editing ? `Edit ${form.title || number}` : 'New matter'}</h1>
      {!editing && (
        <p className="muted">
          Run a <a href="#/conflicts">conflict search</a> on the client and other people first.
          Saving creates the matter and its document folders.
        </p>
      )}
      <form onSubmit={save} className="card form">
        <div className="grid2">
          {f('client', 'Client', 'text',
            { required: true, placeholder: 'e.g. Robert & Margaret Henderson',
              hint: editing ? '' : 'The client folder becomes “Henderson, Robert & Margaret”.' })}
          {f('title', 'Matter name', 'text', editing
            ? { required: true }
            : { placeholder: 'Leave blank for “2026-001 Henderson”' })}
          {f('matter_type', 'Type', 'choice', { options: meta.matter_types, required: true })}
          {f('status', 'Status', 'choice', { options: meta.matter_statuses, required: true })}
          {!editing && f('number', 'Matter number', 'text',
            { placeholder: 'Leave blank for the next number', hint: 'Format 2026-001. Can’t be changed later.' })}
          {f('responsible_attorney', 'Responsible attorney')}
          {f('opened', 'Opened', 'date', { hint: editing ? '' : 'Blank means today.' })}
          {editing && f('closed', 'Closed', 'date')}
          {f('flat_fee', 'Flat fee ($)', 'number', { step: '0.01' })}
          {f('paid_to_date', 'Paid to date ($)', 'number', { step: '0.01', hint: 'For your reference only.' })}
          {f('review_meeting', 'Review meeting', 'date')}
          {f('signing_date', 'Signing date', 'date')}
        </div>
        {f('next_step', 'Next step')}
        {f('summary', 'Summary', 'long')}
        <fieldset>
          <legend>Conflict check record</legend>
          <p className="muted small">Your own record of the check. The app never decides whether there is a conflict.</p>
          <div className="grid2">
            {f('conflict_checked_on', 'Checked on', 'date')}
            <p className="muted small">
              Checked by: {form.conflict_checked_by || 'you, when you save a check date'}
            </p>
          </div>
          {f('conflict_notes', 'Your conclusion', 'long')}
        </fieldset>
        {message && <p className="error">{message}</p>}
        <div className="actions">
          <button type="submit" disabled={saving}>{saving ? 'Saving…' : editing ? 'Save changes' : 'Create matter'}</button>
          <a className="button secondary" href={editing ? `#/matters/${number}` : '#/'}>Cancel</a>
        </div>
      </form>
    </section>
  )
}
