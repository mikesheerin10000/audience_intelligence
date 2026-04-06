import { ApiError, getJson, postJson } from "./api";

export type AuthUser = {
  id: number;
  username: string;
  is_admin: boolean;
  is_active: boolean;
  must_change_password: boolean;
};

const AUTH_CACHE_KEY = "audience-intelligence.auth-cache";
const AUTH_CACHE_TTL_MS = 15 * 60 * 1000;

type CachedAuthUser = {
  user: AuthUser;
  cachedAt: number;
};

function userFromResponse(body: { user: AuthUser }) {
  return body.user;
}

function usersFromResponse(body: { items: AuthUser[] }) {
  return body.items;
}

function storageAvailable(): boolean {
  return typeof window !== "undefined" && typeof window.sessionStorage !== "undefined";
}

function writeCachedCurrentUser(user: AuthUser): void {
  if (!storageAvailable()) return;
  try {
    const payload: CachedAuthUser = { user, cachedAt: Date.now() };
    window.sessionStorage.setItem(AUTH_CACHE_KEY, JSON.stringify(payload));
  } catch {
    // Ignore storage failures; auth correctness is still enforced by the server.
  }
}

export function clearCachedCurrentUser(): void {
  if (!storageAvailable()) return;
  try {
    window.sessionStorage.removeItem(AUTH_CACHE_KEY);
  } catch {
    // Ignore storage failures.
  }
}

export function getCachedCurrentUser(): AuthUser | null {
  if (!storageAvailable()) return null;
  try {
    const raw = window.sessionStorage.getItem(AUTH_CACHE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<CachedAuthUser>;
    if (!parsed || typeof parsed.cachedAt !== "number" || typeof parsed.user !== "object" || parsed.user == null) {
      clearCachedCurrentUser();
      return null;
    }
    if (Date.now() - parsed.cachedAt > AUTH_CACHE_TTL_MS) {
      clearCachedCurrentUser();
      return null;
    }
    return parsed.user as AuthUser;
  } catch {
    clearCachedCurrentUser();
    return null;
  }
}

export async function getCurrentUser(): Promise<AuthUser | null> {
  try {
    const user = userFromResponse(await getJson<{ user: AuthUser }>("/api/auth/me"));
    writeCachedCurrentUser(user);
    return user;
  } catch (err) {
    if (err instanceof ApiError && err.status === 401) {
      clearCachedCurrentUser();
      return null;
    }
    throw err;
  }
}

export async function login(username: string, password: string): Promise<AuthUser> {
  const user = userFromResponse(
    await postJson<{ user: AuthUser }>("/api/auth/login", { username, password }),
  );
  writeCachedCurrentUser(user);
  return user;
}

export async function logout(): Promise<void> {
  await postJson<{ ok: boolean }>("/api/auth/logout");
  clearCachedCurrentUser();
}

export async function changePassword(
  currentPassword: string,
  newPassword: string,
): Promise<AuthUser> {
  const user = userFromResponse(
    await postJson<{ user: AuthUser }>("/api/auth/change-password", {
      current_password: currentPassword,
      new_password: newPassword,
    }),
  );
  writeCachedCurrentUser(user);
  return user;
}

export async function listManagedUsers(): Promise<AuthUser[]> {
  return usersFromResponse(await getJson<{ items: AuthUser[] }>("/api/auth/users"));
}

export async function createManagedUser(
  username: string,
  temporaryPassword: string,
): Promise<AuthUser> {
  return userFromResponse(
    await postJson<{ user: AuthUser }>("/api/auth/users", {
      username,
      temporary_password: temporaryPassword,
      is_admin: false,
    }),
  );
}

export async function resetManagedUserPassword(
  userId: number,
  temporaryPassword: string,
): Promise<AuthUser> {
  return userFromResponse(
    await postJson<{ user: AuthUser }>(`/api/auth/users/${userId}/reset-password`, {
      temporary_password: temporaryPassword,
    }),
  );
}

export async function deactivateManagedUser(userId: number): Promise<AuthUser> {
  return userFromResponse(
    await postJson<{ user: AuthUser }>(`/api/auth/users/${userId}/deactivate`),
  );
}
