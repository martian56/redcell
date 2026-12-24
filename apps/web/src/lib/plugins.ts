import type { Plugin, PluginSkillPreview } from '@redcell/api-client';

export const SUGGESTED_PLUGIN = 'martian56/redcell-skills';

export function pluginSourceLabel(source: string): string {
  return source.startsWith('zip:') ? `Zip: ${source.slice(4)}` : source;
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
