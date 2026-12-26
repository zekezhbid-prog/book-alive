import { useEffect, useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api, type Mode, type ProjectBrief } from '../api'
import { errorText, useI18n } from '../i18n'
import { askDelete } from '../dialogs'
import { TrashIcon } from '../components/icons'
import Loading from '../components/Loading'
import Modal, { ModalActions } from '../components/Modal'

export default function Projects() {
  const { t } = useI18n()
  const [projects, setProjects] = useState<ProjectBrief[] | null>(null)
  // null: closed; otherwise the mode the new-project dialog opens with.
  const [creating, setCreating] = useState<Mode | null>(null)
  const [error, setError] = useState('')

  const load = () =>
    api
      .projects()
      .then(setProjects)
      .catch((e) => setError(errorText(t, e)))
  useEffect(() => {
    load()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const remove = async (project: ProjectBrief) => {
    if (!(await askDelete(t('projects.delete.confirm', { title: project.title })))) return
    await api.deleteProject(project.id)
    load()
  }

  if (projects === null && !error) return <Loading />

  return (
    <main className="page">
      <div className="page-head">
        <h1>{t('projects.title')}</h1>
        <span className="spacer" />
        <button className="btn primary" onClick={() => setCreating('reader')}>
          {t('projects.new')}
        </button>
      </div>
      {error && <p className="error">{error}</p>}
      {/* The first visit: the two ways to start, each opening the dialog in its mode. */}
      {projects?.length === 0 && (
        <div className="start-grid">
          {(['reader', 'writer'] as const).map((mode) => (
            <div key={mode} className="card start-card">
              <h3>{t(`projects.start.${mode}.title`)}</h3>
              <p className="muted">{t(`projects.start.${mode}.body`)}</p>
              <button className={`btn ${mode === 'reader' ? 'primary' : ''}`} onClick={() => setCreating(mode)}>
                {t(`projects.start.${mode}.button`)}
              </button>
            </div>
          ))}
        </div>
      )}
      <div className="grid">
        {projects?.map((project) => (
          <div key={project.id} className="card project-card">
            <Link to={`/projects/${project.id}`} className="project-link">
              <span className={`badge ${project.mode}`}>{t(`mode.${project.mode}`)}</span>
              <h3>{project.title}</h3>
              {project.author && <div className="muted">{project.author}</div>}
              <div className="faint small">
                {t('projects.chapters', { n: project.chapters })} ·{' '}
                {t('app.chars', { n: project.chars.toLocaleString() })}
              </div>
            </Link>
            <button className="btn ghost small danger" onClick={() => remove(project)}>
              <TrashIcon /> {t('app.delete')}
            </button>
          </div>
        ))}
      </div>
      {creating && <NewProject initialMode={creating} onClose={() => setCreating(null)} />}
    </main>
  )
}

function NewProject({ initialMode, onClose }: { initialMode: Mode; onClose: () => void }) {
  const { t } = useI18n()
  const navigate = useNavigate()
  const [mode, setMode] = useState<Mode>(initialMode)
  const [title, setTitle] = useState('')
  const [file, setFile] = useState<File | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  // What is still missing, said in words: the file picker is a styled button, so the
  // browser's own "required" bubble had nowhere to show.
  const fileMissing = mode === 'reader' && !file
  const titleMissing = mode === 'writer' && !file && !title.trim()
  const submit = async (event: FormEvent) => {
    event.preventDefault()
    if (fileMissing || titleMissing) {
      setError(t(fileMissing ? 'new.file.needed' : 'new.name.needed'))
      return
    }
    setBusy(true)
    setError('')
    try {
      const project = await api.createProject(mode, title, file)
      navigate(`/projects/${project.id}`)
    } catch (e) {
      setError(errorText(t, e))
      setBusy(false)
    }
  }

  return (
    <Modal title={t('new.title')} onClose={onClose} onSubmit={submit} closable={!busy}>
      <div className="mode-choice">
        {(['reader', 'writer'] as const).map((option) => (
          <label key={option} className={`mode-option ${mode === option ? 'active' : ''}`}>
            <input
              type="radio"
              name="mode"
              checked={mode === option}
              onChange={() => setMode(option)}
            />
            <b>{t(`mode.${option}`)}</b>
            <span className="muted small">{t(`mode.${option}.hint`)}</span>
          </label>
        ))}
      </div>
      <label className="field">
        <span>
          {t('new.file')}
          {mode === 'reader' && <span className="required-mark"> *</span>}
        </span>
        <span className="file-pick">
          <input
            type="file"
            className="file-pick-input"
            accept=".txt,.md,.epub,.fb2,.docx,.pdf"
            aria-required={mode === 'reader'}
            onChange={(e) => {
              setFile(e.target.files?.[0] ?? null)
              setError('')
            }}
          />
          <span className="btn file-pick-button" aria-hidden>
            {t('new.file.choose')}
          </span>
          <span className="muted small file-pick-name">{file?.name || t('new.file.none')}</span>
        </span>
        <span className="faint">
          {t('new.file.formats')}
          {mode === 'writer' && `. ${t('new.file.optional')}`}
        </span>
        {fileMissing && <span className="muted small">{t('new.file.needed')}</span>}
      </label>
      <label className="field">
        <span>
          {t('new.name')}
          {titleMissing && <span className="required-mark"> *</span>}
        </span>
        <input
          className="input"
          value={title}
          onChange={(e) => {
            setTitle(e.target.value)
            setError('')
          }}
          aria-required={titleMissing}
        />
        {file && <span className="faint">{t('new.name.hint')}</span>}
        {titleMissing && <span className="muted small">{t('new.name.needed')}</span>}
      </label>
      {error && <p className="error" role="alert">{error}</p>}
      <ModalActions
        onCancel={onClose}
        main={
          <button className="btn primary" disabled={busy || fileMissing || titleMissing}>
            {busy ? t('new.creating') : t('new.create')}
          </button>
        }
      />
    </Modal>
  )
}
