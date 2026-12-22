"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { createContext, type ReactNode, use, useCallback, useEffect, useState } from "react";

import { api, ApiError, message, ROLES, type User } from "@/lib/api";

const UserContext = createContext<User | null>(null);

export function useUser() {
  const user = use(UserContext)!;
  return { user, canEdit: user.role === "admin" || user.role === "engineer" };
}

export function Shell({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [error, setError] = useState("");
  const router = useRouter();
  const isLogin = usePathname() === "/login";

  useEffect(() => {
    if (isLogin) return setUser(null);
    api<User>("auth/me")
      .then(setUser)
      .catch((e) => {
        if (!(e instanceof ApiError && e.status === 401)) setError(message(e));
      });
  }, [isLogin]);

  if (isLogin) return children;
  if (!user) return <main>{error ? <p className="notice error">{error}</p> : <p className="muted">Đang tải…</p>}</main>;

  return (
    <UserContext value={user}>
      <header className="top">
        <Link href="/" className="brand">
          Presales Sizing
        </Link>
        <nav>
          <Link href="/">Dự án</Link>
          {user.role === "admin" && <Link href="/users">Tài khoản</Link>}
        </nav>
        <span className="who">
          {user.name} <small>{ROLES[user.role]}</small>
        </span>
        <button
          className="plain"
          onClick={async () => {
            await api("auth/logout", "POST").catch(() => {});
            router.push("/login");
          }}
        >
          Đăng xuất
        </button>
      </header>
      <main>{children}</main>
    </UserContext>
  );
}

/** Load data for a page and reload it after a change. */
export function useLoad<T>(path: string) {
  const [data, setData] = useState<T>();
  const [error, setError] = useState("");
  const reload = useCallback(
    () =>
      api<T>(path)
        .then((value) => {
          setData(value);
          setError("");
        })
        .catch((e) => setError(message(e))),
    [path],
  );
  useEffect(() => {
    void reload();
  }, [reload]);
  return { data, error, reload };
}

export type FormField = {
  name: string;
  label: string;
  type?: "text" | "email" | "password" | "textarea";
  options?: Record<string, string>;
  required?: boolean;
  hint?: string;
};

/** A plain form: shows server messages next to the field they belong to. */
export function QuickForm({
  fields,
  initial = {},
  submit,
  action,
  onCancel,
}: {
  fields: FormField[];
  initial?: Record<string, string>;
  submit: string;
  action: (values: Record<string, string>) => Promise<unknown>;
  onCancel?: () => void;
}) {
  const [error, setError] = useState<ApiError | Error>();
  const [busy, setBusy] = useState(false);
  const problems = error instanceof ApiError ? error.fields : {};
  return (
    <form
      className="quick"
      onSubmit={async (event) => {
        event.preventDefault();
        const form = event.currentTarget;
        setBusy(true);
        setError(undefined);
        try {
          await action(Object.fromEntries(new FormData(form)) as Record<string, string>);
          form.reset();
        } catch (e) {
          setError(e as Error);
        } finally {
          setBusy(false);
        }
      }}
    >
      {fields.map(({ name, label, type = "text", options, required, hint }) => (
        <label key={name} className={type === "textarea" ? "wide" : undefined}>
          <span>{label}</span>
          {options ? (
            <select name={name} defaultValue={initial[name]}>
              {Object.entries(options).map(([value, text]) => (
                <option key={value} value={value}>
                  {text}
                </option>
              ))}
            </select>
          ) : type === "textarea" ? (
            <textarea name={name} defaultValue={initial[name]} rows={2} />
          ) : (
            <input name={name} type={type} defaultValue={initial[name]} required={required} aria-invalid={name in problems || undefined} />
          )}
          {(problems[name] || hint) && <small className={problems[name] ? "bad" : "muted"}>{problems[name] ?? hint}</small>}
        </label>
      ))}
      <div className="actions">
        <button disabled={busy}>{submit}</button>
        {onCancel && (
          <button type="button" className="plain" onClick={onCancel}>
            Huỷ
          </button>
        )}
      </div>
      {error && (
        <p className="notice error" role="alert">
          {error.message}
        </p>
      )}
    </form>
  );
}
