import { describe, expect, it } from 'vitest';
import type { PlanTask } from '@redcell/api-client';
import { eventText, parsePlan, planCounts, planEventLine, planSummary } from './plan';

const tasks: PlanTask[] = [
  { id: '1', title: 'Map hosts', status: 'done' },
  { id: '2', title: 'Probe login', status: 'done' },
  { id: '3', title: 'Test SQL injection', status: 'in_progress' },
  { id: '4', title: 'Check uploads', status: 'pending' },
  { id: '5', title: 'Brute force admin', status: 'dropped', note: 'Out of scope' },
];

describe('planCounts', () => {
  it('leaves dropped tasks out of the total', () => {
    expect(planCounts(tasks)).toEqual({ total: 4, done: 2, inProgress: 1, dropped: 1 });
  });
});

describe('planSummary', () => {
  it('reads as done out of total with extras', () => {
    expect(planSummary(tasks)).toBe('2 of 4 done, 1 in progress, 1 dropped');
  });

  it('omits counts that are zero', () => {
    expect(planSummary(tasks.slice(0, 2))).toBe('2 of 2 done');
  });
});

describe('planEventLine', () => {
  it('summarises a task list', () => {
    expect(planEventLine(JSON.stringify(tasks.slice(0, 4)))).toBe('Plan updated: 2 of 4 done, 1 in progress');
  });

  it('accepts an object wrapping the tasks', () => {
    expect(planEventLine(JSON.stringify({ tasks: tasks.slice(0, 1) }))).toBe('Plan updated: 1 of 1 done');
  });

  it('falls back on bad JSON', () => {
    expect(planEventLine('{not json')).toBe('Plan updated');
  });

  it('falls back on JSON that is not a task list', () => {
    expect(planEventLine('{"foo": 1}')).toBe('Plan updated');
    expect(planEventLine('[{"title": "x", "status": "weird"}]')).toBe('Plan updated');
    expect(planEventLine('[]')).toBe('Plan updated');
  });
});

describe('parsePlan', () => {
  it('returns null for non arrays', () => {
    expect(parsePlan('"text"')).toBeNull();
  });
});

describe('eventText', () => {
  it('formats plan events and passes others through', () => {
    expect(eventText({ type: 'plan', text: JSON.stringify(tasks) })).toBe(
      'Plan updated: 2 of 4 done, 1 in progress, 1 dropped',
    );
    expect(eventText({ type: 'tool', text: 'nmap -sV' })).toBe('nmap -sV');
  });
});
