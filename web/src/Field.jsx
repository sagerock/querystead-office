// One labeled form field. kind: text | long | date | datetime | number | choice | bool
export default function Field({ label, name, kind = 'text', value, onChange, options = [], error, hint,
  required, placeholder, step }) {
  const id = `f-${name}`
  const set = (v) => onChange(name, v)
  let input
  if (kind === 'long') {
    input = <textarea id={id} rows={3} value={value ?? ''} onChange={(e) => set(e.target.value)} placeholder={placeholder} />
  } else if (kind === 'choice') {
    input = (
      <select id={id} value={value ?? ''} onChange={(e) => set(e.target.value)}>
        {!required && <option value="">—</option>}
        {options.map((o) => <option key={o} value={o}>{o}</option>)}
      </select>
    )
  } else if (kind === 'bool') {
    return (
      <div className={`field check ${error ? 'has-error' : ''}`}>
        <label htmlFor={id}>
          <input id={id} type="checkbox" checked={!!value} onChange={(e) => set(e.target.checked)} /> {label}
        </label>
        {error && <div className="field-error">{error}</div>}
      </div>
    )
  } else {
    const type = { date: 'date', datetime: 'datetime-local', number: 'number' }[kind] || 'text'
    input = <input id={id} type={type} value={value ?? ''} step={step} placeholder={placeholder}
      onChange={(e) => set(e.target.value)} />
  }
  return (
    <div className={`field ${error ? 'has-error' : ''}`}>
      <label htmlFor={id}>{label}{required && <span className="req"> *</span>}</label>
      {input}
      {hint && <div className="hint">{hint}</div>}
      {error && <div className="field-error">{error}</div>}
    </div>
  )
}
