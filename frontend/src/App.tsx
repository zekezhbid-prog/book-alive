import { Component, type ReactNode, useEffect, useState, type FormEvent } from 'react'
import { Link, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { useSpotMemory } from './spots'
import { api, type SessionInfo } from './api'
import { errorText, LANGS, useI18n, type Lang } from './i18n'
import AccountMenu from './components/AccountMenu'
import { LightboxHost } from './components/Lightbox'
import Loading from './components/Loading'
import About from './pages/About'
import Book from './pages/Book'
import Entities from './pages/Entities'
import Projects from './pages/Projects'
import Scenes from './pages/Scenes'
import Illustrations from './pages/Illustrations'
import Settings from './pages/Settings'
import Style from './pages/Style'
import Usage from './pages/Usage'

/** Keep the navigation visible if a project screen fails to render. */
class ScreenBoundary extends Component<{ children: ReactNode; fallback: ReactNode; path: string }> {
  state: { failed: false | Error } = { failed: false }
  static getDerivedStateFromError(error: unknown) {
    return { failed: error instanceof Error ? error : new Error(String(error)) }
  }
  componentDidCatch(error: unknown) { console.error(error) }
  render() {
    const { failed } = this.state
    if (!failed) return this.props.children
    // What broke, in a line the owner can send: without it a screen failure says nothing.
    return (
      <>
        {this.props.fallback}
        <pre className="page faint small screen-error">
          {`${failed.name}: ${failed.message}\n${(failed.stack ?? '').split('\n').slice(0, 6).join('\n')}`}
        </pre>
      </>
    )
  }
  componentDidUpdate(previous: Readonly<typeof this.props>) {
    if (this.state.failed && previous.path !== this.props.path) this.setState({ failed: false })
  }
}

export default function App() {
  const { t, lang, setLang } = useI18n()
  // A hosted instance has accounts (e-mail and password); locally there is no login.
  const [session, setSession] = useState<SessionInfo | null>(null)
  const { pathname } = useLocation()
  useSpotMemory()

  useEffect(() => {
    api.session().then(setSession, () => setSession({ accounts: false, authenticated: true, email: '', is_admin: true }))
    const expired = () => setSession({ accounts: true, authenticated: false, email: '', is_admin: false })
    window.addEventListener('login-required', expired)
    return () => window.removeEventListener('login-required', expired)
  }, [])

  const languageButton = (
    <select
      className="input lang-select"
      value={lang}
      onChange={(e) => setLang(e.target.value as Lang)}
      title="Language / Мова / Язык"
    >
      {LANGS.map((code) => (
        <option key={code} value={code}>
          {code.toUpperCase()}
        </option>
      ))}
    </select>
  )
  if (!session) return <Loading />
  if (!session.authenticated || (session.accounts && pathname === '/reset')) {
    return (
      <>
        <header className="topbar">
          <Link to="/about" className="brand" title="Lorebook">
            <img className="brand-logo" src="/logo-small.webp" alt="Lorebook" />
          </Link>
          <span className="spacer" />
          {languageButton}
        </header>
        {pathname === '/about' ? <About signedIn={false} /> : <Auth onDone={setSession} />}
      </>
    )
  }
  return (
    <>
      {/* The mark on the left, then the open book's title, tabs and search (pages put them
          into the slot); the name of the app and the account menu in the right corner. */}
      <header className="topbar">
        {/* The mark leads home, to the projects; the guide is in the account menu (LOR-53). */}
        <Link to="/" className="brand" title={t('nav.my_projects')} aria-label={t('nav.my_projects')}>
          <img className="brand-logo" src="/logo-small.webp" alt="Lorebook" />
        </Link>
        <div id="topbar-slot" className="topbar-slot" />
        <AccountMenu
          accounts={session.accounts}
          email={session.email}
          onLogout={() => void api.logout().then(() => window.location.replace('/'))}
        />
      </header>
      <ScreenBoundary path={pathname} fallback={<main className="page stack" role="alert">
        <h1>{t('app.screenFailed')}</h1>
        <div><a className="btn" href="/">{t('projects.title')}</a></div>
      </main>}>
      <Routes>
        <Route path="/" element={<Projects />} />
        <Route path="/projects/:projectId" element={<Book />} />
        <Route path="/projects/:projectId/chapters/:chapterId" element={<Book />} />
        {/* `key` gives each section its own state when switching between the two. */}
        {['characters', 'characters/:entityId'].map((path) => (
          <Route
            key={path}
            path={`/projects/:projectId/${path}`}
            element={<Entities key="character" kind="character" />}
          />
        ))}
        {['locations', 'locations/:entityId'].map((path) => (
          <Route
            key={path}
            path={`/projects/:projectId/${path}`}
            element={<Entities key="location" kind="location" />}
          />
        ))}
        {['items', 'items/:entityId'].map((path) => (
          <Route
            key={path}
            path={`/projects/:projectId/${path}`}
            element={<Entities key="item" kind="item" />}
          />
        ))}
        <Route path="/projects/:projectId/scenes" element={<Scenes />} />
        <Route path="/projects/:projectId/scenes/:sceneId" element={<Scenes />} />
        <Route path="/projects/:projectId/images" element={<Illustrations />} />
        <Route path="/projects/:projectId/images/:illustrationId" element={<Illustrations />} />
        <Route path="/projects/:projectId/style" element={<Style />} />
        <Route path="/projects/:projectId/usage" element={<Usage />} />
        <Route path="/settings" element={<Settings />} />
        <Route path="/about" element={<About signedIn />} />
      </Routes>
      </ScreenBoundary>
      <LightboxHost />
    </>
  )
}

function Auth({ onDone }: { onDone: (session: SessionInfo) => void }) {
  const { t } = useI18n()
  const navigate = useNavigate()
  const resetToken = new URLSearchParams(window.location.hash.slice(1)).get('token')
    ?? new URLSearchParams(window.location.search).get('token') ?? ''
  const [mode, setMode] = useState<'login' | 'register' | 'forgot' | 'reset'>(
    window.location.pathname === '/reset' && resetToken ? 'reset' : 'login',
  )
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [sendingLink, setSendingLink] = useState(false)
  const go = (next: typeof mode) => {
    setMode(next)
    setError('')
    setNotice('')
  }
  const finish = (session: SessionInfo) => {
    // The reset link is single-use: leave its address.
    if (window.location.pathname === '/reset') navigate('/', { replace: true })
    onDone(session)
  }
  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (sendingLink || notice) return
    setError('')
    const fail = (e: unknown) => setError(errorText(t, e))
    if (mode === 'login') api.login(email, password).then(finish, fail)
    else if (mode === 'reset') api.resetPassword(resetToken, password).then(finish, fail)
    else {
      setSendingLink(true)
      const request = mode === 'register' ? api.register(email) : api.forgotPassword(email)
      request.then(() => setNotice(t(mode === 'register' ? 'auth.register.sent' : 'auth.forgot.sent')), fail)
        .finally(() => setSendingLink(false))
    }
  }
  const title = {
    login: t('login.title'),
    register: t('auth.register'),
    forgot: t('auth.forgot.title'),
    reset: t('auth.reset.title'),
  }[mode]
  const needsPassword = mode === 'login' || mode === 'reset'
  const submitLabel = {
    login: t('login.submit'),
    register: t('auth.register.submit'),
    forgot: t('auth.forgot.submit'),
    reset: t('auth.reset.submit'),
  }[mode]
  return (
    <main className="page narrow">
      <form className="dialog stack login" onSubmit={submit}>
        <h2>{title}</h2>
        {mode === 'forgot' && <p className="muted small">{t('auth.forgot.hint')}</p>}
        {mode !== 'reset' && (
          <label className="field">
            {t('login.email')}
            <input
              className="input"
              type="email"
              autoFocus
              autoComplete="email"
              value={email}
              disabled={sendingLink}
              onChange={(e) => {
                setEmail(e.target.value)
                setNotice('')
              }}
            />
          </label>
        )}
        {needsPassword && (
          <label className="field">
            {t('login.password')}
            <input
              className="input"
              type="password"
              autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
            {mode !== 'login' && <span className="faint">{t('auth.password.hint')}</span>}
          </label>
        )}
        {error && <p className="error">{error}</p>}
        {notice && <p className="notice" role="status">{notice}</p>}
        <button className="btn primary" disabled={sendingLink || !!notice || (mode !== 'reset' && !email) || (needsPassword && !password)}>
          {submitLabel}
        </button>
        <div className="stack">
          {mode === 'login' && (
            <>
              <button type="button" className="btn ghost small" onClick={() => go('forgot')}>
                {t('auth.forgot')}
              </button>
              <button type="button" className="btn ghost small" onClick={() => go('register')}>
                {t('auth.to_register')}
              </button>
            </>
          )}
          {mode === 'register' && (
            <button type="button" className="btn ghost small" disabled={sendingLink} onClick={() => go('login')}>
              {t('auth.to_login')}
            </button>
          )}
          {(mode === 'forgot' || mode === 'reset') && (
            <button type="button" className="btn ghost small" disabled={sendingLink} onClick={() => go('login')}>
              {t('auth.back')}
            </button>
          )}
        </div>
      </form>
    </main>
  )
}
