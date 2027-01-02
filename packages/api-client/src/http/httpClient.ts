// HTTP/WS implementation of ApiClient.

import type { ApiClient, LinkListener, Unsubscribe } from '../client';
import type { PluginInput } from '../types';
import { noteServerDate } from '../clock';

const READY_WAIT_MS = 3000;

function resolveWsUrl(url: string): string {
  if (/^wss?:\/\//i.test(url)) return url;
  if (typeof window === 'undefined') return url;
  const scheme = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  const path = url.startsWith('/') ? url : `/${url}`;
  return `${scheme}//${window.location.host}${path}`;
}

function extractDetail(body: { detail?: unknown } | null | undefined): string | undefined {
  const raw = body?.detail;
  if (typeof raw === 'string') return raw;
  if (Array.isArray(raw)) {
    const msgs = raw
      .map((item) =>
        typeof item === 'object' && item !== null && typeof (item as { msg?: unknown }).msg === 'string'
          ? (item as { msg: string }).msg
          : '',
      )
      .filter(Boolean);
    if (msgs.length > 0) return msgs.join('; ');
  }
  return undefined;
}

export interface HttpClientOptions {
  onUnauthorized?: () => void;
}

export function createHttpClient(baseUrl: string, rawWsUrl: string, options: HttpClientOptions = {}): ApiClient {
  const wsUrl = resolveWsUrl(rawWsUrl);
  const liveSockets = new Set<() => void>();
  let logins = 0;
  const call = async (path: string, init: RequestInit): Promise<Response> => {
    const login = path === '/auth/login';
    const startedAt = logins;
    const sentAt = Date.now();
    const res = await fetch(`${baseUrl}${path}`, init);
    noteServerDate(res.headers.get('date'), sentAt, Date.now());
    if (login && res.ok) logins += 1;
    if (res.status === 401 && !login && startedAt === logins) options.onUnauthorized?.();
    return res;
  };
  const req = async <T>(path: string, init?: RequestInit): Promise<T> => {
    const res = await call(path, {
      headers: { 'content-type': 'application/json' },
      credentials: 'include',
      ...init,
    });
    if (!res.ok) {
      let detail: string | undefined;
      try {
        const body = (await res.json()) as { detail?: unknown };
        detail = extractDetail(body);
      } catch {
        detail = undefined;
      }
      const wait = Number(res.headers.get('retry-after'));
      throw Object.assign(new Error(`${res.status} ${res.statusText} on ${path}`), {
        status: res.status,
        detail,
        ...(wait > 0 ? { retryAfter: wait } : {}),
      });
    }
    if (res.status === 204) return undefined as T;
    return (await res.json()) as T;
  };

  const openSocket = (
    path: string,
    onFrame: (frame: string, ready: boolean) => void,
    onLink?: LinkListener,
    reportFirst = false,
  ): Unsubscribe => {
    let ws: WebSocket | null = null;
    let closed = false;
    let down = false;
    let owed = reportFirst;
    let retry: ReturnType<typeof setTimeout> | undefined;
    let waiting: ReturnType<typeof setTimeout> | undefined;
    let delay = 1000;
    const open = () => {
      if (closed) return;
      const sock = new WebSocket(`${wsUrl}/${path}?ready=1`);
      ws = sock;
      let ready = false;
      let live = false;
      let assumed = false;
      const settle = () => {
        clearTimeout(waiting);
        live = true;
        delay = 1000;
        if (!down && !owed) return;
        assumed = !ready;
        down = false;
        owed = false;
        onLink?.(true);
      };
      sock.onopen = () => {
        if (closed || live) return;
        waiting = setTimeout(settle, READY_WAIT_MS);
      };
      sock.onmessage = (ev) => {
        if (closed) return;
        const frame: unknown = ev.data;
        if (typeof frame !== 'string') {
          if (ready) return;
          ready = true;
          owed ||= assumed;
          settle();
          return;
        }
        if (!live) settle();
        onFrame(frame, ready);
      };
      sock.onclose = () => {
        if (closed || ws !== sock) return;
        clearTimeout(waiting);
        retry = setTimeout(open, delay);
        delay = Math.min(delay * 2, 30_000);
        if (down) return;
        down = true;
        onLink?.(false);
      };
    };
    const reconnect = () => {
      if (closed) return;
      clearTimeout(retry);
      clearTimeout(waiting);
      delay = 1000;
      owed = true;
      const prev = ws;
      ws = null;
      prev?.close();
      open();
    };
    liveSockets.add(reconnect);
    open();
    return () => {
      closed = true;
      liveSockets.delete(reconnect);
      clearTimeout(retry);
      clearTimeout(waiting);
      ws?.close();
    };
  };

  const subscribe = (
    channel: string,
    id: string,
    cb: (msg: unknown) => void,
    onLink?: LinkListener,
  ): Unsubscribe =>
    openSocket(
      `${channel}/${encodeURIComponent(id)}`,
      (frame) => {
        let msg: unknown;
        try {
          msg = JSON.parse(frame);
        } catch {
          msg = frame;
        }
        cb(msg);
      },
      onLink,
    );

  const json = (body: unknown): RequestInit => ({ method: 'POST', body: JSON.stringify(body) });

  const pluginForm = (input: PluginInput, fields: Record<string, string> = {}): RequestInit => {
    const fd = new FormData();
    if ('file' in input) fd.append('file', input.file, input.file.name);
    else fd.append('source', input.source);
    if (input.plugin) fd.append('plugin', input.plugin);
    for (const [k, v] of Object.entries(fields)) fd.append(k, v);
    return { method: 'POST', body: fd, headers: {} };
  };

  const qs = (params?: Record<string, string | number | boolean | undefined>): string => {
    if (!params) return '';
    const sp = new URLSearchParams();
    for (const [k, v] of Object.entries(params)) {
      if (v !== undefined && v !== null && v !== '') sp.set(k, String(v));
    }
    const s = sp.toString();
    return s ? `?${s}` : '';
  };

  return {
    reconnectLive: () => {
      for (const reconnect of [...liveSockets]) reconnect();
    },
    auth: {
      firstRun: () => req('/auth/first-run'),
      login: (username, password) => req('/auth/login', json({ username, password })),
      me: () => req('/auth/me'),
      logout: () => req('/auth/logout', { method: 'POST' }),
    },
    sessions: {
      list: (params) => req(`/sessions${qs(params)}`),
      get: (id) => req(`/sessions/${id}`),
      create: (input) => req('/sessions', json(input)),
      createDraft: (input) => req('/sessions/draft', json(input)),
      start: (id) => req(`/sessions/${id}/start`, { method: 'POST' }),
      update: (id, input) => req(`/sessions/${id}`, { method: 'PATCH', body: JSON.stringify(input) }),
      remove: (id) => req(`/sessions/${id}`, { method: 'DELETE' }),
      setActiveRun: (id, runId) => req(`/sessions/${id}/active-run`, json({ runId })),
    },
    sessionServers: {
      list: (sessionId) => req(`/sessions/${sessionId}/servers`),
      attach: (sessionId, input) => req(`/sessions/${sessionId}/servers`, json(input)),
      detach: (sessionId, serverId, role) =>
        req(`/sessions/${sessionId}/servers/${serverId}${qs({ role })}`, { method: 'DELETE' }),
    },
    files: {
      list: (sessionId) => req(`/sessions/${sessionId}/files`),
      forFinding: (sessionId, findingId) => req(`/sessions/${sessionId}/findings/${findingId}/files`),
      upload: (sessionId, file, kind) => {
        const fd = new FormData();
        fd.append('file', file);
        if (kind) fd.append('kind', kind);
        return req(`/sessions/${sessionId}/files`, { method: 'POST', body: fd, headers: {} });
      },
      attach: async (sessionId, file, name, opts) => {
        const fd = new FormData();
        fd.append('file', file, name);
        if (opts?.voice) fd.append('voice', 'true');
        const res = await call(`/sessions/${encodeURIComponent(sessionId)}/attachments`, {
          method: 'POST',
          credentials: 'include',
          body: fd,
        });
        if (!res.ok) {
          let detail: string | undefined;
          try {
            const body = (await res.json()) as { detail?: unknown };
            detail = extractDetail(body);
          } catch {
            detail = undefined;
          }
          throw Object.assign(new Error(`${res.status} ${res.statusText} on attach`), { status: res.status, detail });
        }
        return res.json();
      },
      remove: (fileId) => req(`/files/${fileId}`, { method: 'DELETE' }),
      downloadUrl: (fileId) => `${baseUrl}/files/${encodeURIComponent(fileId)}`,
      viewUrl: (fileId) => `${baseUrl}/files/${encodeURIComponent(fileId)}/view`,
      thumbUrl: (fileId) => `${baseUrl}/files/${encodeURIComponent(fileId)}/thumb`,
    },
    intel: {
      get: (sessionId) => req(`/sessions/${sessionId}/intel`),
    },
    runs: {
      list: (sessionId, params) => req(`/sessions/${sessionId}/runs${qs(params)}`),
      recent: (limit) => req(`/runs/recent${qs({ limit })}`),
      get: (id) => req(`/runs/${id}`),
      create: (sessionId, input) => req(`/sessions/${sessionId}/runs`, json(input)),
      pause: (id) => req(`/runs/${id}/pause`, { method: 'POST' }),
      resume: (id) => req(`/runs/${id}/resume`, { method: 'POST' }),
      stop: (id) => req(`/runs/${id}/stop`, { method: 'POST' }),
      plan: (runId) => req(`/runs/${runId}/plan`),
      retryPlanning: (runId) => req(`/runs/${runId}/planning/retry`, { method: 'POST' }),
      decisions: (runId, params) => req(`/runs/${runId}/decisions${qs(params)}`),
      context: (runId) => req(`/runs/${runId}/context`),
      compactions: (runId) => req(`/runs/${runId}/compactions`),
      compact: (runId, focus) => req(`/runs/${runId}/compact`, json(focus ? { focus } : {})),
    },
    agents: {
      graph: (runId) => req(`/runs/${runId}/agents`),
      get: (id) => req(`/agents/${id}`),
      subscribe: (runId, cb, onLink) => subscribe('agents', runId, (m) => cb(m as never), onLink),
    },
    findings: {
      list: (sessionId, params) => req(`/sessions/${sessionId}/findings${qs(params)}`),
      get: (id) => req(`/findings/${id}`),
      create: (sessionId, input) => req(`/sessions/${sessionId}/findings`, json(input)),
      update: (id, input) => req(`/findings/${id}`, { method: 'PATCH', body: JSON.stringify(input) }),
      history: (id) => req(`/findings/${id}/history`),
      verify: (id) => req(`/findings/${id}/verify`, { method: 'POST' }),
      setStatus: (id, status) => req(`/findings/${id}/status`, json({ status })),
      merge: (primaryId, duplicateIds) => req(`/findings/${primaryId}/merge`, json({ duplicateIds })),
      retest: (sessionId, findingId) => req(`/sessions/${sessionId}/findings/${findingId}/retest`, { method: 'POST' }),
      retestAll: (sessionId) => req(`/sessions/${sessionId}/findings/retest-all`, { method: 'POST' }),
    },
    shells: {
      list: (sessionId, params) => req(`/sessions/${sessionId}/shells${qs(params)}`),
      open: (sessionId, input) => req(`/sessions/${sessionId}/shells`, json(input)),
      write: (id, data) => req(`/shells/${id}/write`, json({ data })),
      close: (id) => req(`/shells/${id}`, { method: 'DELETE' }),
    },
    listeners: {
      list: (sessionId, params) => req(`/sessions/${sessionId}/listeners${qs(params)}`),
    },
    proxy: {
      history: (sessionId, params) => req(`/sessions/${sessionId}/proxy${qs(params)}`),
      evidence: (sessionId, findingId) => req(`/sessions/${sessionId}/findings/${findingId}/evidence`),
      bindEvidence: (sessionId, findingId, entryIds) =>
        req(`/sessions/${sessionId}/findings/${findingId}/evidence/bind`, json({ entryIds })),
    },
    attackSurface: {
      hosts: (sessionId, params) => req(`/sessions/${sessionId}/hosts${qs(params)}`),
    },
    loot: {
      list: (sessionId, params) => req(`/sessions/${sessionId}/loot${qs(params)}`),
    },
    coverage: {
      stats: (sessionId) => req(`/sessions/${sessionId}/coverage`),
      hosts: (sessionId) => req(`/sessions/${sessionId}/coverage/hosts`),
    },
    reports: {
      list: (sessionId, params) => req(`/sessions/${sessionId}/reports${qs(params)}`),
      get: (id) => req(`/reports/${id}`),
      create: (sessionId, input) => req(`/sessions/${sessionId}/reports`, json(input)),
      remove: (id) => req(`/reports/${id}`, { method: 'DELETE' }),
    },
    settings: {
      get: () => req('/settings'),
      save: (next) => req('/settings', json(next)),
      providers: () => req('/providers'),
      providerKeys: () => req('/provider-keys'),
      setProviderKey: (input) => req('/provider-keys', json(input)),
      removeProviderKey: (providerId) =>
        req(`/provider-keys/${encodeURIComponent(providerId)}`, { method: 'DELETE' }),
      availableModels: () => req('/models/available'),
      modelCatalog: () => req('/models/catalog'),
      helpers: (main) => req(`/capabilities/helpers${qs(main)}`),
      embeddings: () => req('/capabilities/embeddings'),
      ngrokStatus: () => req('/integrations/ngrok'),
      setNgrokToken: (token) => req('/integrations/ngrok', json({ token })),
      clearNgrokToken: () => req('/integrations/ngrok', { method: 'DELETE' }),
      setupStatus: () => req('/setup-status'),
      dismissSetupAction: (action) => req('/setup-status/dismiss', json({ action })),
    },
    servers: {
      list: (params) => req(`/servers${qs(params)}`),
      get: (id) => req(`/servers/${id}`),
      create: (input) => req('/servers', json(input)),
      update: (id, input) => req(`/servers/${id}`, { method: 'PATCH', body: JSON.stringify(input) }),
      test: (id) => req(`/servers/${id}/test`, { method: 'POST' }),
      remove: (id) => req(`/servers/${id}`, { method: 'DELETE' }),
    },
    proxies: {
      list: (params) => req(`/proxies${qs(params)}`),
      get: (id) => req(`/proxies/${id}`),
      create: (input) => req('/proxies', json(input)),
      update: (id, input) => req(`/proxies/${id}`, { method: 'PATCH', body: JSON.stringify(input) }),
      test: (id) => req(`/proxies/${id}/test`, { method: 'POST' }),
      remove: (id) => req(`/proxies/${id}`, { method: 'DELETE' }),
    },
    vpn: {
      list: (params) => req(`/vpn-profiles${qs(params)}`),
      get: (id) => req(`/vpn-profiles/${id}`),
      create: (input) => req('/vpn-profiles', json(input)),
      update: (id, input) => req(`/vpn-profiles/${id}`, { method: 'PATCH', body: JSON.stringify(input) }),
      test: (id, serverId) => req(`/vpn-profiles/${id}/test`, json(serverId ? { serverId } : {})),
      remove: (id) => req(`/vpn-profiles/${id}`, { method: 'DELETE' }),
      reconnect: (sessionId) => req(`/sessions/${sessionId}/vpn/reconnect`, { method: 'POST' }),
      disconnect: (sessionId) => req(`/sessions/${sessionId}/vpn/disconnect`, { method: 'POST' }),
    },
    chat: {
      history: (runId, params) => req(`/runs/${runId}/chat${qs(params)}`),
      sessionHistory: (sessionId, params) => req(`/sessions/${sessionId}/chat${qs(params)}`),
      send: (runId, text, opts) => req(`/runs/${runId}/chat`, json({
        text,
        ...(opts?.attachments?.length ? { attachments: opts.attachments } : {}),
        ...(opts?.priority ? { priority: true } : {}),
        ...(opts?.playbooks?.length ? { playbooks: opts.playbooks } : {}),
      })),
      queue: (runId) => req(`/runs/${runId}/chat/queue`),
      unqueue: (runId, messageId) => req(`/runs/${runId}/chat/queue/${messageId}`, { method: 'DELETE' }),
      sendQueued: (runId, messageId) => req(`/runs/${runId}/chat/queue/${messageId}/send`, { method: 'POST' }),
      replyInProgress: (runId) => req(`/runs/${runId}/chat/reply`),
      stopReply: (runId, messageId) => req(`/runs/${runId}/chat/stop`, json(messageId ? { messageId } : {})),
      transcribe: (runId, fileId) => req(`/runs/${runId}/chat/transcribe`, json({ fileId })),
      speech: async (messageId) => {
        const res = await call(`/chat/${encodeURIComponent(messageId)}/speech`, {
          method: 'POST',
          credentials: 'include',
        });
        if (!res.ok) {
          let detail: string | undefined;
          try {
            const body = (await res.json()) as { detail?: unknown };
            detail = extractDetail(body);
          } catch {
            detail = undefined;
          }
          throw Object.assign(new Error(`${res.status} ${res.statusText} on speech`), { status: res.status, detail });
        }
        return res.blob();
      },
      subscribe: (runId, cb, onLink) => subscribe('chat', runId, (m) => cb(m as never), onLink),
    },
    events: {
      history: (runId, params) => req(`/runs/${runId}/events${qs(params)}`),
      sessionHistory: (sessionId, params) => req(`/sessions/${sessionId}/events${qs(params)}`),
      subscribe: (runId, cb, onLink) => subscribe('events', runId, (m) => cb(m as never), onLink),
    },
    shellIO: {
      subscribe: (shellId, cb, onLink) =>
        openSocket(
          `shell/${encodeURIComponent(shellId)}`,
          (frame, positioned) => {
            if (!positioned) {
              cb(frame);
              return;
            }
            const chunk = JSON.parse(frame) as { data: string; end: number | null; stream?: string | null };
            cb(chunk.data, chunk.end ?? undefined, chunk.stream ?? undefined);
          },
          onLink,
          true,
        ),
    },
    browser: {
      start: (sessionId) => req(`/sessions/${sessionId}/browser/start`, { method: 'POST' }),
      control: (sessionId, owner, options) =>
        req(`/sessions/${sessionId}/browser/control`, {
          ...json({ owner, ...options }),
          keepalive: true,
          signal: AbortSignal.timeout(10_000),
        }),
      subscribe: (sessionId, cb) => {
        let ws: WebSocket | null = null;
        let closed = false;
        let retry: ReturnType<typeof setTimeout> | undefined;
        let delay = 1000;
        const url = `${wsUrl}/browser/${encodeURIComponent(sessionId)}/control`;
        const open = () => {
          if (closed) return;
          const sock = new WebSocket(url);
          ws = sock;
          sock.onopen = () => {
            delay = 1000;
          };
          sock.onmessage = (ev) => {
            try {
              const msg = JSON.parse(ev.data as string) as { owner?: unknown; claim?: unknown; rev?: unknown };
              if (msg.owner === 'operator' || msg.owner === 'agent') {
                const claim = typeof msg.claim === 'string' ? msg.claim : msg.claim === null ? null : undefined;
                const rev = typeof msg.rev === 'number' && Number.isInteger(msg.rev) ? msg.rev : undefined;
                cb({
                  owner: msg.owner,
                  ...(claim === undefined ? {} : { claim }),
                  ...(rev === undefined ? {} : { rev }),
                });
              }
            } catch {
              return;
            }
          };
          sock.onclose = (ev) => {
            if (closed || ws !== sock) return;
            if (ev?.code === 4401 || ev?.code === 4404) return;
            retry = setTimeout(open, delay);
            delay = Math.min(delay * 2, 30_000);
          };
        };
        open();
        return () => {
          closed = true;
          clearTimeout(retry);
          ws?.close();
        };
      },
      vncUrl: (sessionId) => `${wsUrl}/browser/${encodeURIComponent(sessionId)}`,
    },
    device: {
      screenUrl: (sessionId) => `${wsUrl}/device/${encodeURIComponent(sessionId)}`,
    },
    system: {
      health: () => req('/health'),
      version: () => req('/system/version'),
      update: () => req('/system/update', { method: 'POST' }),
      capabilities: () => req('/system/capabilities'),
      releases: () => req('/system/releases'),
      checkReleases: () => req('/system/releases/check', { method: 'POST' }),
      updateChecks: () => req('/system/update/checks'),
      updateStatus: () => req('/system/update/status'),
      updateHistory: () => req('/system/update/history'),
      kali: () => req('/system/kali'),
      mobile: () => req('/system/mobile'),
    },
    notifications: {
      list: (params) => req(`/notifications${qs(params)}`),
      markRead: (id) => req(`/notifications/${id}/read`, { method: 'POST' }),
      markAllRead: () => req('/notifications/read-all', { method: 'POST' }),
      subscribe: (cb) =>
        openSocket('notifications', (frame) => {
          try {
            cb(JSON.parse(frame));
          } catch {
            /* ignore malformed frames */
          }
        }),
    },
    interceptions: {
      listRules: (sessionId) => req(`/sessions/${sessionId}/interception-rules`),
      createRule: (sessionId, input) => req(`/sessions/${sessionId}/interception-rules`, json(input)),
      deleteRule: (sessionId, ruleId) =>
        req(`/sessions/${sessionId}/interception-rules/${ruleId}`, { method: 'DELETE' }),
      listEvents: (sessionId, params) =>
        req(`/sessions/${sessionId}/interception-events${qs(params)}`),
      decideEvent: (sessionId, eventId, input) =>
        req(`/sessions/${sessionId}/interception-events/${eventId}/decide`, json(input)),
    },
    memory: {
      engagements: (params) => req(`/memory/engagements${qs(params)}`),
      engagementCount: (params) => req(`/memory/engagements/count${qs(params)}`),
      knowledge: (params) => req(`/memory/knowledge${qs(params)}`),
      knowledgeCount: (params) => req(`/memory/knowledge/count${qs(params)}`),
      knowledgeEntry: (id) => req(`/memory/knowledge/${encodeURIComponent(id)}`),
      createKnowledge: (input) => req('/memory/knowledge', json(input)),
      updateKnowledge: (id, input) => req(`/memory/knowledge/${id}`, { method: 'PUT', body: JSON.stringify(input) }),
      deleteKnowledge: (id) => req(`/memory/knowledge/${id}`, { method: 'DELETE' }),
      index: () => req('/memory/index'),
      search: (input) => req('/memory/search', json(input)),
    },
    skills: {
      list: () => req('/skills'),
      get: (name) => req(`/skills/${encodeURIComponent(name)}`),
      save: (name, body) =>
        req(`/skills/${encodeURIComponent(name)}`, { method: 'PUT', body: JSON.stringify({ body }) }),
      setEnabled: (name, enabled) =>
        req(`/skills/${encodeURIComponent(name)}`, { method: 'PATCH', body: JSON.stringify({ enabled }) }),
      remove: (name) => req(`/skills/${encodeURIComponent(name)}`, { method: 'DELETE' }),
    },
    plugins: {
      list: () => req('/plugins'),
      get: (id) => req(`/plugins/${encodeURIComponent(id)}`),
      preview: (input) => req('/plugins/preview', pluginForm(input)),
      install: (input, commit, skills) =>
        req('/plugins/install', pluginForm(input, { commit, skills: JSON.stringify(skills) })),
      setEnabled: (id, enabled) =>
        req(`/plugins/${encodeURIComponent(id)}`, { method: 'PATCH', body: JSON.stringify({ enabled }) }),
      update: (id, input) => req(`/plugins/${encodeURIComponent(id)}/update`, json(input)),
      remove: (id) => req(`/plugins/${encodeURIComponent(id)}`, { method: 'DELETE' }),
    },
  };
}
