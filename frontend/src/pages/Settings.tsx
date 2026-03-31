import { useCallback, useEffect, useState } from "react";

import { getJson, postJson } from "../lib/api";
import PageHeader from "../components/PageHeader";
import {
  AuthUser,
  createManagedUser,
  deactivateManagedUser,
  listManagedUsers,
  resetManagedUserPassword,
} from "../lib/auth";

const STATUS_OPTIONS = ["active", "watching", "paused", "archived", "draft"] as const;

type SettingsProps = {
  authUser?: AuthUser | null;
};

export default function Settings({ authUser = null }: SettingsProps) {
  const isAdmin = authUser?.is_admin ?? false;
  const [tab, setTab] = useState<"weights" | "topics" | "categories" | "admin-users">("weights");
  const [weights, setWeights] = useState<Record<string, number>>({});
  const [multipliers, setMultipliers] = useState<Record<string, number>>({});
  const [topics, setTopics] = useState<any[]>([]);
  const [categories, setCategories] = useState<any>(null);
  const [queries, setQueries] = useState<string[]>([]);
  const [managedUsers, setManagedUsers] = useState<AuthUser[]>([]);
  const [managedUsersLoaded, setManagedUsersLoaded] = useState(false);
  const [managedUsersLoading, setManagedUsersLoading] = useState(false);
  const [createUsername, setCreateUsername] = useState("");
  const [createPassword, setCreatePassword] = useState("");
  const [createError, setCreateError] = useState<string | null>(null);
  const [resetPasswords, setResetPasswords] = useState<Record<number, string>>({});
  const [refreshKey, setRefreshKey] = useState(0);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getJson<{ source_weights: Record<string, number>; breadth_multipliers: Record<string, number> }>(
      "/api/config/scoring"
    ).then((resp) => {
      setWeights(resp.source_weights);
      setMultipliers(resp.breadth_multipliers);
    }).catch((err) => setError(err instanceof Error ? err.message : "Failed to load scoring config"));
    getJson<{ items: any[] }>("/api/topics/manage")
      .then((resp) => setTopics(resp.items))
      .catch((err) => setError(err instanceof Error ? err.message : "Failed to load topics"));
    getJson<{ trend_categories: Record<string, number>; genre_search_queries: string[] }>(
      "/api/config/search-queries"
    ).then((resp) => {
      setCategories(resp.trend_categories);
      setQueries(resp.genre_search_queries);
    }).catch((err) => setError(err instanceof Error ? err.message : "Failed to load search queries"));
  }, [refreshKey]);

  const loadManagedUsers = useCallback(async () => {
    try {
      setManagedUsersLoading(true);
      setError(null);
      const users = await listManagedUsers();
      setManagedUsers(
        authUser ? users.filter((user) => user.id !== authUser.id) : users,
      );
      setManagedUsersLoaded(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load users");
    } finally {
      setManagedUsersLoading(false);
    }
  }, [authUser]);

  useEffect(() => {
    if (!isAdmin || tab !== "admin-users" || managedUsersLoaded || managedUsersLoading) {
      return;
    }
    void loadManagedUsers();
  }, [isAdmin, loadManagedUsers, managedUsersLoaded, managedUsersLoading, tab]);

  const updateStatus = async (topicId: number, status: string) => {
    try {
      setError(null);
      await postJson(`/api/topics/${topicId}/status`, { status });
      setRefreshKey((k) => k + 1);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update status");
    }
  };

  const addAlias = async (topicId: number, alias: string) => {
    if (!alias.trim()) return;
    try {
      setError(null);
      await postJson(`/api/topics/${topicId}/aliases`, { alias });
      setRefreshKey((k) => k + 1);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to add alias");
    }
  };

  const createUser = async () => {
    if (!createUsername.trim() || !createPassword) return;
    try {
      setError(null);
      setCreateError(null);
      await createManagedUser(createUsername.trim(), createPassword);
      setCreateUsername("");
      setCreatePassword("");
      await loadManagedUsers();
    } catch (err) {
      setCreateError(err instanceof Error ? err.message : "Failed to create user");
    }
  };

  const resetUserPassword = async (userId: number) => {
    const password = resetPasswords[userId] ?? "";
    if (!password) return;
    try {
      setError(null);
      await resetManagedUserPassword(userId, password);
      setResetPasswords((current) => ({ ...current, [userId]: "" }));
      await loadManagedUsers();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to reset password");
    }
  };

  const deactivateUser = async (userId: number, username: string) => {
    if (!window.confirm(`Deactivate ${username}?`)) return;
    try {
      setError(null);
      await deactivateManagedUser(userId);
      await loadManagedUsers();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to deactivate user");
    }
  };

  return (
    <section className="page">
      <PageHeader
        eyebrow="Settings"
        title="Scoring weights, topics, and categories"
        subtitle="Adjust scoring weights, manage topics, and review configured categories."
      />

      {error && (
        <div className="callout error">
          <strong>Update failed.</strong>
          <span>{error}</span>
        </div>
      )}

      <div className="tabs">
        <button className={`tab${tab === "weights" ? " is-active" : ""}`} onClick={() => setTab("weights")}>
          Scoring Weights
        </button>
        <button className={`tab${tab === "topics" ? " is-active" : ""}`} onClick={() => setTab("topics")}>
          Topic Management
        </button>
        <button className={`tab${tab === "categories" ? " is-active" : ""}`} onClick={() => setTab("categories")}>
          Categories
        </button>
        {isAdmin && (
          <button
            className={`tab${tab === "admin-users" ? " is-active" : ""}`}
            onClick={() => setTab("admin-users")}
          >
            Admin Users
          </button>
        )}
      </div>

      {tab === "weights" && (
        <div className="card">
          <h3>Source Weights (read-only)</h3>
          <div className="grid grid-3">
            {Object.entries(weights).map(([source, weight]) => (
              <div key={source} className="metric-card">
                <span>{source.replace("_", " ")}</span>
                <strong>{weight}</strong>
              </div>
            ))}
          </div>

          <div className="divider" />
          <h3>Breadth Multipliers</h3>
          <div className="grid grid-3">
            {Object.entries(multipliers).map(([count, mult]) => (
              <div key={count} className="metric-card">
                <span>{count} platform(s)</span>
                <strong>{mult}x</strong>
              </div>
            ))}
          </div>
        </div>
      )}

      {tab === "topics" && (
        <div className="card">
          <h3>Topic Management</h3>
          {topics.map((topic) => (
            <details key={topic.id} className="card inner">
              <summary>
                {topic.display_name} ({topic.status})
              </summary>
              <div className="grid grid-2">
                <div>
                  <p className="muted">Slug: {topic.slug}</p>
                  <p className="muted">Category: {topic.category ?? "N/A"}</p>
                  <p className="muted">First detected: {topic.first_detected ?? "N/A"}</p>
                  {topic.aliases?.length ? <p className="muted">Aliases: {topic.aliases.join(", ")}</p> : null}
                </div>
                <div className="form-grid">
                  <label>
                    Status
                    <select
                      defaultValue={topic.status}
                      onChange={(e) => updateStatus(topic.id, e.target.value)}
                    >
                      {STATUS_OPTIONS.map((opt) => (
                        <option key={opt} value={opt}>
                          {opt}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Add alias
                    <AliasInput onAdd={(alias) => addAlias(topic.id, alias)} />
                  </label>
                </div>
              </div>
            </details>
          ))}
        </div>
      )}

      {tab === "categories" && (
        <div className="card">
          <h3>Google Trends Categories</h3>
          {categories && (
            <ul>
              {Object.entries(categories).map(([name, catId]) => (
                <li key={name}>
                  {name}: {String(catId)}
                </li>
              ))}
            </ul>
          )}

          <div className="divider" />
          <h3>Discovery Search Queries</h3>
          <p className="muted">{queries.length} queries configured</p>
          <details>
            <summary>View all queries</summary>
            <ul>
              {queries.map((q) => (
                <li key={q}>{q}</li>
              ))}
            </ul>
          </details>
        </div>
      )}

      {tab === "admin-users" && isAdmin && (
        <div className="card">
          <h3>Admin Users</h3>

          <div className="card inner">
            <h4>Create user</h4>
            <div className="form-grid">
              <label>
                Username
                <input
                  value={createUsername}
                  onChange={(e) => {
                    setCreateUsername(e.target.value);
                    if (createError) setCreateError(null);
                  }}
                  placeholder="new-user"
                />
              </label>
              <label>
                Temporary password
                <input
                  type="password"
                  value={createPassword}
                  onChange={(e) => {
                    setCreatePassword(e.target.value);
                    if (createError) setCreateError(null);
                  }}
                  placeholder="temp-pass-123"
                />
              </label>
            </div>
            {createError && (
              <div className="callout error">
                <strong>Create user failed.</strong>
                <span>{createError}</span>
              </div>
            )}
            <div className="button-row">
              <button className="button" onClick={() => void createUser()}>
                Create user
              </button>
            </div>
          </div>

          <div className="divider" />
          <h4>Existing users</h4>
          {managedUsersLoading ? (
            <p className="muted">Loading users...</p>
          ) : (
            <div className="grid">
              {managedUsers.map((user) => (
                <div key={user.id} className="card inner" data-testid={`user-row-${user.id}`}>
                  <div className="grid grid-2">
                    <div>
                      <strong>{user.username}</strong>
                      <p className="muted">{user.is_admin ? "Admin" : "Member"}</p>
                      <p className="muted">{user.is_active ? "Active" : "Inactive"}</p>
                      <p className="muted">
                        {user.must_change_password ? "Must change password" : "Password set"}
                      </p>
                    </div>
                    <div className="form-grid">
                      <label>
                        New temporary password
                        <input
                          type="password"
                          value={resetPasswords[user.id] ?? ""}
                          onChange={(e) =>
                            setResetPasswords((current) => ({
                              ...current,
                              [user.id]: e.target.value,
                            }))
                          }
                          placeholder="replacement-pass-123"
                        />
                      </label>
                      <div className="button-row">
                        <button className="button ghost" onClick={() => void resetUserPassword(user.id)}>
                          Reset password
                        </button>
                        <button
                          className="button ghost"
                          disabled={!user.is_active}
                          onClick={() => void deactivateUser(user.id, user.username)}
                        >
                          Deactivate user
                        </button>
                      </div>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </section>
  );
}

function AliasInput({ onAdd }: { onAdd: (alias: string) => void }) {
  const [value, setValue] = useState("");
  return (
    <div className="button-row">
      <input value={value} onChange={(e) => setValue(e.target.value)} placeholder="New alias" />
      <button
        className="button ghost"
        onClick={() => {
          onAdd(value);
          setValue("");
        }}
      >
        Add
      </button>
    </div>
  );
}
