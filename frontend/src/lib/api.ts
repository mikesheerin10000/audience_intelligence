const API_BASE =
  import.meta.env.VITE_API_ORIGIN ?? (import.meta.env.DEV ? "http://127.0.0.1:8000" : "");

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

function withBase(path: string) {
  if (!path.startsWith("/")) return path;
  if (!API_BASE) return path;
  return `${API_BASE}${path}`;
}

const _cache = new Map<string, { data: unknown; ts: number }>();
const _inflight = new Map<string, Promise<unknown>>();
const STALE_MS = 30_000;

function hasCacheAffectingInit(init?: RequestInit): boolean {
  if (!init) return false;
  const { signal: _signal, ...rest } = init;
  return Object.keys(rest).length > 0;
}

export function invalidateCache(pathPrefix?: string) {
  if (!pathPrefix) {
    _cache.clear();
    return;
  }
  for (const key of _cache.keys()) {
    if (key.startsWith(pathPrefix)) _cache.delete(key);
  }
}

export async function getJson<T>(path: string, init?: RequestInit): Promise<T> {
  // Cache keys are path-based. Calls with custom init opts out to avoid mixing
  // requests that may have different headers/credentials/cache directives.
  const usePathCacheKey = !hasCacheAffectingInit(init);
  const canShareInflight = usePathCacheKey && init?.signal == null;

  if (usePathCacheKey) {
    const cached = _cache.get(path);
    if (cached && Date.now() - cached.ts < STALE_MS) {
      return cached.data as T;
    }
  }

  if (canShareInflight) {
    const inflight = _inflight.get(path);
    if (inflight) {
      return inflight as Promise<T>;
    }
  }

  const request = fetch(withBase(path), {
    ...init,
    headers: {
      Accept: "application/json",
      ...(init?.headers ?? {}),
    },
  })
    .then(async (resp) => {
      if (!resp.ok) {
        const text = await resp.text();
        throw new ApiError(resp.status, text || `Request failed (${resp.status})`);
      }
      return resp.json() as Promise<T>;
    })
    .then((data) => {
      if (usePathCacheKey) {
        _cache.set(path, { data, ts: Date.now() });
      }
      return data;
    })
    .finally(() => {
      if (canShareInflight) {
        _inflight.delete(path);
      }
    });

  if (canShareInflight) {
    _inflight.set(path, request);
  }
  return request as Promise<T>;
}

export async function postJson<T>(
  path: string,
  body?: unknown,
  init?: RequestInit,
): Promise<T> {
  const resp = await fetch(withBase(path), {
    ...init,
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
    body: body ? JSON.stringify(body) : undefined,
  });

  if (!resp.ok) {
    const text = await resp.text();
    throw new ApiError(resp.status, text || `Request failed (${resp.status})`);
  }

  invalidateCache();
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
    throw new ApiError(resp.status, text || `Request failed (${resp.status})`);
  }

  invalidateCache();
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
    throw new ApiError(resp.status, text || `Request failed (${resp.status})`);
  }

  invalidateCache();
  return resp.json() as Promise<T>;
}
