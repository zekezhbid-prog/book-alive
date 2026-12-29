import { duration, useElapsed } from '../elapsed'
import { useI18n } from '../i18n'

/** Under the progress of long AI work: how long it has been going and that the page need not
 * wait for it (LOR-19). Without a model (`ai` false) nothing is said of its slowness. */
export default function Elapsed({ seconds, ai = true }: { seconds: number; ai?: boolean }) {
  const { t } = useI18n()
  return (
    <span className="muted small">
      {t('job.elapsed', { time: duration(useElapsed(seconds), t) })} {ai && t('job.wait.model')} {t('job.wait')}
    </span>
  )
}
