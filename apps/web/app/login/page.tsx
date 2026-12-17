"use client";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/store";
import { ErrorNote, Field } from "@/components/ui";

export default function Login() {
  const router = useRouter();
  const queryClient = useQueryClient(); // a new person signing in never sees the previous person's cached data
  const { user, ready, set } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [mfaToken, setMfaToken] = useState<string | null>(null);
  const [code, setCode] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => { if (ready && user) router.replace("/"); }, [ready, user, router]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const r = mfaToken
        ? await api("/auth/mfa", { body: { mfa_token: mfaToken, code } })
        : await api("/auth/login", { body: { email, password } });
      if (r.mfa_required) setMfaToken(r.mfa_token);
      else { queryClient.clear(); set(r.user, r.csrf_token); router.replace("/"); }
    } catch (err) { setError(err); } finally { setBusy(false); }
  }

  return (
    <main className="min-h-screen grid place-items-center p-6">
      <form onSubmit={submit} className="panel w-full max-w-sm p-7 space-y-4" aria-label="Sign in">
        <div className="flex items-center gap-3">
          <span aria-hidden className="inline-flex h-11 w-11 items-center justify-center rounded-lg text-[15px] font-bold" style={{ background: "rgb(var(--accent-dim))", color: "rgb(var(--on-accent))" }}>SN</span>
          <div>
            <div className="text-[12px] font-semibold tracking-[0.22em] text-slate-500">SENTORIN</div>
            <h1 className="text-xl font-semibold text-slate-100 tracking-wide leading-tight">NEXUS</h1>
          </div>
        </div>
        <p className="text-slate-500 !mt-2">Investigative evidence analysis. Sign in to continue.</p>
        {!mfaToken ? (
          <>
            <Field label="Email"><input className="input" type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} /></Field>
            <Field label="Password"><input className="input" type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} /></Field>
          </>
        ) : (
          <Field label="Authenticator code"><input className="input mono" inputMode="numeric" autoFocus required minLength={6} maxLength={8} value={code} onChange={(e) => setCode(e.target.value)} /></Field>
        )}
        <ErrorNote error={error} />
        <button className="btn-primary w-full !py-2" disabled={busy}>{busy ? "Signing in…" : mfaToken ? "Verify code" : "Sign in"}</button>
        <p className="text-[12px] text-slate-600">Authorized use only. Activity is recorded in a tamper-evident audit log.</p>
      </form>
    </main>
  );
}
