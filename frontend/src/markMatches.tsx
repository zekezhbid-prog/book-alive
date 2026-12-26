import type { ReactNode } from 'react'

const escapeRegExp = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')

/** A hit without the underscores that mark italics in plain-text books (`_word_`); one inside
 * a word stays. */
export const plain = (text: string) => text.replace(/(?<![\p{L}\p{N}])_+|_+(?![\p{L}\p{N}])/gu, '')

/**
 * Wraps every case-insensitive occurrence of `query` in <mark>; the text between them goes
 * through `rest`, so names inside a chapter still become links.
 */
export function markMatches(
  text: string,
  query: string | undefined,
  rest: (text: string, key: string) => ReactNode[],
): ReactNode[] {
  const needle = query?.trim()
  if (!needle || needle.length < 2) return rest(text, 'm')
  // A capturing group keeps the matches in the split result, at odd positions.
  return text.split(new RegExp(`(${escapeRegExp(needle)})`, 'giu')).flatMap((part, i): ReactNode[] =>
    i % 2 ? [<mark key={`m${i}`}>{part}</mark>] : rest(part, `m${i}`),
  )
}
