"use client";
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { fmtTime } from "@/lib/format";
import { Badge, ErrorNote, Field, Loading, Panel } from "@/components/ui";

export default function Team() {
  const qc = useQueryClient();
  const users = useQuery({ queryKey: ["users"], queryFn: () => api("/users") });
  const org = useQuery({ queryKey: ["org"], queryFn: () => api("/organizations") });
  const [form, setForm] = useState({ email: "", full_name: "", password: "", role: "investigator", department: "" });
  const [error, setError] = useState<unknown>(null);
  const run = async (fn: () => Promise<unknown>) => { setError(null); try { await fn(); qc.invalidateQueries({ queryKey: ["users"] }); } catch (e) { setError(e); } };
  const roles = org.data?.roles || [];
  return (
    <div className="p-6 space-y-4">
      <h1 className="text-[22px] leading-7 font-semibold text-slate-100">Team Management</h1>
      <ErrorNote error={error} />
      <Panel title="Add user">
        <form className="p-3 grid md:grid-cols-5 gap-2 items-end" onSubmit={(e) => { e.preventDefault(); run(() => api("/users", { body: { ...form, department: form.department || null } }).then(() => setForm({ ...form, email: "", full_name: "", password: "" }))); }}>
          <Field label="Email"><input className="input" type="email" required value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} /></Field>
          <Field label="Full name"><input className="input" required value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} /></Field>
          <Field label="Initial password (12+ chars)"><input className="input" type="password" required minLength={12} autoComplete="new-password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} /></Field>
          <Field label="Role"><select className="input" value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}>{roles.map((r: any) => <option key={r.name}>{r.name}</option>)}</select></Field>
          <button className="btn-primary">Create user</button>
        </form>
      </Panel>
      <Panel title="Users">
        {users.isLoading ? <Loading /> : (
          <table className="w-full"><thead><tr><th className="th">User</th><th className="th">Role</th><th className="th">State</th><th className="th">MFA</th><th className="th">Last sign-in</th><th className="th">Actions</th></tr></thead>
            <tbody>{users.data?.items.map((u: any) => (
              <tr key={u.id}><td className="td text-slate-200">{u.full_name}<div className="text-[12px] text-slate-500">{u.email}</div></td>
                <td className="td"><select className="input !py-1 w-36" value={u.role} aria-label={`Role for ${u.email}`} onChange={(e) => run(() => api(`/users/${u.id}`, { method: "PATCH", body: { role: e.target.value } }))}>{roles.map((r: any) => <option key={r.name}>{r.name}</option>)}</select></td>
                <td className="td"><Badge value={u.is_active ? "ok" : "failed"} label={u.is_active ? "active" : "deactivated"} />{u.locked && <span className="ml-1"><Badge value="failed" label="locked" /></span>}</td>
                <td className="td"><Badge value={u.mfa_enabled ? "ok" : "x"} label={u.mfa_enabled ? "enabled" : "not enabled"} t={u.mfa_enabled ? "green" : "amber"} /></td>
                <td className="td mono text-slate-500">{fmtTime(u.last_login_at)}</td>
                <td className="td"><div className="flex gap-1">
                  <button className="btn" onClick={() => run(() => api(`/users/${u.id}`, { method: "PATCH", body: { is_active: !u.is_active } }))}>{u.is_active ? "Deactivate" : "Reactivate"}</button>
                  {u.locked && <button className="btn" onClick={() => run(() => api(`/users/${u.id}`, { method: "PATCH", body: { unlock: true } }))}>Unlock</button>}
                  {u.mfa_enabled && <button className="btn" onClick={() => run(() => api(`/users/${u.id}`, { method: "PATCH", body: { reset_mfa: true } }))}>Reset MFA</button>}
                </div></td></tr>))}</tbody></table>)}
      </Panel>
      <Panel title="Roles and permissions">
        <table className="w-full"><tbody>{roles.map((r: any) => <tr key={r.name}><td className="td w-32"><Badge value={r.name} t="slate" /></td><td className="td mono text-[12px] text-slate-400">{r.permissions.join(" · ")}</td></tr>)}</tbody></table>
        <div className="px-3 py-2 text-[12px] text-slate-500">Case data additionally requires case membership. Administrators manage accounts but have no implicit access to case evidence.</div>
      </Panel>
    </div>
  );
}
