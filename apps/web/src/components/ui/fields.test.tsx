import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { Field, GroupField, Segmented, TextInput } from './fields';

describe('Field', () => {
  it('does not change a button group when its label text is clicked', () => {
    const onChange = vi.fn();
    render(
      <GroupField label="Auth">
        <Segmented
          value="credentials"
          options={[
            { value: 'open', label: 'Open' },
            { value: 'credentials', label: 'Credentials' },
          ]}
          onChange={onChange}
        />
      </GroupField>,
    );
    fireEvent.click(screen.getByText('Auth'));
    expect(onChange).not.toHaveBeenCalled();
    expect(screen.getByRole('group', { name: 'Auth' })).toBeTruthy();
  });

  it('keeps the label association for text inputs', () => {
    render(
      <Field label="Username">
        <TextInput value="" onChange={() => undefined} />
      </Field>,
    );
    expect(screen.getByLabelText('Username')).toBeTruthy();
  });
});
