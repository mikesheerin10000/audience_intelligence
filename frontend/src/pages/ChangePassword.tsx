import { FormEvent, useState } from "react";

type ChangePasswordProps = {
  busy: boolean;
  error: string | null;
  forced: boolean;
  onSubmit: (currentPassword: string, newPassword: string) => Promise<void>;
};

export default function ChangePassword({
  busy,
  error,
  forced,
  onSubmit,
}: ChangePasswordProps) {
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    await onSubmit(currentPassword, newPassword);
  };

  return (
    <section className="auth-page">
      <div className="card auth-card">
        <p className="eyebrow">Account security</p>
        <h1>Change your password</h1>
        <p className="muted">
          {forced
            ? "Your temporary password must be replaced before you can use the app."
            : "Choose a new password for your account."}
        </p>
        {error ? (
          <div className="callout error">
            <strong>Password update failed.</strong>
            <span>{error}</span>
          </div>
        ) : null}
        <form className="form-grid" onSubmit={handleSubmit}>
          <label>
            Current password
            <input
              autoComplete="current-password"
              disabled={busy}
              onChange={(event) => setCurrentPassword(event.target.value)}
              type="password"
              value={currentPassword}
            />
          </label>
          <label>
            New password
            <input
              autoComplete="new-password"
              disabled={busy}
              onChange={(event) => setNewPassword(event.target.value)}
              type="password"
              value={newPassword}
            />
          </label>
          <button className="button" disabled={busy} type="submit">
            {busy ? "Saving..." : "Update password"}
          </button>
        </form>
      </div>
    </section>
  );
}
