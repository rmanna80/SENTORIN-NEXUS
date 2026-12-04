"use client";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/store";
import { ErrorNote, Field } from "@/components/ui";

export default function Login() {
  const router = useRouter();
  const { token, ready, set } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [mfaToken, setMfaToken] = useState<string | null>(null);
  const [code, setCode] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => { if (ready && token) router.replace("/"); }, [ready, token, router]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const r = mfaToken
        ? await api("/auth/mfa", { body: { mfa_token: mfaToken, code } })
        : await api("/auth/login", { body: { email, password } });
      if (r.mfa_required) setMfaToken(r.mfa_token);
      else { set(r.access_token, r.user); router.replace("/"); }
    } catch (err) { setError(err); } finally { setBusy(false); }
  }

  return (
    <main className="min-h-screen grid place-items-center p-6">
      <form onSubmit={submit} className="panel w-full max-w-sm p-6 space-y-4" aria-label="Sign in">
        <div>
          <div className="text-[11px] tracking-[0.3em] text-accent">SENTORIN</div>
          <h1 className="text-xl font-semibold text-slate-100 tracking-wide">NEXUS</h1>
          <p className="text-slate-500 mt-1">Every detail matters. Every connection counts.</p>
        </div>
        {!mfaToken ? (
          <>
            <Field label="Email"><input className="input" type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} /></Field>
            <Field label="Password"><input className="input" type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} /></Field>
          </>
        ) : (
          <Field label="Authenticator code"><input className="input mono" inputMode="numeric" autoFocus required minLength={6} maxLength={8} value={code} onChange={(e) => setCode(e.target.value)} /></Field>
        )}
        <ErrorNote error={error} />
        <button className="btn-primary w-full" disabled={busy}>{busy ? "Signing in…" : mfaToken ? "Verify code" : "Sign in"}</button>
        <p className="text-[11px] text-slate-600">Authorized use only. Activity is recorded in a tamper-evident audit log.</p>
      </form>
    </main>
  );
}
