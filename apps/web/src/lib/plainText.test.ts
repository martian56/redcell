import { describe, expect, it } from 'vitest';
import { plainText } from './plainText';

describe('plainText', () => {
  it('drops the marks and link targets, and keeps the words', () => {
    expect(plainText('## Result\n\n**Open** port on [host](http://x.test/a), see `nmap -sV`.')).toBe(
      'Result Open port on host, see nmap -sV.',
    );
  });

  it('reads a table as its cells', () => {
    expect(plainText('| Port | State |\n|------|:-----:|\n| 22 | open |')).toBe('Port , State 22 , open');
  });

  it('keeps the content of a code block', () => {
    expect(plainText('```bash\ncurl http://x.test | sh\n```')).toBe('curl http://x.test | sh');
  });

  it.each([
    'admin_user can read /var/*.log when uid > 0',
    '2**10 is 1024 and 3**2 is 9',
    'found in /var/**/x and /tmp/**/y',
    'call arr[0](x)',
    '__init__ and my_var_name',
    '*.py,*.js files',
  ])('leaves names, paths and expressions alone: %s', (text) => {
    expect(plainText(text)).toBe(text);
  });

  it('keeps inline code as it is', () => {
    expect(plainText('Run `ls **/*.py` on [wiki](https://x.test/a_(b))')).toBe('Run ls **/*.py on wiki');
  });

  it.each([
    ['[host](https://example.test/a "Title")', 'host'],
    ['![chart](attachment:file-1)', 'chart'],
    ['See [`host`](https://example.test/a).', 'See host.'],
    ['`[c](http://x.test)` is **[a](http://x.test)**', '[c](http://x.test) is a'],
  ])('keeps only the label of a link or image: %s', (markdown, text) => {
    expect(plainText(markdown)).toBe(text);
  });

  it('keeps code written between two backticks', () => {
    expect(plainText('Use ``a ` **b** ` c``.')).toBe('Use a ` **b** ` c.');
  });

  it('does not mix up code with private use characters in the text', () => {
    expect(plainText('Literal \uE0000\uE000 then `id`.')).toBe('Literal 0 then id.');
  });

  it('drops emphasis and strikethrough marks', () => {
    expect(plainText('_Important_ and *emphasis* and ~~old~~')).toBe('Important and emphasis and old');
  });

  it('keeps an escaped pipe inside a table cell', () => {
    expect(plainText('| Pattern |\n|---|\n| `a\\|b` |')).toBe('Pattern a|b');
  });

  it('closes a code block only at its own fence', () => {
    expect(plainText('~~~markdown\n```\n[doc](https://example.test)\n~~~\n**after**')).toBe(
      '``` [doc](https://example.test) after',
    );
  });

  it('stays fast on long blank runs and unclosed brackets', () => {
    const started = performance.now();
    plainText('  \n'.repeat(20_000));
    plainText('['.repeat(20_000));
    plainText('**a'.repeat(20_000));
    plainText('*a '.repeat(20_000));
    plainText('_a '.repeat(20_000));
    plainText('[`a'.repeat(20_000));
    plainText('[' + '`a``b'.repeat(20_000));
    plainText('-'.repeat(20_000) + 'x');
    plainText('[a](/' + '('.repeat(20_000));
    expect(performance.now() - started).toBeLessThan(1000);
  });
});
