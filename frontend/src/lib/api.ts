const viteEnv = (import.meta as any).env ?? {};
const API_BASE =
  viteEnv.VITE_API_ORIGIN ?? (viteEnv.DEV ? "http://127.0.0.1:8000" : "");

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

export async function getJson<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(withBase(path), {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
  });

  if (!resp.ok) {
    const text = await resp.text();
    throw new ApiError(resp.status, text || `Request failed (${resp.status})`);
  }

  return resp.json() as Promise<T>;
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
    throw new ApiError(resp.status, text || `Request failed (${resp.status})`);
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
    throw new ApiError(resp.status, text || `Request failed (${resp.status})`);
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
    throw new ApiError(resp.status, text || `Request failed (${resp.status})`);
  }

  return resp.json() as Promise<T>;
}
