import { useEffect, useState } from 'react'
import { api, loginUrl } from './api.js'
import MatterList from './MatterList.jsx'
import MatterPage from './MatterPage.jsx'
import MatterForm from './MatterForm.jsx'
import ConflictSearch from './ConflictSearch.jsx'
import AskPage from './AskPage.jsx'

// Tiny hash router: #/  #/new  #/conflicts  #/matters/2026-901  #/matters/2026-901/edit
function useRoute() {
  const [hash, setHash] = useState(window.location.hash || '#/')
  useEffect(() => {
    const on = () => {
      setHash(window.location.hash || '#/')
      window.scrollTo(0, 0)
    }
    window.addEventListener('hashchange', on)
    return () => window.removeEventListener('hashchange', on)
  }, [])
  return hash.replace(/^#/, '').split('/').filter(Boolean).map(decodeURIComponent)
}

export default function App() {
  const route = useRoute()
  const [user, setUser] = useState(undefined) // undefined = checking, null = signed out
  const [meta, setMeta] = useState(null)
  const [error, setError] = useState('')

  useEffect(() => {
    const out = () => setUser(null)
    window.addEventListener('qo-signed-out', out)
    api
      .me()
      .then((d) => {
        setUser(d.user)
        return api.meta().then(setMeta)
      })
      .catch((e) => {
        if (e.status !== 401) setError(e.message)
      })
    return () => window.removeEventListener('qo-signed-out', out)
  }, [])

  async function signOut() {
    try {
      const { logout_url } = await api.logout()
      window.location.assign(logout_url)
    } catch (e) {
      setError(e.message)
    }
  }

  if (user === null) return <SignIn />

  let page
  if (error) page = <p className="error">Can't reach the server: {error}</p>
  else if (!meta) page = <p className="muted">Loading…</p>
  else if (route[0] === 'new') page = <MatterForm meta={meta} />
  else if (route[0] === 'conflicts') page = <ConflictSearch />
  else if (route[0] === 'ask' && meta.copilot) page = <AskPage key={route[1] || ''} number={route[1]} />
  else if (route[0] === 'matters' && route[1] && route[2] === 'edit')
    page = <MatterForm meta={meta} number={route[1]} />
  else if (route[0] === 'matters' && route[1]) page = <MatterPage meta={meta} number={route[1]} />
  else page = <MatterList meta={meta} />

  const section = route[0] || 'matters'
  return (
    <>
      <header className="topbar">
        <div className="wrap topbar-inner">
          <a href="#/" className="brand">Querystead <span>office</span></a>
          <nav>
            <a href="#/" className={section === 'matters' ? 'active' : ''}>Matters</a>
            <a href="#/new" className={section === 'new' ? 'active' : ''}>New matter</a>
            <a href="#/conflicts" className={section === 'conflicts' ? 'active' : ''}>Conflict search</a>
            {meta?.copilot && <a href="#/ask" className={section === 'ask' ? 'active' : ''}>Ask</a>}
          </nav>
          {user && (
            <div className="who">
              <span title={user.username}>{user.name}</span>
              {user.mode !== 'dev' && (
                <button type="button" className="secondary small" onClick={signOut}>
                  Sign out
                </button>
              )}
            </div>
          )}
        </div>
      </header>
      {user?.mode === 'dev' && (
        <div className="dev-banner">
          Local development sign-in bypass: no Microsoft sign-in. It works only on this computer, with fictional data.
        </div>
      )}
      {meta?.storage === 'fake' && (
        <div className="demo-banner">
          Demo mode: every person and matter here is fictional, and changes disappear when the server restarts.
        </div>
      )}
      <main className="wrap">{page}</main>
    </>
  )
}

function SignIn() {
  return (
    <main className="signin">
      <div className="signin-card">
        <div className="brand">
          Querystead <span>office</span>
        </div>
        <h1>Sign in</h1>
        <p className="muted">Use your firm's Microsoft work account, the one you use for Outlook and Word.</p>
        <a className="button" href={loginUrl()}>
          Sign in with Microsoft
        </a>
      </div>
    </main>
  )
}
