export type TextPart = { text: string; match: boolean };

type Normalised = { value: string; map: number[] };

/**
 * Collapse runs of whitespace, keeping a map back to the original offsets.
 *
 * The API sends a citation snippet with its whitespace collapsed ("one two"),
 * while the page text keeps its line breaks ("one\ntwo"), so the two can only
 * be compared after the same normalisation.
 */
function normalise(text: string): Normalised {
  const chars: string[] = [];
  const map: number[] = [];
  let previousWasSpace = false;

  for (let index = 0; index < text.length; index += 1) {
    const character = text[index];
    if (character === undefined) continue;
    if (/\s/.test(character)) {
      if (previousWasSpace) continue;
      chars.push(" ");
      map.push(index);
      previousWasSpace = true;
      continue;
    }
    chars.push(character);
    map.push(index);
    previousWasSpace = false;
  }

  return { value: chars.join(""), map };
}

/**
 * Split page text so the cited snippet can be wrapped in <mark>.
 *
 * The stored snippet is a trimmed excerpt, so the whole excerpt is tried before
 * its first phrases, and the comparison ignores case and whitespace runs.
 */
export function highlightFirstMatch(text: string, snippet: string | null): TextPart[] {
  if (!snippet) return [{ text, match: false }];

  const haystack = normalise(text);
  const lowered = haystack.value.toLowerCase();

  const candidates = [snippet, snippet.slice(0, 80), snippet.slice(0, 40)]
    .map((value) => normalise(value).value.trim().toLowerCase())
    .filter((value) => value.length >= 12);

  for (const candidate of candidates) {
    const start = lowered.indexOf(candidate);
    if (start === -1) continue;
    const originalStart = haystack.map[start] ?? 0;
    const originalEnd = (haystack.map[start + candidate.length - 1] ?? text.length - 1) + 1;
    return [
      { text: text.slice(0, originalStart), match: false },
      { text: text.slice(originalStart, originalEnd), match: true },
      { text: text.slice(originalEnd), match: false },
    ].filter((part) => part.text !== "");
  }

  return [{ text, match: false }];
}
