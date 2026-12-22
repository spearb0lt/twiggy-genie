import { useState, type FormEvent } from "react";
import { post, type Profile } from "./api";
import { EMPTY, ProfileForm, type Draft } from "./ProfileForm";
import { Logo } from "./ui";

type Mode = "guest" | "signup" | "login";

export function Welcome({ onUser, reason }: { onUser: (u: Profile) => void; reason?: string }) {
  const [mode, setMode] = useState<Mode>(reason ? "login" : "guest");
  const [draft, setDraft] = useState<Draft>(EMPTY);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>;
    setBusy(true); setError("");
    try {
      const path = { guest: "/auth/guest", signup: "/auth/signup", login: "/auth/login" }[mode];
      const body = mode === "guest" ? draft
        : mode === "login" ? { email: form.email, password: form.password }
        : { name: form.name, email: form.email, password: form.password, profile: draft };
      onUser((await post<{ user: Profile }>(path, body)).user);
    } catch (err) { setError((err as Error).message); setBusy(false); }
  }

  return (
    <div className="welcome">
      <section className="pitch">
        <Logo />
        <h1>Say what you feel like eating.</h1>
        <p className="say">“Kuch teekha, 300 ke andar, aadhe ghante mein. No peanuts.”</p>
        <p>Genie finds it, checks it against your diet and allergies, and shows you the bill. Nothing is ordered until you say yes.</p>
      </section>
      <form className="card" onSubmit={submit}>
        {reason && <p className="notice">{reason}</p>}
        <div className="tabs" role="tablist">
          {(["guest", "signup", "login"] as Mode[]).map((m) => (
            <button key={m} type="button" role="tab" aria-selected={mode === m} onClick={() => { setMode(m); setError(""); }}>
              {{ guest: "Try it now", signup: "Sign up", login: "Log in" }[m]}
            </button>
          ))}
        </div>
        {mode === "signup" && <label>Name<input name="name" required maxLength={60} autoComplete="name" /></label>}
        {mode !== "guest" && (
          <>
            <label>Email<input name="email" type="email" required autoComplete="email" /></label>
            <label>Password<input name="password" type="password" required minLength={mode === "signup" ? 8 : 1} autoComplete={mode === "signup" ? "new-password" : "current-password"} /></label>
          </>
        )}
        {mode !== "login" && <ProfileForm value={draft} onChange={setDraft} />}
        {error && <p className="error" role="alert">{error}</p>}
        <button className="btn big" disabled={busy}>{busy ? "One moment…" : { guest: "Start ordering", signup: "Create account", login: "Log in" }[mode]}</button>
        {mode === "login" && <p className="meta">Demo account: demo@twiggy.dev / twiggy-demo-1</p>}
      </form>
    </div>
  );
}
