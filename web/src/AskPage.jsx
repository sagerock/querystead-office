import { useState } from 'react'
import { api } from './api.js'

// Ask the practice site: Microsoft 365 Copilot retrieval (only this firm's practice site, only what you may open),
// answer written by the firm's AI model, every fact numbered to a source you can open.
export default function AskPage({ number }) {
  const [question, setQuestion] = useState('')
  const [result, setResult] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function ask(e) {
    e.preventDefault()
    setBusy(true)
    setError('')
    setResult(null)
    try {
      setResult(await api.ask(question, number))
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section>
      <p className="crumbs">
        {number ? <><a href="#/">Matters</a> › <a href={`#/matters/${number}`}>{number}</a> › Ask</> : 'Ask'}
      </p>
      <h1>{number ? `Ask about ${number}` : 'Ask the practice site'}</h1>
      <p className="muted">
        Searches this firm's practice site in Microsoft 365 (matters, tasks, notes and documents you're allowed to
        open), then writes a short answer with numbered sources. Check the sources before relying on it.
      </p>
      <form className="ask-form" onSubmit={ask}>
        <textarea
          rows={3}
          maxLength={1000}
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder={number ? "e.g. What's still missing before we can finish the drafts?" : "e.g. Which matters are waiting on a deed copy?"}
          autoFocus
        />
        <button type="submit" disabled={busy || !question.trim()}>{busy ? 'Searching…' : 'Ask'}</button>
      </form>
      {error && <p className="error">{error}</p>}
      {result && (
        <div className="card">
          {result.answer && <div className="answer">{result.answer}</div>}
          {result.answer_error && <p className="error">{result.answer_error}</p>}
          {!result.answer && !result.answer_error && result.sources.length > 0 && (
            <p className="muted">AI answers are turned off here, so these are the matching passages.</p>
          )}
          {result.sources.length === 0 ? (
            <p className="muted">Nothing on the practice site matched. Try other words, or check the matter folder.</p>
          ) : (
            <ol className="sources">
              {result.sources.map((s) => (
                <li key={s.n}>
                  <a href={s.url} target="_blank" rel="noopener noreferrer">{s.title}</a>
                  {s.label && <span className="label-chip">{s.label}</span>}
                  <details>
                    <summary className="small muted">Passage</summary>
                    {s.extracts.map((t, i) => <p key={i} className="small extract">{t}</p>)}
                  </details>
                </li>
              ))}
            </ol>
          )}
        </div>
      )}
    </section>
  )
}
