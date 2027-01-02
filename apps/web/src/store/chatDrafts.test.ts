import { describe, expect, it } from 'vitest';
import { draftPlaybooks, readDraft, useChatDrafts } from './chatDrafts';

describe('useChatDrafts', () => {
  it('keeps drafts separate per key and returns an empty string for unknown keys', () => {
    expect(readDraft('missing')).toBe('');

    useChatDrafts.getState().setDraft('ses-1', 'first draft');
    useChatDrafts.getState().setDraft('ses-2', 'second draft');

    expect(readDraft('ses-1')).toBe('first draft');
    expect(readDraft('ses-2')).toBe('second draft');
    expect(readDraft('ses-3')).toBe('');
  });

  it('removes a key from drafts when set to an empty string', () => {
    useChatDrafts.getState().setDraft('ses-1', 'hello');
    expect(useChatDrafts.getState().drafts).toEqual({ 'ses-1': 'hello' });

    useChatDrafts.getState().setDraft('ses-1', '');
    expect('ses-1' in useChatDrafts.getState().drafts).toBe(false);
    expect(readDraft('ses-1')).toBe('');
  });

  it('keeps the same drafts object when setting the same text again', () => {
    useChatDrafts.getState().setDraft('ses-1', 'same text');
    const before = useChatDrafts.getState().drafts;

    useChatDrafts.getState().setDraft('ses-1', 'same text');
    expect(useChatDrafts.getState().drafts).toBe(before);
  });

  it('removes keys when playbooks are cleared or priority is turned off', () => {
    useChatDrafts.getState().setPlaybooks('ses-1', ['pb-web']);
    useChatDrafts.getState().setPriority('ses-1', true);
    expect(useChatDrafts.getState().playbooks).toEqual({ 'ses-1': ['pb-web'] });
    expect(useChatDrafts.getState().priority).toEqual({ 'ses-1': true });

    useChatDrafts.getState().setPlaybooks('ses-1', []);
    useChatDrafts.getState().setPriority('ses-1', false);
    expect('ses-1' in useChatDrafts.getState().playbooks).toBe(false);
    expect('ses-1' in useChatDrafts.getState().priority).toBe(false);
  });

  it('returns the same empty array reference for keys without playbooks', () => {
    const state = useChatDrafts.getState();
    const first = draftPlaybooks(state, 'ses-1');
    const second = draftPlaybooks(state, 'ses-2');

    expect(first).toEqual([]);
    expect(first).toBe(second);
  });
});
