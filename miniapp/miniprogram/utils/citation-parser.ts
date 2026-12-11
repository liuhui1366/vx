import { AnswerSegment } from '../types/api';

const CITATION_REGEX = /\[(\d+)\]/g;

/**
 * 将包含 [1]、[2] 引用角标的文本切分为文本段与可点击角标段。
 */
export function parseCitationSegments(text: string): AnswerSegment[] {
  if (!text) {
    return [];
  }

  const segments: AnswerSegment[] = [];
  let lastIndex = 0;
  CITATION_REGEX.lastIndex = 0;

  let match: RegExpExecArray | null = CITATION_REGEX.exec(text);
  while (match !== null) {
    const start = match.index;
    if (start > lastIndex) {
      segments.push({
        kind: 'text',
        text: text.slice(lastIndex, start),
      });
    }

    const parsedIndex = Number(match[1]);
    if (Number.isInteger(parsedIndex) && parsedIndex >= 1) {
      segments.push({
        kind: 'citation',
        index: parsedIndex,
        label: `[${parsedIndex}]`,
      });
    } else {
      segments.push({
        kind: 'text',
        text: match[0],
      });
    }

    lastIndex = start + match[0].length;
    match = CITATION_REGEX.exec(text);
  }

  if (lastIndex < text.length) {
    segments.push({
      kind: 'text',
      text: text.slice(lastIndex),
    });
  }

  return segments;
}

export function formatFileSize(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 0) {
    return '0 B';
  }
  if (bytes < 1024) {
    return `${bytes} B`;
  }
  if (bytes < 1024 * 1024) {
    return `${(bytes / 1024).toFixed(1)} KB`;
  }
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export function formatShortTime(isoString: string): string {
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) {
    return '';
  }
  const pad = (n: number): string => (n < 10 ? `0${n}` : `${n}`);
  return `${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(
    date.getHours()
  )}:${pad(date.getMinutes())}`;
}
