import { useState } from 'react'
import Field from './Field.jsx'

// A small "add" form that opens from a button. fields: [{name, label, kind, options, required, step, initial}]
export default function AddForm({ title, fields, onSave }) {
  const initial = () => Object.fromEntries(fields.map((f) => [f.name, f.initial ?? (f.kind === 'bool' ? false : '')]))
  const [open, setOpen] = useState(false)
  const [form, setForm] = useState(initial)
  const [errors, setErrors] = useState({})
  const [message, setMessage] = useState('')
  const [saving, setSaving] = useState(false)

  if (!open) return <button type="button" className="secondary" onClick={() => setOpen(true)}>+ {title}</button>

  const set = (k, v) => setForm((f) => ({ ...f, [k]: v }))
  async function submit(e) {
    e.preventDefault()
    setSaving(true)
    setErrors({})
    setMessage('')
    try {
      const data = Object.fromEntries(Object.entries(form).filter(([, v]) => v !== ''))
      await onSave(data)
      setForm(initial())
      setOpen(false)
    } catch (err) {
      setErrors(err.fields || {})
      setMessage(err.message)
    } finally {
      setSaving(false)
    }
  }

  return (
    <form className="addform" onSubmit={submit}>
      <h3>{title}</h3>
      <div className="grid2">
        {fields.map((f) => (
          <Field key={f.name} {...f} value={form[f.name]} onChange={set} error={errors[f.name]} />
        ))}
      </div>
      {message && <p className="error">{message}</p>}
      <div className="actions">
        <button type="submit" disabled={saving}>{saving ? 'Saving…' : 'Save'}</button>
        <button type="button" className="secondary" onClick={() => { setOpen(false); setErrors({}); setMessage('') }}>
          Cancel
        </button>
      </div>
    </form>
  )
}
