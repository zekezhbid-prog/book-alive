import { useEffect, useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api, type Mode, type ProjectBrief } from '../api'
import { errorText, useI18n } from '../i18n'
import { askDelete } from '../dialogs'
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
      {projects === null && !error && <p className="muted">{t('app.loading')}</p>}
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
              {t('app.delete')}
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

  const submit = async (event: FormEvent) => {
    event.preventDefault()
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
        {t('new.file')}
        <span className="file-pick">
          <input
            type="file"
            className="file-pick-input"
            accept=".txt,.md,.epub,.fb2,.docx,.pdf"
            required={mode === 'reader'}
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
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
      </label>
      <label className="field">
        {t('new.name')}
        <input
          className="input"
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          required={mode === 'writer' && !file}
        />
        {file && <span className="faint">{t('new.name.hint')}</span>}
      </label>
      {error && <p className="error">{error}</p>}
      <ModalActions
        onCancel={onClose}
        main={
          <button className="btn primary" disabled={busy}>
            {busy ? t('new.creating') : t('new.create')}
          </button>
        }
      />
    </Modal>
  )
}
