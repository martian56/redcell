const CODE_PHASES: Record<string, string> = {
  Reconnaissance: 'Mapping',
  Exploitation: 'Review',
  'Post-Exploitation': 'Review',
};

export function phaseLabel(phase: string, kind: string | undefined): string {
  return (kind === 'code' && CODE_PHASES[phase]) || phase;
}
