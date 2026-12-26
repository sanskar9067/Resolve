"use client";

import { useState } from "react";
import { Icon } from "./ui-icons";

export function Wordmark() {
  return <span className="wordmark">
    <svg width="40" height="36" viewBox="0 0 40 36" fill="currentColor" aria-hidden="true">
      <path d="M0 31 15.5 4H23L7.5 31zm12 0L25.3 8 39 31h-8.6l-5-9-5 9z" />
    </svg>
    Resolve
  </span>;
}

const symbols = {
  password: "M5 10h14v11H5z M8 10V7a4 4 0 0 1 8 0v3 M12 14v3",
  eye: "M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z M15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0",
  hidden: "M3 3l18 18 M9 5.5A10 10 0 0 1 12 5c6 0 10 7 10 7s-.75 1.5-2.5 3.4 M6 7c-2.5 2-4 5-4 5s4 7 10 7a9 9 0 0 0 5-1.5 M10 10a3 3 0 0 0 4 4",
  company_name: "M3 21h18 M5 21V3h11v18 M16 9h4v12 M9 7h3 M9 11h3 M9 15h3",
  name: "M16 8a4 4 0 1 1-8 0 4 4 0 0 1 8 0 M4 21v-2a5 5 0 0 1 5-5h6a5 5 0 0 1 5 5v2",
  email: "M5 5h14a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2 M4 7l8 6 8-6",
  help: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0 M9 9a3 3 0 1 1 4 2.8q-1 .5-1 2 M12 17h.01",
  compass: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0 M16 8l-2 6-6 2 2-6z",
};

export function SymbolIcon({ name }: { name: keyof typeof symbols }) {
  return <svg aria-hidden="true" width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round"><path d={symbols[name]} /></svg>;
}

type FieldName = "email" | "name" | "company_name" | "password";
const fields = {
  email: ["Work email", "you@company.com", "email"],
  name: ["Full name", "Alex Morgan", "name"],
  company_name: ["Company name", "Company or organization", "organization"],
  password: ["Password", "At least 8 characters", "new-password"],
};

export function Field({ name, login, initial }: {
  name: FieldName; login?: boolean; initial?: string;
}) {
  const [visible, setVisible] = useState(false);
  const [label, placeholder, complete] = fields[name];
  const password = name === "password";
  return <div className="entry">
    <label htmlFor={name}>{label}</label>
    <div className="input-shell">
      <SymbolIcon name={name} />
      <input required id={name} name={name} defaultValue={initial}
        type={password && !visible ? "password" : name === "email" ? "email" : "text"}
        autoComplete={password && login ? "current-password" : complete}
        minLength={password && !login ? 8 : undefined}
        pattern={password ? undefined : ".*\\S.*"}
        placeholder={password && login ? "Enter your password" : placeholder} />
      {password && <button type="button" className="eye" aria-label={visible ? "Hide password" : "Show password"} onClick={() => setVisible(!visible)}>
        <SymbolIcon name={visible ? "hidden" : "eye"} />
      </button>}
    </div>
  </div>;
}

export function Submit({ busy, children }: { busy: boolean; children: React.ReactNode }) {
  return <button className="primary" type="submit" disabled={busy}>
    {busy ? "Please wait…" : <>{children}<Icon name="arrow" size={19} /></>}
  </button>;
}

export function values(form: HTMLFormElement) {
  const data = new FormData(form);
  return {
    name: String(data.get("name") || "").trim(),
    email: String(data.get("email") || "").trim(),
    password: String(data.get("password") || ""),
    company_name: String(data.get("company_name") || "").trim(),
  };
}

export async function post(action: string, body: object) {
  const response = await fetch("/api/auth/" + action, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  }).catch(() => null);
  if (!response) throw new Error("Check your connection and try again.");
  const data = await response.json().catch(() => null);
  if (!response.ok || !data) throw new Error(data?.detail || "Please try again later.");
  return data;
}
