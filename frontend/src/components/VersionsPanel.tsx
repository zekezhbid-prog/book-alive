import { useEffect, useState, type FormEvent } from 'react'
import { api, type Project, type Version, type VersionAction } from '../api'
import { useI18n, versionLabel } from '../i18n'
import { savesSettled } from '../saveQueue'
import { ask } from '../dialogs'
import Modal, { ModalActions } from './Modal'

interface Props {
  project: Project
  onChanged: () => void
  onError: (error: unknown) => void
}

/** A version made by the old rollback, which made a version of every switch: it stays in
 *  the data but is an action, not a committed version (owner's notes 05.12, item 165). */
const switchOnly = (version: Version) => /^rollback:\d+$/.test(version.label)

/** Whole-book versions: one commit covers edits in any number of chapters. Committing asks
 *  for a comment (item 163); going to a version makes no version of its own (item 165). */
export default function VersionsPanel({ project, onChanged, onError }: Props) {
  const { t, lang } = useI18n()
  const [versions, setVersions] = useState<Version[]>([])
  const [label, setLabel] = useState('')
  const [committing, setCommitting] = useState(false)
  const [picking, setPicking] = useState(false)
  const [log, setLog] = useState<VersionAction[] | null>(null)
  const [busy, setBusy] = useState(false)
  const { version, changes } = project

  useEffect(() => {
    api.versions(project.id).then(setVersions, onError)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [project.id, version?.id])

  const next = Math.max(0, ...versions.map((v) => v.number)) + 1
  const listed = versions.filter((v) => !switchOnly(v))

  const commit = async (event: FormEvent) => {
    event.preventDefault()
    setBusy(true)
    await savesSettled()
    await api.commit(project.id, label).then(() => {
      setLabel('')
      setCommitting(false)
      onChanged()
    }, onError)
    setBusy(false)
  }
  const goTo = async (target: Version) => {
    if (!(await ask(t('versions.rollback.confirm', { n: target.number })))) return
    setPicking(false)
    setBusy(true)
    await savesSettled()
    await api.rollback(project.id, target.id).then(onChanged, onError)
    setBusy(false)
  }
  const openLog = () => api.versionHistory(project.id).then(setLog, onError)

  const summary = changes
    ? [
        changes.edited.length && t('versions.edited', { n: changes.edited.length }),
        changes.added.length && t('versions.added', { n: changes.added.length }),
        changes.removed.length && t('versions.removed', { n: changes.removed.length }),
        changes.renamed.length && t('versions.renamed', { n: changes.renamed.length }),
        changes.reordered && t('versions.reordered'),
      ].filter(Boolean)
    : []
  const date = (iso: string) =>
    new Date(iso).toLocaleString(lang, { dateStyle: 'short', timeStyle: 'short' })

  return (
    <div className="stack">
      <h4>{t('versions.title')}</h4>
      {version && (
        <div>
          <b>{t('versions.current', { n: version.number })}</b>
          <div className="muted small">
            {versionLabel(t, version.label)} · {date(version.created_at)}
          </div>
        </div>
      )}
      {changes?.dirty ? (
        <div className="stack">
          <div className="notice">
            {t('versions.dirty')}
            <ul>
              {summary.map((line) => (
                <li key={String(line)}>{line}</li>
              ))}
            </ul>
          </div>
          <button className="btn primary" disabled={busy} onClick={() => setCommitting(true)}>
            {t('versions.commit')}
          </button>
        </div>
      ) : (
        <p className="muted small">{t('versions.clean')}</p>
      )}
      <h4>{t('versions.list')}</h4>
      <ul className="history">
        {listed.map((item) => (
          <li key={item.id}>
            <div>
              <b>{item.number}</b> {versionLabel(t, item.label)}
              {item.id === version?.id && <span className="muted small"> · {t('versions.now')}</span>}
              <div className="faint small">{date(item.created_at)}</div>
            </div>
          </li>
        ))}
      </ul>
      <div className="row wrap">
        {listed.length > 1 && (
          <button className="btn" disabled={busy} onClick={() => setPicking(true)}>
            {t('versions.rollback')}
          </button>
        )}
        <button className="btn ghost" disabled={busy} onClick={openLog}>
          {t('versions.history')}
        </button>
      </div>

      {committing && (
        <Modal title={t('versions.commit')} onSubmit={commit} onClose={() => setCommitting(false)} closable={!busy}>
          <label className="stack version-field">
            <span className="muted small">{t('versions.number')}</span>
            <input className="input" value={next} readOnly />
          </label>
          <label className="stack version-field">
            <span className="muted small">{t('versions.note')}</span>
            <textarea
              className="input"
              rows={4}
              autoFocus
              placeholder={t('versions.label')}
              value={label}
              maxLength={300}
              onChange={(e) => setLabel(e.target.value)}
            />
          </label>
          <ModalActions
            onCancel={() => setCommitting(false)}
            main={
              <button className="btn primary" disabled={busy}>
                {t('versions.commit.do')}
              </button>
            }
          />
        </Modal>
      )}

      {picking && (
        <Modal title={t('versions.goto.title')} onClose={() => setPicking(false)}>
          <ul className="history">
            {listed
              .filter((item) => item.id !== version?.id)
              .map((item) => (
                <li key={item.id}>
                  <button className="btn ghost version-pick" onClick={() => goTo(item)}>
                    <b>{item.number}</b> {versionLabel(t, item.label)}
                    <span className="faint small"> · {date(item.created_at)}</span>
                  </button>
                </li>
              ))}
          </ul>
        </Modal>
      )}

      {log && (
        <Modal title={t('versions.history')} onClose={() => setLog(null)}>
          {log.length ? (
            <div className="table-scroll">
              <table className="table compact">
                <thead>
                  <tr>
                    <th>{t('versions.number')}</th>
                    <th>{t('versions.log.action')}</th>
                    <th>{t('versions.note')}</th>
                    <th>{t('versions.log.when')}</th>
                  </tr>
                </thead>
                <tbody>
                  {log.map((row, n) => (
                    <tr key={n}>
                      <td>{row.number}</td>
                      <td>{t(row.kind === 'switch' ? 'versions.log.switch' : 'versions.log.commit')}</td>
                      <td>{row.kind === 'commit' ? versionLabel(t, row.label) : ''}</td>
                      <td className="nowrap">{date(row.at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p className="muted">{t('versions.log.empty')}</p>
          )}
        </Modal>
      )}
    </div>
  )
}
