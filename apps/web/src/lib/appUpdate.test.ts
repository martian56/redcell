import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { trackUnsavedInput, whenFree } from './appUpdate';

const unsaved = trackUnsavedInput();

function type(el: HTMLInputElement, value: string) {
  el.value = value;
  el.dispatchEvent(new Event('input', { bubbles: true }));
}

beforeEach(() => vi.useFakeTimers());
afterEach(() => {
  vi.useRealTimers();
  document.body.innerHTML = '';
});

it('updates at once when nothing is being edited', () => {
  document.body.innerHTML = '<input value="saved" />';
  const run = vi.fn();
  whenFree(unsaved, run);
  expect(run).toHaveBeenCalledTimes(1);
});

it('waits while a form holds typed text and updates once it is gone', () => {
  document.body.innerHTML = '<input />';
  const input = document.querySelector('input')!;
  type(input, 'half a brief');
  const run = vi.fn();
  whenFree(unsaved, run);
  whenFree(unsaved, run);
  vi.advanceTimersByTime(60_000);
  expect(run).not.toHaveBeenCalled();
  input.remove();
  vi.advanceTimersByTime(60_000);
  expect(run).toHaveBeenCalledTimes(1);
});

it('does not wait for a filter or for a form that has been saved', () => {
  document.body.innerHTML =
    '<input data-unsaved="false" /><section data-unsaved="true"><input /><input data-unsaved="true" /></section>';
  const [filter, field, separate] = document.querySelectorAll('input');
  type(filter!, 'sql');
  expect(unsaved()).toBe(false);

  type(field!, 'Initech');
  expect(unsaved()).toBe(true);
  document.querySelector('section')!.dataset.unsaved = 'false';
  expect(unsaved()).toBe(false);

  type(separate!, 'token');
  expect(unsaved()).toBe(true);
});

it('does not wait for a checkbox', () => {
  document.body.innerHTML = '<input type="checkbox" />';
  document.querySelector('input')!.click();
  expect(unsaved()).toBe(false);
});

it('waits for an open dialog', () => {
  document.body.innerHTML = '<div role="dialog" aria-modal="true"></div>';
  const run = vi.fn();
  whenFree(unsaved, run);
  expect(run).not.toHaveBeenCalled();
  document.body.innerHTML = '';
  vi.advanceTimersByTime(3000);
  expect(run).toHaveBeenCalledTimes(1);
});
