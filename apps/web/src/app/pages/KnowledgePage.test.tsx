import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Link, MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { createMockClient, type ApiClient, type EngagementMemory, type KnowledgeEntry, type ListQuery } from '@redcell/api-client';
import { useToasts } from '@/components/ui/toast';

const h = vi.hoisted(() => ({ client: null as unknown as ApiClient }));

vi.mock('@/lib/api', () => ({ useApi: () => h.client }));

import { KnowledgePage } from './KnowledgePage';

const DETAIL =
  'Search is unavailable: the query could not be embedded. Check the provider and its API key in Settings.';

function renderAt(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <KnowledgePage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('KnowledgePage search', () => {
  beforeEach(() => {
    h.client = createMockClient();
  });

  it('shows the server message when a search fails and clears it after a successful retry', async () => {
    const search = vi
      .spyOn(h.client.memory, 'search')
      .mockRejectedValueOnce(Object.assign(new Error('503 Service Unavailable on /memory/search'), { status: 503, detail: DETAIL }))
      .mockResolvedValueOnce([]);
    renderAt('/knowledge?q=sqli');
    expect(await screen.findByRole('alert')).toHaveTextContent(DETAIL);
    expect(screen.queryByText(/503/)).toBeNull();
    expect(screen.getByPlaceholderText('Semantic search...')).toBeEnabled();

    fireEvent.click(screen.getByRole('button', { name: 'Search' }));
    expect(await screen.findByText('No results found. Try a different query.')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).toBeNull();
    expect(search).toHaveBeenCalledTimes(2);
  });

  it('falls back to a plain sentence and goes away when the search is cleared', async () => {
    vi.spyOn(h.client.memory, 'search').mockRejectedValueOnce(new Error('Failed to fetch'));
    renderAt('/knowledge?q=sqli');
    expect(await screen.findByRole('alert')).toHaveTextContent('The search could not be completed. Please try again.');
    fireEvent.click(screen.getByRole('button', { name: 'Clear' }));
    await waitFor(() => expect(screen.queryByRole('alert')).toBeNull());
    expect(screen.getByPlaceholderText('Semantic search...')).toHaveValue('');
  });
});

function Where() {
  const location = useLocation();
  return <div data-testid="where">{location.search}</div>;
}

function renderWithUrl(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <KnowledgePage />
        <Where />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('KnowledgePage origins', () => {
  beforeEach(() => {
    h.client = createMockClient();
  });

  it('shows where entries came from, with a link to the run they were learned in', async () => {
    renderWithUrl('/knowledge?tab=knowledge');
    const learned = (await screen.findByText(/^Search endpoints on Express/)).closest('tr')!;
    const link = await within(learned).findByRole('link');
    expect(link).toHaveAttribute('href', '/sessions/ses-initech?run=run-initech-1');
    expect(within(learned).getByText('Seen in 2 sessions')).toBeInTheDocument();
    expect(within(learned).getByText('70%')).toBeInTheDocument();
    expect(screen.getByText('Imported from owasp-wstg')).toBeInTheDocument();
    expect(screen.getAllByText('Written by the operator')).toHaveLength(2);
  });

  it('keeps the origin filter in the URL', async () => {
    renderWithUrl('/knowledge?tab=knowledge&origin=learned');
    expect(await screen.findByText(/^Brute forcing the login/)).toBeInTheDocument();
    expect(screen.queryByText(/^WSTG-SESS-10/)).toBeNull();
    expect(screen.getByRole('button', { name: 'Learned from runs' })).toHaveAttribute('aria-pressed', 'true');

    fireEvent.click(screen.getByRole('button', { name: 'Imported' }));
    expect(await screen.findByText(/^WSTG-SESS-10/)).toBeInTheDocument();
    expect(screen.getByTestId('where')).toHaveTextContent('?tab=knowledge&origin=imported');

    fireEvent.click(screen.getByRole('button', { name: 'All' }));
    await waitFor(() => expect(screen.getByTestId('where').textContent).toBe('?tab=knowledge'));
  });

  it('lets the origin filter buttons wrap onto a second row instead of overflowing the control', async () => {
    renderAt('/knowledge?tab=knowledge');
    const group = await screen.findByRole('group', { name: 'Origin' });
    expect(group).toHaveClass('seg', 'flex-wrap');
    expect(within(group).getAllByRole('button').map((b) => b.textContent)).toEqual([
      'All',
      'Learned from runs',
      'Imported',
      'Written by the operator',
    ]);
  });

  it('selects the entry named in the URL, even when the list does not hold it', async () => {
    const list = await h.client.memory.knowledge();
    vi.spyOn(h.client.memory, 'knowledge').mockResolvedValue(list.slice(0, 1));
    renderWithUrl('/knowledge?tab=knowledge&entry=ke-4');
    const row = (await screen.findByText(/^Ask for a test account/)).closest('tr')!;
    expect(row).toHaveAttribute('aria-current', 'true');
    fireEvent.click(within(row).getByRole('button', { name: /^Ask for a test account/ }));
    expect(screen.getByTestId('where').textContent).toBe('?tab=knowledge');
  });

  it('keeps a linked entry selected when deleting it fails, so it can be tried again', async () => {
    const list = await h.client.memory.knowledge();
    vi.spyOn(h.client.memory, 'knowledge').mockResolvedValue(list.slice(0, 1));
    const remove = vi.spyOn(h.client.memory, 'deleteKnowledge').mockRejectedValueOnce(new Error('500'));
    renderWithUrl('/knowledge?tab=knowledge&entry=ke-4');
    const row = (await screen.findByText(/^Ask for a test account/)).closest('tr')!;
    fireEvent.click(within(row).getByRole('button', { name: 'Delete' }));
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(useToasts.getState().toasts.map((t) => t.title)).toContain('Failed to delete entry'));
    expect(screen.getByTestId('where').textContent).toBe('?tab=knowledge&entry=ke-4');
    fireEvent.click(within(screen.getByText(/^Ask for a test account/).closest('tr')!).getByRole('button', { name: 'Delete' }));
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(screen.getByTestId('where').textContent).toBe('?tab=knowledge'));
    expect(remove).toHaveBeenCalledTimes(2);
  });

  it('does not pull the operator back when a delete finishes after they left the page', async () => {
    let finish: () => void = () => undefined;
    vi.spyOn(h.client.memory, 'deleteKnowledge').mockReturnValueOnce(new Promise<void>((r) => (finish = r)));
    const Path = () => <div data-testid="path">{useLocation().pathname}</div>;
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter initialEntries={['/knowledge?tab=knowledge&entry=ke-4']}>
          <Link to="/sessions">Leave</Link>
          <Routes>
            <Route path="/knowledge" element={<KnowledgePage />} />
            <Route path="/sessions" element={<p>Sessions</p>} />
          </Routes>
          <Path />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    const row = (await screen.findByText(/^Ask for a test account/)).closest('tr')!;
    fireEvent.click(within(row).getByRole('button', { name: 'Delete' }));
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(h.client.memory.deleteKnowledge).toHaveBeenCalled());
    fireEvent.click(screen.getByText('Leave'));
    expect(screen.getByTestId('path')).toHaveTextContent('/sessions');
    await act(async () => {
      finish();
      await new Promise((r) => setTimeout(r, 20));
    });
    expect(screen.getByTestId('path')).toHaveTextContent('/sessions');
  });

  it('says so when the linked entry was deleted', async () => {
    renderWithUrl('/knowledge?tab=knowledge&entry=ke-gone');
    expect(await screen.findByText('The linked entry no longer exists.')).toBeInTheDocument();
  });

  it('draws the text fields of the entry form as form controls', async () => {
    renderAt('/knowledge');
    fireEvent.click(await screen.findByRole('button', { name: 'Add entry' }));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByLabelText('Content')).toHaveClass('textarea');
    expect(within(dialog).getByLabelText('Tags (comma-separated)')).toHaveClass('input');
    expect(within(dialog).getByLabelText('Confidence (0.0 to 1.0)')).toHaveClass('input');
  });

  it('opens an empty form again after saving a new entry', async () => {
    renderAt('/knowledge');
    fireEvent.click(await screen.findByRole('button', { name: 'Add entry' }));
    let dialog = await screen.findByRole('dialog');
    fireEvent.change(within(dialog).getByLabelText('Content'), { target: { value: 'Use a fresh token.' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'vulnerability' }));
    fireEvent.change(within(dialog).getByLabelText('Tags (comma-separated)'), { target: { value: 'auth, token' } });
    fireEvent.change(within(dialog).getByLabelText('Confidence (0.0 to 1.0)'), { target: { value: '0.4' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Add' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());

    fireEvent.click(screen.getByRole('button', { name: 'Add entry' }));
    dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByLabelText('Content')).toHaveValue('');
    expect(within(dialog).getByLabelText('Tags (comma-separated)')).toHaveValue('');
    expect(within(dialog).getByLabelText('Confidence (0.0 to 1.0)')).toHaveValue(1);
    expect(within(dialog).getByText('technique')).toHaveClass('active');
  });

  it('keeps a reopened form when an earlier save finishes', async () => {
    let finish: (entry: KnowledgeEntry) => void = () => undefined;
    const saved = await h.client.memory.knowledgeEntry('ke-4');
    useToasts.setState({ toasts: [] });
    vi.spyOn(h.client.memory, 'createKnowledge').mockReturnValueOnce(new Promise((resolve) => { finish = resolve; }));
    renderAt('/knowledge');
    fireEvent.click(await screen.findByRole('button', { name: 'Add entry' }));
    fireEvent.change(await screen.findByLabelText('Content'), { target: { value: 'First entry' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add' }));
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());

    fireEvent.click(screen.getByRole('button', { name: 'Add entry' }));
    fireEvent.change(await screen.findByLabelText('Content'), { target: { value: 'Second entry' } });
    await act(async () => finish(saved));
    await waitFor(() => expect(useToasts.getState().toasts.map((t) => t.title)).toContain('Knowledge entry created'));
    expect(screen.getByLabelText('Content')).toHaveValue('Second entry');
  });

  it('still edits and deletes entries', async () => {
    renderWithUrl('/knowledge?tab=knowledge&entry=ke-4');
    const row = (await screen.findByText(/^Ask for a test account/)).closest('tr')!;
    fireEvent.click(within(row).getByRole('button', { name: 'Edit' }));
    fireEvent.change(screen.getByPlaceholderText(/^Describe the technique/), { target: { value: 'Ask for two accounts.' } });
    fireEvent.click(screen.getByRole('button', { name: 'Update' }));
    const edited = (await screen.findByText('Ask for two accounts.', { selector: 'button' })).closest('tr')!;
    fireEvent.click(within(edited).getByRole('button', { name: 'Delete' }));
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(screen.queryByText('Ask for two accounts.')).toBeNull());
    await waitFor(() => expect(screen.getByTestId('where').textContent).toBe('?tab=knowledge'));
  });
});

const numbered = (count: number): KnowledgeEntry[] =>
  Array.from({ length: count }, (_, i) => ({
    id: `ke-n${i + 1}`,
    content: `Lesson ${i + 1}`,
    category: 'technique',
    tags: [],
    sourceSessions: [],
    confidence: 1,
    createdAt: '2026-12-01T09:00:00Z',
    updatedAt: '2026-12-01T09:00:00Z',
  }));

const paged = <T,>(rows: T[]) => async (params?: ListQuery) => {
  const from = params?.offset ?? 0;
  return rows.slice(from, from + (params?.limit ?? 50));
};

describe('KnowledgePage paging', () => {
  beforeEach(() => {
    h.client = createMockClient();
  });

  it('says how many entries there are and loads the rest', async () => {
    vi.spyOn(h.client.memory, 'knowledge').mockImplementation(paged(numbered(80)));
    vi.spyOn(h.client.memory, 'knowledgeCount').mockResolvedValue({ total: 80 });
    renderAt('/knowledge?tab=knowledge');
    expect(await screen.findByText('Showing 50 of 80')).toBeInTheDocument();
    expect(screen.queryByText('Lesson 80')).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: 'Load more' }));
    expect(await screen.findByText('Showing 80 of 80')).toBeInTheDocument();
    expect(screen.getByText('Lesson 80')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Load more' })).toBeNull();
  });

  it('offers nothing more when one full page holds every entry', async () => {
    vi.spyOn(h.client.memory, 'knowledge').mockImplementation(paged(numbered(50)));
    vi.spyOn(h.client.memory, 'knowledgeCount').mockResolvedValue({ total: 50 });
    renderAt('/knowledge?tab=knowledge');
    expect(await screen.findByText('Showing 50 of 50')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Load more' })).toBeNull();
  });

  it('keeps the loaded entries and offers another try when the next page fails', async () => {
    const pages = paged(numbered(60));
    const list = vi.spyOn(h.client.memory, 'knowledge').mockImplementation(pages);
    vi.spyOn(h.client.memory, 'knowledgeCount').mockResolvedValue({ total: 60 });
    renderAt('/knowledge?tab=knowledge');
    await screen.findByText('Showing 50 of 60');
    list.mockRejectedValueOnce(new Error('500'));
    fireEvent.click(screen.getByRole('button', { name: 'Load more' }));
    expect(await screen.findByText('Could not load more.')).toBeInTheDocument();
    expect(screen.getByText('Lesson 1')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Load more' }));
    expect(await screen.findByText('Showing 60 of 60')).toBeInTheDocument();
    expect(screen.queryByText('Could not load more.')).toBeNull();
  });

  it('counts only the entries of the chosen origin', async () => {
    renderAt('/knowledge?tab=knowledge&origin=learned');
    expect(await screen.findByText('Showing 2 of 2')).toBeInTheDocument();
  });

  it('pages the engagement history and opens a whole summary', async () => {
    const memories: EngagementMemory[] = Array.from({ length: 51 }, (_, i) => ({
      id: `em-${i + 1}`,
      sessionId: 'ses-initech',
      runId: 'run-initech-1',
      summary: `Run ${i + 1}\nSecond line ${i + 1}\nLast line ${i + 1}`,
      category: 'general',
      tags: ['web'],
      createdAt: '2026-12-01T09:00:00Z',
    }));
    vi.spyOn(h.client.memory, 'engagements').mockImplementation(paged(memories));
    vi.spyOn(h.client.memory, 'engagementCount').mockResolvedValue({ total: 51 });
    renderAt('/knowledge?tab=engagements');
    await screen.findByText('Showing 50 of 51');
    fireEvent.click(screen.getByRole('button', { name: 'Load more' }));
    await screen.findByText('Showing 51 of 51');

    expect(screen.queryByText(/Last line 51/)).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /^Run 51/ }));
    const dialog = screen.getByRole('dialog', { name: 'Engagement summary' });
    expect(dialog).toHaveTextContent('Run 51 Second line 51 Last line 51');
    expect(await within(dialog).findByRole('link')).toHaveAttribute('href', '/sessions/ses-initech?run=run-initech-1');

    fireEvent.click(within(dialog).getByRole('button', { name: 'Close' }));
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  describe('engagement summary dialog', () => {
    const memory: EngagementMemory = {
      id: 'em-1',
      sessionId: 'ses-initech',
      runId: 'run-initech-1',
      summary: 'Found an open admin panel\nLast line',
      category: 'general',
      tags: [],
      createdAt: '2026-12-01T09:00:00Z',
    };

    const openSummary = async () => {
      vi.spyOn(h.client.memory, 'engagements').mockResolvedValue([memory]);
      renderAt('/knowledge?tab=engagements');
      const row = await screen.findByRole('button', { name: /^Found an open admin panel/ });
      row.focus();
      fireEvent.click(row);
      return { row, dialog: screen.getByRole('dialog', { name: 'Engagement summary' }) };
    };

    it('moves focus to the summary and back to the row when it closes', async () => {
      const { row, dialog } = await openSummary();
      expect(within(dialog).getByRole('region', { name: 'Full summary' })).toHaveFocus();
      fireEvent.keyDown(document.activeElement!, { key: 'Escape' });
      expect(screen.queryByRole('dialog')).toBeNull();
      expect(row).toHaveFocus();
    });

    it('links to the run when the session list has not loaded', async () => {
      vi.spyOn(h.client.sessions, 'list').mockReturnValue(new Promise(() => undefined));
      const { dialog } = await openSummary();
      expect(within(dialog).getByRole('link', { name: 'Open run' })).toHaveAttribute(
        'href',
        '/sessions/ses-initech?run=run-initech-1',
      );
    });

    it('names the session in the link once the list has loaded', async () => {
      const sessions = await h.client.sessions.list();
      const { dialog } = await openSummary();
      const name = sessions.find((s) => s.id === 'ses-initech')!.name;
      expect(await within(dialog).findByRole('link', { name })).toHaveAttribute(
        'href',
        '/sessions/ses-initech?run=run-initech-1',
      );
    });

    it('drops its inner fixed scroll limit on phones', async () => {
      const { dialog } = await openSummary();
      const region = within(dialog).getByRole('region', { name: 'Full summary' });
      expect(region).toHaveClass('max-h-[60vh]', 'overflow-y-auto', 'phone:max-h-none', 'phone:overflow-visible');
      expect(region.style.maxHeight).toBe('');
    });
  });
});

