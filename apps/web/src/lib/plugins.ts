import type { Plugin, PluginLeftOut, PluginSkillPreview } from '@redcell/api-client';

export const SUGGESTED_PLUGIN = 'martian56/redcell-skills';

export function pluginSourceLabel(source: string): string {
  return source.startsWith('zip:') ? `Zip: ${source.slice(4)}` : source;
}

const LEFT_OUT: Record<PluginLeftOut['kind'], [string, string]> = {
  hooks: ['hook file', 'hook files'],
  mcp: ['MCP server file', 'MCP server files'],
  agents: ['agent definition', 'agent definitions'],
  scripts: ['script', 'scripts'],
  binaries: ['binary', 'binaries'],
  other: ['other file', 'other files'],
};

export function leftOutText(leftOut: PluginLeftOut[]): string {
  const total = leftOut.reduce((sum, item) => sum + item.count, 0);
  if (!total) return '';
  const parts = leftOut.map(({ kind, count }) => `${count} ${LEFT_OUT[kind][count === 1 ? 0 : 1]}`);
  return `${countLabel(total, 'file')} not imported: ${parts.join(', ')}`;
}

const KINDS: Record<PluginSkillPreview['kind'], string> = {
  skill: '',
  command: 'Slash command, ',
  rule: 'Rule, ',
  context: 'Context file, ',
};

export function kindPrefix(skill: PluginSkillPreview): string {
  return KINDS[skill.kind];
}

export function shortCommit(commit: string): string {
  return commit.replace(/^sha256:/, '').slice(0, 7);
}

export function pluginVersion(plugin: Pick<Plugin, 'version' | 'commit'>): string {
  return plugin.version || shortCommit(plugin.commit);
}

export function installable(skill: PluginSkillPreview): boolean {
  return skill.valid && !skill.collides;
}

export function sizeLabel(bytes: number): string {
  return bytes < 1024 ? `${bytes} B` : `${Math.round(bytes / 1024)} KB`;
}

export function countLabel(n: number, one: string): string {
  return `${n} ${one}${n === 1 ? '' : 's'}`;
}

export function capitalize(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1);
}
