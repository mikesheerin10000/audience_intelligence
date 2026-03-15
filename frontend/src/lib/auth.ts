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
