import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter, useLocation, useNavigate } from 'react-router-dom';
import { oneOf, useUrlState } from './urlState';

const VIEWS = ['list', 'grid', 'map'] as const;
type View = (typeof VIEWS)[number];

let goBack: () => void = () => {};

function Probe() {
  const [view, setView] = useUrlState<View>('view', { default: 'list', parse: oneOf(VIEWS) });
  const [sort, setSort] = useUrlState<string>('sort', { default: 'new', history: 'replace' });
  const [page, setPage] = useUrlState<number>('page', {
    default: 1,
    parse: (raw) => (/^\d+$/.test(raw) && Number(raw) > 0 ? Number(raw) : undefined),
  });
  const [q, setQ] = useUrlState<string>('q', { default: '', debounce: 200 });
  const location = useLocation();
  const navigate = useNavigate();
  goBack = () => navigate(-1);
  return (
    <div>
      <span data-testid="view">{view}</span>
      <span data-testid="sort">{sort}</span>
      <span data-testid="page">{page}</span>
      <span data-testid="where">{location.search}</span>
      <input aria-label="search" value={q} onChange={(e) => setQ(e.target.value)} />
      <button type="button" onClick={() => setView('grid')}>
        grid
      </button>
      <button type="button" onClick={() => setView('list')}>
        list
      </button>
      <button type="button" onClick={() => setSort('old')}>
        old
      </button>
      <button
        type="button"
        onClick={() => {
          setView('map');
          setPage(3);
          setSort('top');
        }}
      >
        all
      </button>
    </div>
  );
}

function renderProbe(url = '/things') {
  return render(
    <MemoryRouter initialEntries={['/home', url]} initialIndex={1}>
      <Probe />
    </MemoryRouter>,
  );
}

const text = (id: string) => screen.getByTestId(id).textContent;
const click = (name: string) => fireEvent.click(screen.getByRole('button', { name }));

describe('useUrlState', () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it('uses the default and leaves it out of the URL', () => {
    renderProbe();
    expect(text('view')).toBe('list');
    expect(text('page')).toBe('1');
    expect(text('where')).toBe('');
    click('grid');
    expect(text('where')).toBe('?view=grid');
    click('list');
    expect(text('where')).toBe('');
  });

  it('reads values from the URL and falls back to the default when they are invalid', () => {
    const { unmount } = renderProbe('/things?view=map&page=4&sort=old');
    expect(text('view')).toBe('map');
    expect(text('page')).toBe('4');
    expect(text('sort')).toBe('old');
    unmount();
    renderProbe('/things?view=cube&page=-2&sort=');
    expect(text('view')).toBe('list');
    expect(text('page')).toBe('1');
    expect(text('sort')).toBe('new');
  });

  it('pushes navigation worthy changes so Back returns to them', () => {
    renderProbe();
    click('grid');
    expect(text('view')).toBe('grid');
    act(() => goBack());
    expect(text('view')).toBe('list');
    expect(text('where')).toBe('');
  });

  it('replaces the entry for replace changes', () => {
    renderProbe('/things?view=grid');
    click('old');
    expect(text('where')).toBe('?view=grid&sort=old');
    act(() => goBack());
    expect(text('where')).toBe('');
    expect(text('view')).toBe('list');
  });

  it('keeps several keys written together and makes one history entry', () => {
    renderProbe('/things?q=abc');
    click('all');
    expect(text('where')).toBe('?q=abc&view=map&page=3&sort=top');
    act(() => goBack());
    expect(text('where')).toBe('?q=abc');
  });

  it('shows typed text at once and writes it to the URL after a pause, replacing the entry', () => {
    vi.useFakeTimers();
    renderProbe('/things?view=grid');
    const input = screen.getByLabelText('search');
    fireEvent.change(input, { target: { value: 'ad' } });
    fireEvent.change(input, { target: { value: 'admin' } });
    expect(input).toHaveValue('admin');
    expect(text('where')).toBe('?view=grid');
    act(() => {
      vi.advanceTimersByTime(250);
    });
    expect(text('where')).toBe('?view=grid&q=admin');
    expect(input).toHaveValue('admin');
    act(() => goBack());
    expect(text('where')).toBe('');
  });
});

describe('instant url state', () => {
  function Instant() {
    const [view, setView] = useUrlState<View>('view', { default: 'list', parse: oneOf(VIEWS), instant: true });
    const navigate = useNavigate();
    return (
      <div>
        <span data-testid="instant">{view}</span>
        <button type="button" onClick={() => setView('grid')}>
          show grid
        </button>
        <button type="button" onClick={() => navigate(-1)}>
          back
        </button>
      </div>
    );
  }

  it('follows the URL again after the click has been saved', () => {
    render(
      <MemoryRouter initialEntries={['/']}>
        <Instant />
      </MemoryRouter>,
    );
    fireEvent.click(screen.getByRole('button', { name: 'show grid' }));
    expect(screen.getByTestId('instant')).toHaveTextContent('grid');
    fireEvent.click(screen.getByRole('button', { name: 'back' }));
    expect(screen.getByTestId('instant')).toHaveTextContent('list');
  });
});
