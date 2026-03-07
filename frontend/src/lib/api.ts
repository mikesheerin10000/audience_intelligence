const viteEnv = (import.meta as any).env ?? {};
const API_BASE =
  viteEnv.VITE_API_ORIGIN ?? (viteEnv.DEV ? "http://127.0.0.1:8000" : "");

function withBase(path: string) {
  if (!path.startsWith("/")) return path;
  if (!API_BASE) return path;
  return `${API_BASE}${path}`;
}

const _cache = new Map<string, { data: unknown; ts: number }>();
const CACHE_TTL = 30_000;

function getCached<T>(key: string): T | undefined {
  const entry = _cache.get(key);
  if (!entry) return undefined;
  if (Date.now() - entry.ts > CACHE_TTL) {
    _cache.delete(key);
    return undefined;
  }
  return entry.data as T;
}

function setCache(key: string, data: unknown) {
  _cache.set(key, { data, ts: Date.now() });
}

export async function getJson<T>(path: string, init?: RequestInit): Promise<T> {
  const cacheKey = withBase(path);
  const cached = getCached<T>(cacheKey);
  if (cached !== undefined && !init) return cached;
  const resp = await fetch(withBase(path), {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
  });

  if (!resp.ok) {
    const text = await resp.text();
    throw new Error(text || `Request failed (${resp.status})`);
  }

  const data = await resp.json() as T;
  if (!init) setCache(cacheKey, data);
  return data;
}

export async function postJson<T>(path: string, body?: unknown): Promise<T> {
  const resp = await fetch(withBase(path), {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: body ? JSON.stringify(body) : undefined,
  });

  if (!resp.ok) {
    const text = await resp.text();
    throw new Error(text || `Request failed (${resp.status})`);
  }

  return resp.json() as Promise<T>;
}

export async function putJson<T>(path: string, body?: unknown): Promise<T> {
  const resp = await fetch(withBase(path), {
    method: "PUT",
    headers: {
      "Content-Type": "application/json",
    },
    body: body ? JSON.stringify(body) : undefined,
  });

  if (!resp.ok) {
    const text = await resp.text();
    throw new Error(text || `Request failed (${resp.status})`);
  }

  return resp.json() as Promise<T>;
}

export async function deleteJson<T>(path: string): Promise<T> {
  const resp = await fetch(withBase(path), {
    method: "DELETE",
    headers: {
      "Content-Type": "application/json",
    },
  });

  if (!resp.ok) {
    const text = await resp.text();
    throw new Error(text || `Request failed (${resp.status})`);
  }

  return resp.json() as Promise<T>;
}
