import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import PageClose from '../components/PageClose'
import { ChevronIcon } from '../components/icons'
import { useI18n, type Lang } from '../i18n'

interface Slide {
  title: string
  points: string[]
  // What the gold frame on the screenshot shows.
  shot: string
}

interface Text {
  slides: Slide[]
  back: string
  next: string
  of: string
  toLogin: string
}

// Long prose, so it lives here rather than in the shared dictionaries. Screenshots are taken
// from the demo book, one set per language: `public/guide/<lang>-<n>.jpg` (see
// docs/decisions.md, 02.12, how to retake them).
const TEXT: Record<Lang, Text> = {
  ru: {
    slides: [
      {
        title: 'Lorebook — справочник по вашей книге',
        points: [
          'Главы, персонажи, локации, предметы и сцены книги в одном месте, каждый факт с цитатой из текста.',
          'Писателям — редактор с версиями и проверками. Иллюстраторам и авторам видео — референсы, картинки и промпты.',
          'Проекты видны только в вашем аккаунте, книги никуда не публикуются.',
        ],
        shot: 'Вверху справа — переключатель «Писатель / Иллюстратор»: он меняет набор разделов.',
      },
      {
        title: 'Как начать',
        points: [
          'Нажмите «Новый проект»: загрузите книгу (TXT, EPUB, FB2, DOCX, PDF) или начните с чистого листа.',
          'Книга сама делится на главы, без ИИ. Границы глав можно поправить вручную.',
          'В Настройках, раздел «Подключения», добавьте сервис ИИ и выберите модели для задач.',
        ],
        shot: 'Кнопка «Новый проект».',
      },
      {
        title: 'Персонажи, локации, предметы',
        points: [
          '«Найти в книге»: ИИ читает выбранные главы и собирает карточки с цитатами.',
          '«Добавить вручную»: имя и пара слов, карточка появится сразу.',
          'Карточки можно объединять, разделять и дописывать; ✕ возвращает туда, откуда открыли.',
        ],
        shot: 'Две плитки сверху: добавить вручную и найти в книге.',
      },
      {
        title: 'Для писателя',
        points: [
          'Пишите прямо в главе: текст сохраняется сам.',
          '«Версии» — снимок всей книги, к нему можно вернуться.',
          '«Чек-лист» — проверки: грамматика, редактура, противоречия, читатели.',
        ],
        shot: 'Разделы «Чек-лист» и «Версии» в верхнем меню.',
      },
      {
        title: 'Для иллюстратора',
        points: [
          'Выберите стиль проекта в Настройках, раздел «Изображения»: все картинки будут в нём.',
          'В карточках — референсы и изображения героя по главам, в «Изображениях» — свои рисунки.',
          'Сцены и эпизоды: разбейте главу с ИИ или отметьте кусок текста, затем первый кадр, промпт для видео и архив для экспорта.',
        ],
        shot: 'Сцены: отметить вручную или разбить главу с ИИ.',
      },
    ],
    back: 'Назад',
    next: 'Дальше',
    of: '{n} из {total}',
    toLogin: 'Войти',
  },
  by: {
    slides: [
      {
        title: 'Lorebook — даведнік па вашай кнізе',
        points: [
          'Раздзелы, персанажы, лакацыі, рэчы і сцэны кнігі ў адным месцы, кожны факт з цытатай з тэксту.',
          'Пісьменнікам — рэдактар з версіямі і праверкамі. Ілюстратарам і аўтарам відэа — рэферэнсы, малюнкі і промпты.',
          'Праекты бачныя толькі ў вашым акаўнце, кнігі нікуды не публікуюцца.',
        ],
        shot: 'Уверсе справа — пераключальнік «Пісьменнік / Ілюстратар»: ён мяняе набор частак.',
      },
      {
        title: 'Як пачаць',
        points: [
          'Націсніце «Новы праект»: загрузіце кнігу (TXT, EPUB, FB2, DOCX, PDF) або пачніце з чыстага аркуша.',
          'Кніга сама дзеліцца на раздзелы, без ШІ. Межы раздзелаў можна паправіць уручную.',
          'У Наладах, частка «Падключэнні», дадайце сэрвіс ШІ і абярыце мадэлі для задач.',
        ],
        shot: 'Кнопка «Новы праект».',
      },
      {
        title: 'Персанажы, лакацыі, рэчы',
        points: [
          '«Знайсці ў кнізе»: ШІ чытае выбраныя раздзелы і збірае карткі з цытатамі.',
          '«Дадаць уручную»: імя і пара слоў, картка з’явіцца адразу.',
          'Карткі можна аб’ядноўваць, раздзяляць і дапісваць; ✕ вяртае туды, адкуль адкрылі.',
        ],
        shot: 'Дзве пліткі зверху: дадаць уручную і знайсці ў кнізе.',
      },
      {
        title: 'Для пісьменніка',
        points: [
          'Пішыце проста ў раздзеле: тэкст захоўваецца сам.',
          '«Версіі» — здымак усёй кнігі, да яго можна вярнуцца.',
          '«Чэк-ліст» — праверкі: граматыка, рэдактура, супярэчнасці, чытачы.',
        ],
        shot: 'Часткі «Чэк-ліст» і «Версіі» ў верхнім меню.',
      },
      {
        title: 'Для ілюстратара',
        points: [
          'Абярыце стыль праекта ў Наладах, частка «Выявы»: усе малюнкі будуць у ім.',
          'У картках — рэферэнсы і выявы героя па раздзелах, у «Выявах» — свае малюнкі.',
          'Сцэны і эпізоды: разбіце раздзел з ШІ або адзначце кавалак тэксту, потым першы кадр, промпт для відэа і архіў для экспарту.',
        ],
        shot: 'Сцэны: адзначыць уручную або разбіць раздзел з ШІ.',
      },
    ],
    back: 'Назад',
    next: 'Далей',
    of: '{n} з {total}',
    toLogin: 'Увайсці',
  },
  en: {
    slides: [
      {
        title: 'Lorebook — a guide to your book',
        points: [
          'The book’s chapters, characters, locations, objects and scenes in one place, every fact with a quote from the text.',
          'For writers, an editor with versions and checks. For illustrators and video makers, references, pictures and prompts.',
          'Projects are visible only in your account; books are never published anywhere.',
        ],
        shot: 'Top right: the Writer / Illustrator switch changes the set of sections.',
      },
      {
        title: 'How to start',
        points: [
          'Press “New project”: upload a book (TXT, EPUB, FB2, DOCX, PDF) or start from a blank page.',
          'The book is split into chapters by itself, no AI involved. Chapter boundaries can be fixed by hand.',
          'In Settings, the Connections section, add an AI service and choose the models for each task.',
        ],
        shot: 'The “New project” button.',
      },
      {
        title: 'Characters, locations, objects',
        points: [
          '“Find in the book”: AI reads the chosen chapters and builds cards with quotes.',
          '“Add by hand”: a name and a few words, the card appears at once.',
          'Cards can be merged, split and written to; ✕ takes you back to where you opened them.',
        ],
        shot: 'The two tiles on top: add by hand and find in the book.',
      },
      {
        title: 'For writers',
        points: [
          'Write right in the chapter: the text saves itself.',
          '“Versions” is a snapshot of the whole book you can go back to.',
          '“Checklist” holds the checks: grammar, editing, contradictions, readers.',
        ],
        shot: 'The Checklist and Versions sections in the top menu.',
      },
      {
        title: 'For illustrators',
        points: [
          'Choose the project style in Settings, the Pictures section: every picture follows it.',
          'Cards hold references and a character’s looks by chapter; Pictures holds your own drawings.',
          'Scenes and episodes: split a chapter with AI or mark a passage, then the first frame, a video prompt and an archive to export.',
        ],
        shot: 'Scenes: mark one by hand or split a chapter with AI.',
      },
    ],
    back: 'Back',
    next: 'Next',
    of: '{n} of {total}',
    toLogin: 'Sign in',
  },
}

/**
 * The guide behind the Lorebook name (owner's notes 30.11, item 110): slides with arrows,
 * each one screen with one topic and a screenshot of the demo book; ✕ always in sight.
 */
export default function About({ signedIn }: { signedIn: boolean }) {
  const { lang } = useI18n()
  const text = TEXT[lang]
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
      {/* Back to wherever the Lorebook name was clicked; it never scrolls away. */}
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
