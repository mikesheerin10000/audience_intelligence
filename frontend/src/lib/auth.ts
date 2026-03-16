import { ApiError, getJson, postJson } from "./api";

export type AuthUser = {
  id: number;
  username: string;
  is_admin: boolean;
  is_active: boolean;
  must_change_password: boolean;
};

function userFromResponse(body: { user: AuthUser }) {
  return body.user;
}

function usersFromResponse(body: { items: AuthUser[] }) {
  return body.items;
}

export async function getCurrentUser(): Promise<AuthUser | null> {
  try {
    return userFromResponse(await getJson<{ user: AuthUser }>("/api/auth/me"));
  } catch (err) {
    if (err instanceof ApiError && err.status === 401) {
      return null;
    }
    throw err;
  }
}

export async function login(username: string, password: string): Promise<AuthUser> {
  return userFromResponse(
    await postJson<{ user: AuthUser }>("/api/auth/login", { username, password }),
  );
}

export async function logout(): Promise<void> {
  await postJson<{ ok: boolean }>("/api/auth/logout");
}

export async function changePassword(
  currentPassword: string,
  newPassword: string,
): Promise<AuthUser> {
  return userFromResponse(
    await postJson<{ user: AuthUser }>("/api/auth/change-password", {
      current_password: currentPassword,
      new_password: newPassword,
    }),
  );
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
