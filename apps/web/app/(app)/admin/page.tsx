"use client";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { fmtBytes, fmtTime } from "@/lib/format";
import { Badge, ErrorNote, KV, Loading, Panel } from "@/components/ui";

export default function Admin() {
  const st = useQuery({ queryKey: ["system-status"], queryFn: () => api("/system/status"), refetchInterval: 10000 });
  const models = useQuery({ queryKey: ["models"], queryFn: () => api("/models") });
  const sec = useQuery({ queryKey: ["security-events"], queryFn: () => api("/security-events", { params: { limit: 50 } }) });
  if (st.isLoading || models.isLoading) return <Loading />;
  if (st.error) return <div className="p-4"><ErrorNote error={st.error} /></div>;
  const s = st.data, m = models.data;
  return (
    <div className="p-6 space-y-4">
      <h1 className="text-[22px] leading-7 font-semibold text-slate-100">System Administration</h1>
      <div className="grid lg:grid-cols-2 gap-3">
        <Panel title="System">
          <KV rows={[["Environment", s.environment], ["Database", s.database_dialect], ["Vault encryption at rest", <Badge key="e" value={s.vault_encrypted_at_rest ? "ok" : "requires_review"} label={s.vault_encrypted_at_rest ? `enabled · one key per file · vault key ${s.vault_key_id}` : "NOT enabled (set NEXUS_VAULT_KEY)"} />],
            ["Vault size", fmtBytes(s.vault_bytes)], ["Disk free", `${fmtBytes(s.disk_free_bytes)} of ${fmtBytes(s.disk_total_bytes)}`], ["Audit chain", <Badge key="a" value={s.audit_chain.ok ? "intact" : "broken"} label={`${s.audit_chain.ok ? "intact" : "BROKEN"} · ${s.audit_chain.checked} events`} />],
            ["Signed checkpoints", <Badge key="c" value={s.audit_checkpoints.signing_key ? "ok" : "requires_review"} label={s.audit_checkpoints.signing_key ? `${s.audit_checkpoints.count} signed · key ${s.audit_checkpoints.signing_key}` : "NOT enabled (set NEXUS_AUDIT_SIGNING_KEY)"} />],
            ["Malware scanner", s.malware_scanner], ["Local language model", s.llm.detail], ["External AI APIs", m.external_ai_apis], ["Jobs", Object.entries(s.jobs).map(([k, v]) => `${v} ${k}`).join(" · ") || "none"], ["Users", s.users],
            ["Limits", <span key="l" className="mono text-[12px]">{JSON.stringify(s.limits)}</span>]]} />
        </Panel>
        <Panel title="Hardware">
          <KV rows={[["Platform", m.hardware.platform], ["Python", m.hardware.python], ["GPU", m.hardware.gpu.present ? m.hardware.gpu.devices.map((d: any) => `${d.name} ${d.memory_used_mb}/${d.memory_total_mb} MB, ${d.utilization_pct}%`).join("; ") : m.hardware.gpu.detail],
            ["Disk free for models and evidence", fmtBytes(m.hardware.disk_free_bytes)]]} />
        </Panel>
      </div>
      <Panel title="Model management">
        <table className="w-full"><thead><tr><th className="th">Task</th><th className="th">Model / engine</th><th className="th">Version</th><th className="th">Licence</th><th className="th">Health</th><th className="th">Invocations</th><th className="th">Mean latency</th><th className="th">Failures</th><th className="th">Detail</th></tr></thead>
          <tbody>{m.models.map((x: any) => (
            <tr key={x.task}><td className="td">{x.task.replace(/_/g, " ")}</td><td className="td mono text-slate-200">{x.name}</td><td className="td mono text-[12px]">{x.version}{x.size_bytes ? ` · ${fmtBytes(x.size_bytes)}` : ""}{x.runtime ? ` · ${x.runtime}` : ""}</td><td className="td">{x.license}</td>
              <td className="td"><Badge value={x.available ? "ok" : "x"} label={x.available ? "available" : "not available"} t={x.available ? "green" : "slate"} /></td>
              <td className="td tabular-nums">{x.usage?.invocations ?? 0}</td><td className="td tabular-nums">{x.usage?.mean_latency_ms != null ? `${x.usage.mean_latency_ms} ms` : "-"}</td><td className="td tabular-nums">{x.usage?.failures ?? 0}</td><td className="td text-[12px] text-slate-500">{x.detail}</td></tr>))}</tbody></table>
        <div className="px-3 py-2 text-[12px] text-slate-500">Latency and invocation figures are measured from recorded model executions on this installation.</div>
      </Panel>
      <Panel title="Benchmark results (stored evaluation runs)">
        {m.benchmarks.length ? m.benchmarks.map((b: any) => (
          <details key={b.id} className="px-3 py-2 border-b border-line/60"><summary className="cursor-pointer"><span className="mono text-sky-300">{b.suite}</span> · {fmtTime(b.created_at)}</summary>
            <pre className="mono text-[12px] mt-1 overflow-auto max-h-80">{JSON.stringify({ metrics: b.metrics, models: b.model_versions, config: b.pipeline_config }, null, 1)}</pre></details>))
          : <div className="px-3 py-4 text-slate-500">No evaluation runs stored. Run <span className="mono">python -m evaluations.run</span>.</div>}
      </Panel>
      <Panel title="Security events">
        {sec.data?.items.length ? <table className="w-full"><tbody>{sec.data.items.map((e: any) => (
          <tr key={e.id}><td className="td mono whitespace-nowrap">{fmtTime(e.created_at)}</td><td className="td"><Badge value={e.severity === "critical" ? "critical" : e.severity === "warning" ? "requires_review" : "x"} label={e.severity} /></td><td className="td mono">{e.kind}</td><td className="td">{e.actor}</td><td className="td mono text-slate-500">{e.ip}</td><td className="td mono text-[12px] text-slate-400 break-all">{JSON.stringify(e.detail)}</td></tr>))}</tbody></table>
          : <div className="px-3 py-4 text-slate-500">No security events.</div>}
      </Panel>
    </div>
  );
}
