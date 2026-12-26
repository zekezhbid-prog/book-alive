// What components draw, checked without a browser: Vite loads the sources, React renders them to
// a string, Node runs the tests (`npm test`). Clicks and effects are out of reach here.
import assert from 'node:assert/strict'
import { after, before, test } from 'node:test'
import { createElement as h } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router-dom'
import { createServer } from 'vite'

// The icons ask for the screen's width while they load.
globalThis.window ??= { matchMedia: () => ({ matches: true, addEventListener() {}, removeEventListener() {} }) }

let vite
before(async () => {
  vite = await createServer({ server: { middlewareMode: true, hmr: false }, appType: 'custom', logLevel: 'error' })
})
after(() => vite.close())
const load = (path) => vite.ssrLoadModule(path)

test('a search hit is shown without the underscores of italics', async () => {
  const { plain } = await load('/src/markMatches.tsx')
  assert.equal(plain('Он сказал _тихо_ и ушёл.'), 'Он сказал тихо и ушёл.')
  assert.equal(plain('_The lamp_ went out.'), 'The lamp went out.')
  assert.equal(plain('«_маяк_»'), '«маяк»')
  assert.equal(plain('__маяк__'), 'маяк')
  // The snippet may begin or end inside the italics.
  assert.equal(plain('лампа_ горела, а _ветер'), 'лампа горела, а ветер')
  // Inside a word it is part of the text.
  assert.equal(plain('файл light_house_2.txt'), 'файл light_house_2.txt')
  assert.equal(plain('без отметок'), 'без отметок')
})

test('an action may start only with the cost of what is chosen now', async () => {
  const { costNow } = await load('/src/components/EstimateNotice.tsx')
  const counted = { key: 'a', estimate: { requests: 1 }, error: '', accepted: false }
  assert.equal(costNow(counted, 'a').ready, true)
  // Another choice: the old number may stay on screen, the button is off at once.
  assert.deepEqual([costNow(counted, 'b').ready, costNow(counted, 'b').counting], [false, true])
  // The first choice again, while its cost is being counted anew.
  assert.equal(costNow({ ...counted, key: '' }, 'a').ready, false)
  assert.equal(costNow(counted, '').ready, false)
  const failed = { key: 'a', estimate: null, error: 'нет связи', accepted: false }
  assert.deepEqual([costNow(failed, 'a').ready, costNow(failed, 'a').error], [false, 'нет связи'])
  // The agreement to start without a cost holds for this choice only.
  assert.equal(costNow({ ...failed, accepted: true }, 'a').ready, true)
  assert.equal(costNow({ ...failed, accepted: true }, 'b').ready, false)
})

/** A component as HTML, inside the page of a book. */
async function html(element) {
  const { I18nProvider } = await load('/src/i18n.tsx')
  return renderToStaticMarkup(h(I18nProvider, null, h(MemoryRouter, null, element)))
}

test('a failed estimate offers to count again or to go on without it', async () => {
  const { default: EstimateNotice } = await load('/src/components/EstimateNotice.tsx')
  const cost = { estimate: null, counting: false, error: 'нет связи', accepted: false, ready: false }
  const page = await html(h(EstimateNotice, { cost, chosen: true }))
  assert.match(page, /нет связи/)
  assert.match(page, /Посчитать ещё раз/)
  assert.match(page, /Продолжить без оценки/)
})

test('checks wait for their cost and leave out a chapter closed for AI', async () => {
  const { CheckSetup } = await load('/src/components/ReviewPanel.tsx')
  const { BetaSetup } = await load('/src/components/BetaReader.tsx')
  const chapter = (id, title, isPrivate) => ({ id, title, chars: 5, content_hash: id, private: isPrivate })
  const project = { id: 'p1', chapters: [chapter('c1', 'Маяк', false), chapter('c2', 'Контакты', true), chapter('c3', 'Лодка', false)] }
  const check = (id, kind, reads_text) => ({ id, kind, engine: 'ai', default: true, reads_text })
  const offer = { language: 'ru', checks: [check('age', 'contradictions', true), check('spelling', 'grammar', false)] }
  const setup = (kind) => html(h(CheckSetup, { project, kind, offer, initial: 'c1', onStart() {}, onOpen() {} }))
  const off = (page, label) => new RegExp(`<button class="btn primary" disabled="">${label}</button>`).test(page)

  const book = await setup('contradictions')
  assert.match(book, /по запросу на главу \(2\)/)
  assert.ok(off(book, 'Проверить'))
  const grammar = await setup('grammar')
  assert.match(grammar, /Лодка/)
  assert.doesNotMatch(grammar, /Контакты/)
  assert.ok(off(grammar, 'Проверить'))
  assert.ok(off(await html(h(BetaSetup, { project, initial: 'c1', onStart() {} })), 'Получить отзыв'))
})

/** The chapter's lock as drawn: its tooltip and its name for a screen reader. */
async function lock(isPrivate) {
  const { default: ChapterReader } = await load('/src/components/ChapterReader.tsx')
  const { I18nProvider } = await load('/src/i18n.tsx')
  const chapter = { id: 'c1', position: 0, title: 'Маяк', chars: 5, content_hash: 'h', private: isPrivate, text: 'Свет.' }
  const project = { id: 'p1', mode: 'writer', chapters: [chapter] }
  const reader = h(ChapterReader, { project, chapter, names: [], onError: () => {} })
  const html = renderToStaticMarkup(h(I18nProvider, null, h(MemoryRouter, null, reader)))
  const button = html.match(/<button[^>]*aria-label="(?:Закрыта|Открыта) для ИИ[^>]*>/)?.[0]
  assert.ok(button, 'the lock is drawn')
  return button
}

test('the lock says the state first, then what a press does', async () => {
  const shut = await lock(true)
  assert.match(shut, /title="Закрыта для ИИ\. Нажмите, чтобы открыть/)
  assert.match(shut, /aria-label="Закрыта для ИИ\. Нажмите, чтобы открыть/)
  const open = await lock(false)
  assert.match(open, /title="Открыта для ИИ\. Нажмите, чтобы закрыть/)
  assert.match(open, /aria-label="Открыта для ИИ\. Нажмите, чтобы закрыть/)
})
