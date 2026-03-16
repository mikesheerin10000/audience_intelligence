import { FormEvent, useState } from "react";

import PasswordInput from "../components/PasswordInput";

type LoginProps = {
  error: string | null;
  busy: boolean;
  onSubmit: (username: string, password: string) => Promise<void>;
};

export default function Login({ error, busy, onSubmit }: LoginProps) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    await onSubmit(username, password);
  };

  return (
    <section className="auth-page">
      <div className="card auth-card">
        <p className="eyebrow">Private access</p>
        <h1>Sign in</h1>
        <p className="muted">
          Use the credentials an admin created for you.
        </p>
        {error ? (
          <div className="callout error">
            <strong>Sign-in failed.</strong>
            <span>{error}</span>
          </div>
        ) : null}
        <form className="form-grid" onSubmit={handleSubmit}>
          <label>
            Username
            <input
              autoComplete="username"
              disabled={busy}
              onChange={(event) => setUsername(event.target.value)}
              value={username}
            />
          </label>
          <label>
            Password
            <PasswordInput
              autoComplete="current-password"
              disabled={busy}
              onChange={setPassword}
              value={password}
            />
          </label>
          <button className="button" disabled={busy} type="submit">
            {busy ? "Signing in..." : "Sign in"}
          </button>
        </form>
      </div>
    </section>
  );
}