describe('KnowledgePage colors', () => {
  const tokens = readFileSync(resolve(import.meta.dirname, '../../styles/tokens.css'), 'utf8');
  const token = (value: string) => /var\((--[\w-]+)\)/.exec(value)?.[1] ?? '';

  beforeEach(() => {
    h.client = createMockClient();
  });

  it.each([
    [0.4, '--crit'],
    [0.6, '--med'],
    [0.9, '--ok'],
  ])('draws the confidence bar of an entry at %s with defined colors', async (confidence, fill) => {
    const [entry] = await h.client.memory.knowledge();
    vi.spyOn(h.client.memory, 'knowledge').mockResolvedValue([{ ...entry!, confidence }]);
    renderAt('/knowledge?tab=knowledge');
    const track = (await screen.findByText(`${confidence * 100}%`)).previousElementSibling as HTMLElement;
    const bar = track.firstElementChild as HTMLElement;
    expect(token(bar.style.background)).toBe(fill);
    expect(tokens).toContain(`${fill}:`);
    expect(token(track.style.background)).toBe('--line');
    expect(tokens).toContain('--line:');
  });

  it('draws the line between search results with a defined color', async () => {
    const [entry] = await h.client.memory.knowledge();
    vi.spyOn(h.client.memory, 'search').mockResolvedValue([{ ...entry!, content: 'Found entry' }]);
    renderAt('/knowledge?q=sqli');
    const row = (await screen.findAllByText('Found entry')).map((el) => el.closest<HTMLElement>('.fitem')).find(Boolean)!;
    expect(token(row.style.borderBottom)).toBe('--line');
    expect(tokens).toContain('--line:');
  });
});

