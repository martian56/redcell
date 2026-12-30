const FENCE = /^\s*(`{3,}|~{3,})(.*)$/;
const TABLE_RULE = /^[\s|:-]+$/;
const CODE_SPAN = /(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)/g;
const CODE_OR_LINK =
  /(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)|!?\[((?:[^[\]`]|`+[^`]+`+(?!`))*)\]\((?:https?:|mailto:|attachment:|\/|#)[^()\s]*(?:\([^()\s]*\)[^()\s]*)*(?:\s+"[^"]*")?\)/g;
const BOLD = /(?<![\w/])\*\*([^\s*][^*]*)\*\*(?![\w/])/g;
const STAR = /(?<![\w/*])\*([^\s*.](?:[^*]*[^\s*])?)\*(?![\w/*])/g;
const UNDERSCORE = /(?<![\w/])_([^\s_](?:[^_]*[^\s_])?)_(?![\w/])/g;
const STRIKE = /~~([^\s~][^~]*)~~/g;
const HELD = /\uE000(\d+)\uE000/g;

function plainInline(text: string): string {
  const code: string[] = [];
  const hold = (_span: string, _ticks: string, inner: string) => `\uE000${code.push(inner) - 1}\uE000`;
  return text
    .replaceAll('\uE000', '')
    .replace(CODE_OR_LINK, (whole: string, ticks: string, inner: string, label?: string) =>
      label === undefined ? hold(whole, ticks, inner) : label.replace(CODE_SPAN, hold),
    )
    .replace(BOLD, '$1')
    .replace(STAR, '$1')
    .replace(UNDERSCORE, '$1')
    .replace(STRIKE, '$1')
    .replace(HELD, (whole: string, index: string) => code[Number(index)] ?? whole);
}

function plainLine(line: string): string {
  if (TABLE_RULE.test(line) && line.includes('---')) return '';
  const row = line.trim();
  const cells = row.length > 1 && row.startsWith('|') && row.endsWith('|');
  return plainInline(
    cells
      ? row.slice(1, -1).replace(/(?<!\\)\|/g, ',').replaceAll('\\|', '|')
      : row.replace(/^(#{1,6}|>)\s+/, ''),
  );
}

export function plainText(markdown: string): string {
  let fence = '';
  const lines = markdown.split('\n').map((line) => {
    const [, mark = '', rest = ''] = FENCE.exec(line) ?? [];
    if (fence) {
      if (!mark.startsWith(fence) || rest.trim()) return line;
      fence = '';
      return '';
    }
    if (!mark || (mark.startsWith('`') && rest.includes('`'))) return plainLine(line);
    fence = mark;
    return '';
  });
  return lines.join(' ').replace(/\s+/g, ' ').trim();
}
