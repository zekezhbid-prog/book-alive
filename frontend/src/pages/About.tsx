import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import PageClose from '../components/PageClose'
import { ChevronIcon } from '../components/icons'
import { useI18n } from '../i18n'
import { GUIDE } from './guideText'

/**
 * The guide, "Help" in the account menu (owner's notes 30.11, item 110; LOR-53): slides with arrows,
 * each one screen with one topic and a screenshot of the demo book; ✕ always in sight.
 */
export default function About({ signedIn }: { signedIn: boolean }) {
  const { lang } = useI18n()
  const text = GUIDE[lang]
  const total = text.slides.length
  const [at, setAt] = useState(0)
  const go = useCallback((step: number) => setAt((n) => Math.min(total - 1, Math.max(0, n + step))), [total])
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement) return
      if (e.key === 'ArrowRight') go(1)
      if (e.key === 'ArrowLeft') go(-1)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [go])
  const slide = text.slides[at]
  const last = at === total - 1
  return (
    <main className="page guide" aria-roledescription="carousel">
      {/* Back to wherever the guide was opened; it never scrolls away. */}
      <PageClose fallback="/" />
      <section className="guide-slide" aria-live="polite">
        <div className="guide-text">
          <h1>{slide.title}</h1>
          <ul className="guide-points">
            {slide.points.map((point) => (
              <li key={point}>{point}</li>
            ))}
          </ul>
        </div>
        <figure className="guide-shot">
          <img src={`/guide/${lang}-${at + 1}.jpg`} alt={slide.shot} width={1280} height={800} />
          <figcaption className="faint small">{slide.shot}</figcaption>
        </figure>
      </section>
      <nav className="guide-nav">
        <button type="button" className="btn ghost" disabled={at === 0} onClick={() => go(-1)}>
          <ChevronIcon dir="left" /> {text.back}
        </button>
        <div className="guide-dots" role="tablist">
          {text.slides.map((s, n) => (
            <button
              key={s.title}
              type="button"
              role="tab"
              aria-selected={n === at}
              aria-label={s.title}
              title={s.title}
              className={n === at ? 'active' : ''}
              onClick={() => setAt(n)}
            />
          ))}
          <span className="faint small">{text.of.replace('{n}', String(at + 1)).replace('{total}', String(total))}</span>
        </div>
        {last && !signedIn ? (
          <Link to="/" className="btn primary">
            {text.toLogin}
          </Link>
        ) : (
          <button type="button" className="btn primary" disabled={last} onClick={() => go(1)}>
            {text.next} <ChevronIcon dir="right" />
          </button>
        )}
      </nav>
    </main>
  )
}