describe('KnowledgePage search results', () => {
  beforeEach(() => {
    h.client = createMockClient();
  });

  const resultRow = (text: string) =>
    screen.getAllByText(text).map((el) => el.closest<HTMLElement>('button.fitem')).find(Boolean)!;

  async function searchFor(results: (KnowledgeEntry | EngagementMemory)[], path = '/knowledge?q=sqli') {
    vi.spyOn(h.client.memory, 'search').mockResolvedValue(results);
    renderWithUrl(path);
    await screen.findByRole('button', { name: 'Clear' });
  }

  async function entries() {
    return h.client.memory.knowledge();
  }

  function memory(summary: string): EngagementMemory {
    return {
      id: 'em-found',
      sessionId: 'ses-initech',
      runId: 'run-initech-1',
      summary,
      category: 'technique',
      tags: [],
      createdAt: new Date().toISOString(),
    };
  }

  it('selects the entry of a knowledge result', async () => {
    const [entry] = await entries();
    await searchFor([entry!]);
    fireEvent.click(resultRow(entry!.content));
    expect(screen.getByTestId('where')).toHaveTextContent(`entry=${entry!.id}`);
    await waitFor(() => expect(document.querySelector('tr[aria-current="true"]')).toHaveTextContent(entry!.content));
  });

  it('opens the summary of an engagement result', async () => {
    await searchFor([memory('Found a summary')]);
    fireEvent.click(resultRow('Found a summary'));
    const dialog = await screen.findByRole('dialog', { name: 'Engagement summary' });
    expect(within(dialog).getByRole('region', { name: 'Full summary' })).toHaveTextContent('Found a summary');
  });

  it('shows the knowledge tab when a result is picked from the engagement history', async () => {
    const [entry] = await entries();
    await searchFor([entry!], '/knowledge?tab=engagements&q=sqli');
    fireEvent.click(resultRow(entry!.content));
    await waitFor(() => expect(document.querySelector('tr[aria-current="true"]')).toHaveTextContent(entry!.content));
    expect(screen.getByRole('button', { name: 'Knowledge Base' })).toHaveAttribute('aria-pressed', 'true');
  });

  it('drops an origin filter that would hide the picked entry', async () => {
    const imported = (await entries()).find((k) => k.content.startsWith('WSTG-SESS-10'))!;
    await searchFor([imported], '/knowledge?origin=learned&q=sqli');
    fireEvent.click(resultRow(imported.content));
    await waitFor(() => expect(document.querySelector('tr[aria-current="true"]')).toHaveTextContent('WSTG-SESS-10'));
    expect(screen.getByRole('button', { name: 'All' })).toHaveAttribute('aria-pressed', 'true');
  });

  it('keeps an origin filter that already shows the picked entry', async () => {
    const imported = (await entries()).find((k) => k.content.startsWith('WSTG-SESS-10'))!;
    await searchFor([imported], '/knowledge?origin=imported&q=sqli');
    fireEvent.click(resultRow(imported.content));
    expect(screen.getByTestId('where')).toHaveTextContent('origin=imported');
    expect(screen.getByTestId('where')).toHaveTextContent(`entry=${imported.id}`);
  });

  it.each([
    ['empty text', '', ''],
    ['200 characters', 'a'.repeat(200), 'a'.repeat(200)],
    ['201 characters', 'a'.repeat(201), `${'a'.repeat(200)}...`],
    ['an emoji as the 200th character', `${'a'.repeat(199)}\u{1F600}`, `${'a'.repeat(199)}\u{1F600}`],
    ['an emoji across the cut', `${'a'.repeat(199)}\u{1F600}b`, `${'a'.repeat(199)}\u{1F600}...`],
    ['a space before the cut', `${'a'.repeat(199)} b`, `${'a'.repeat(199)}...`],
  ])('shortens a result with %s', async (_name, content, shown) => {
    const [entry] = await entries();
    await searchFor([{ ...entry!, content }, memory(content)]);
    const rows = [...document.querySelectorAll('button.fitem .ftt')];
    expect(rows.map((el) => el.textContent)).toEqual([shown, shown]);
  });

});
