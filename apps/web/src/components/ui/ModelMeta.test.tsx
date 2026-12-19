import { describe, expect, it } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import type { AvailableModel } from '@redcell/api-client';
import { ModelMeta } from './ModelMeta';
import { Combobox } from './Combobox';
import { modelMetaText } from '@/lib/modelMeta';

describe('ModelMeta', () => {
  it('shows prices and context in muted text', () => {
    render(<ModelMeta facts={{ inputPrice: 0.1, outputPrice: 0.5, context: 1048576 }} />);
    const el = screen.getByText('$0.10 in, $0.50 out, 1M context');
    expect(el).toHaveClass('text-faint');
  });

  it('says what is unknown instead of guessing', () => {
    render(<ModelMeta facts={undefined} />);
    expect(screen.getByText('price unknown, context unknown')).toBeInTheDocument();
  });
});

describe('model picker rows', () => {
  const models: AvailableModel[] = [
    { provider: 'openrouter', providerLabel: 'OpenRouter', model: 'meta/muse-ember', inputPrice: 0.1, outputPrice: 0.5, context: 1048576 },
    { provider: 'openrouter', providerLabel: 'OpenRouter', model: 'acme/new', inputPrice: null, outputPrice: null, context: null },
  ];

  it('puts the provider and the meta under each model name, in the given order', () => {
    render(
      <Combobox
        items={models}
        getKey={(m) => m.model}
        getLabel={(m) => m.model}
        getSublabel={(m) => m.providerLabel}
        getMeta={modelMetaText}
        minWidth={320}
        onSelect={() => undefined}
        trigger={<span>pick</span>}
      />,
    );
    fireEvent.click(screen.getByText('pick'));
    const rows = screen.getAllByRole('button').filter((b) => b.querySelector('[data-meta]'));
    expect(rows.map((r) => r.querySelector('[data-meta]')!.textContent)).toEqual([
      '$0.10 in, $0.50 out, 1M context',
      'price unknown, context unknown',
    ]);
    expect(rows[0]).toHaveTextContent('meta/muse-ember');
    expect(rows[0]).toHaveTextContent('OpenRouter');
  });
});
