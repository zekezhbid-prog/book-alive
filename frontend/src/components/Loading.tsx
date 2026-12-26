import { useI18n } from '../i18n'

/** The waiting screen of the app and of every page: the logo and a running gold bar (LOR-37).
 * `index.html` shows the same picture until the scripts arrive. */
export default function Loading() {
  const { t } = useI18n()
  return (
    <main className="loading" role="status">
      <img src="/logo-small.webp" alt="" width="261" height="91" />
      <div className="live-progress indeterminate"><div className="live-progress-fill" /></div>
      <p className="muted">{t('app.loading')}</p>
    </main>
  )
}
