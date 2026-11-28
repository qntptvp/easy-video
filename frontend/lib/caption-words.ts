/** Word highlight of a caption (CaptionStyle.highlight), the same rule as the render (ASS). */

type Word = { offset_ms: number; duration_ms: number; text: string };

/**
 * The caption's words, each marked `on` while it is spoken at `atMs` (ms from the caption's
 * start). Null when the words no longer spell the text (edited by hand): no highlight then.
 */
export function spokenWords(
  text: string,
  words: readonly Word[] | undefined,
  atMs: number,
): { text: string; on: boolean }[] | null {
  const ws = (words ?? []).map((w) => ({ ...w, text: w.text.trim() })).filter((w) => w.text);
  if (!ws.length || ws.map((w) => w.text).join(" ") !== text.trim()) return null;
  return ws.map((w) => ({ text: w.text, on: atMs >= w.offset_ms && atMs < w.offset_ms + w.duration_ms }));
}
