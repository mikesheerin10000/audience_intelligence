import { useState } from "react";

type PasswordInputProps = {
  autoComplete?: string;
  disabled?: boolean;
  onChange: (value: string) => void;
  value: string;
};

export default function PasswordInput({
  autoComplete,
  disabled,
  onChange,
  value,
}: PasswordInputProps) {
  const [visible, setVisible] = useState(false);

  return (
    <div className="password-input-wrapper">
      <input
        autoCapitalize="none"
        autoComplete={autoComplete}
        autoCorrect="off"
        disabled={disabled}
        onChange={(e) => onChange(e.target.value)}
        spellCheck={false}
        type={visible ? "text" : "password"}
        value={value}
      />
      <button
        aria-label={visible ? "Hide password" : "Show password"}
        className="password-toggle"
        disabled={disabled}
        onClick={() => setVisible((v) => !v)}
        type="button"
      >
        {visible ? "Hide" : "Show"}
      </button>
    </div>
  );
}
