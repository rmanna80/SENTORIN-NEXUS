"use client";
import { useState } from "react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/store";
import { Badge, ErrorNote, Field, KV, Panel } from "@/components/ui";

export default function Settings() {
  const { user, set } = useAuth();
  const [pw, setPw] = useState({ current_password: "", new_password: "" });
  const [setup, setSetup] = useState<any>(null);
  const [code, setCode] = useState("");
  const [msg, setMsg] = useState("");
  const [error, setError] = useState<unknown>(null);
  if (!user) return null;
  const run = async (fn: () => Promise<void>) => { setError(null); setMsg(""); try { await fn(); } catch (e) { setError(e); } };
  return (
    <div className="p-6 space-y-4 max-w-3xl">
      <h1 className="text-[22px] leading-7 font-semibold text-slate-100">Settings</h1>
      <ErrorNote error={error} />
      {msg && <div role="status" className="rounded border border-emerald-800 bg-emerald-950/40 px-3 py-2 text-emerald-200">{msg}</div>}
      <Panel title="Account"><KV rows={[["Name", user.full_name], ["Email", user.email], ["Role", user.role], ["Permissions", <span key="p" className="mono text-[12px]">{user.permissions.join(" · ")}</span>]]} /></Panel>
      <Panel title="Change password">
        <form className="p-3 grid md:grid-cols-3 gap-2 items-end" onSubmit={(e) => { e.preventDefault(); run(async () => { const r = await api("/auth/password", { body: pw }); set(r.access_token, r.user); setPw({ current_password: "", new_password: "" }); setMsg("Password changed. Other sessions were signed out."); }); }}>
          <Field label="Current password"><input className="input" type="password" autoComplete="current-password" required value={pw.current_password} onChange={(e) => setPw({ ...pw, current_password: e.target.value })} /></Field>
          <Field label="New password (12+ chars, mixed)"><input className="input" type="password" autoComplete="new-password" required minLength={12} value={pw.new_password} onChange={(e) => setPw({ ...pw, new_password: e.target.value })} /></Field>
          <button className="btn-primary">Change password</button>
        </form>
      </Panel>
      <Panel title="Multi-factor authentication" actions={<Badge value={user.mfa_enabled ? "ok" : "x"} label={user.mfa_enabled ? "enabled" : "not enabled"} t={user.mfa_enabled ? "green" : "amber"} />}>
        <div className="p-3 space-y-2">
          {user.mfa_enabled ? <p className="text-slate-400">An authenticator code is required at sign-in. An administrator can reset it if you lose your device.</p> : !setup ? (
            <button className="btn-primary" onClick={() => run(async () => setSetup(await api("/auth/mfa/setup", { method: "POST" })))}>Set up authenticator app</button>
          ) : (
            <form className="space-y-2" onSubmit={(e) => { e.preventDefault(); run(async () => { await api("/auth/mfa/enable", { body: { code } }); const me = await api("/auth/me"); set(useAuth.getState().token!, me); setSetup(null); setMsg("Multi-factor authentication enabled."); }); }}>
              <p className="text-slate-400">Add this secret to a TOTP authenticator app, then enter the current code.</p>
              <div className="mono bg-ink-900 border border-line rounded p-2 break-all select-all">{setup.secret}</div>
              <div className="mono text-[12px] text-slate-500 break-all">{setup.otpauth_uri}</div>
              <div className="flex gap-2"><input className="input mono w-40" inputMode="numeric" required minLength={6} maxLength={8} placeholder="123456" value={code} onChange={(e) => setCode(e.target.value)} aria-label="Authenticator code" /><button className="btn-primary">Enable</button></div>
            </form>)}
        </div>
      </Panel>
      <Panel title="Data handling"><div className="p-3 text-slate-400 space-y-1">
        <p>All evidence processing runs on this installation. This interface communicates only with the configured local NEXUS API and loads no external fonts, scripts, maps or analytics.</p>
        <p>The session token is kept in this browser tab only and is cleared when the tab closes or you sign out.</p></div></Panel>
    </div>
  );
}
