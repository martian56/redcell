const FENCE = /^\s*(```|~~~)[^`]*$/;
const TABLE_RULE = /^[\s|:-]+$/;
const CODE_SPAN = /(`[^`]+`)/;
const LINK = /!?\[([^[\]]*)\]\((?:https?:|mailto:|\/|#)[^()\s]*(?:\([^()\s]*\)[^()\s]*)*\)/g;
const BOLD = /(?<![\w/])\*\*([^\s*][^*]*)\*\*(?![\w/])/g;

function plainLine(line: string): string {
  if (TABLE_RULE.test(line) && line.includes('---')) return '';
  const row = line.trim();
  const cells = row.length > 1 && row.startsWith('|') && row.endsWith('|');
  return (cells ? row.slice(1, -1).replaceAll('|', ',') : row.replace(/^(#{1,6}|>)\s+/, ''))
    .split(CODE_SPAN)
    .map((part, i) => (i % 2 ? part.slice(1, -1) : part.replace(LINK, '$1').replace(BOLD, '$1')))
    .join('');
}

export function plainText(markdown: string): string {
  let inCode = false;
  const lines = markdown.split('\n').map((line) => {
    if (FENCE.test(line)) {
      inCode = !inCode;
      return '';
    }
    return inCode ? line : plainLine(line);
  });
  return lines.join(' ').replace(/\s+/g, ' ').trim();
}
