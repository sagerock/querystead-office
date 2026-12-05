import { useState } from 'react'
import { api } from './api.js'

const MATCH_LABEL = { exact: 'Same name', partial: 'Contains these names', similar: 'Similar spelling' }

export default function ConflictSearch() {
  const [name, setName] = useState('')
  const [result, setResult] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function search(e) {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      setResult(await api.conflicts(name))
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section>
      <h1>Conflict search</h1>
      <p className="muted">
        Look up a prospective client, spouse, opposing party or anyone else by name. It checks every person and client
        on every matter in this system, open or closed, and catches small spelling differences.
      </p>
      <form className="filters" onSubmit={search}>
        <label className="grow">
          Name
          <input type="search" value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. David Henderson" autoFocus />
        </label>
        <button type="submit" disabled={busy || name.trim().length < 2}>{busy ? 'Searching…' : 'Search'}</button>
      </form>
      {error && <p className="error">{error}</p>}
      {result && (
        <div className="card">
          <p className="notice">
            <strong>You decide.</strong> {result.notice}
          </p>
          {result.matches.length === 0 ? (
            <p>No names in this system resemble “{result.query}”. That doesn’t rule out a conflict from outside
              these records.</p>
          ) : (
            <>
              <p>{result.matches.length} possible {result.matches.length === 1 ? 'match' : 'matches'} for “{result.query}”:</p>
              <table className="list plain">
                <thead><tr><th>Name</th><th>Role</th><th>Matter</th><th>Match</th></tr></thead>
                <tbody>
                  {result.matches.map((x, i) => (
                    <tr key={i}>
                      <td>{x.name}{x.relationship && <div className="muted small">{x.relationship}</div>}</td>
                      <td>{x.role}</td>
                      <td>
                        <a href={`#/matters/${x.matter_number}`}>{x.matter_title || x.matter_number}</a>
                        <div className="muted small">{x.matter_number} · {x.matter_status}</div>
                      </td>
                      <td className="small">{MATCH_LABEL[x.match]}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          )}
        </div>
      )}
    </section>
  )
}
