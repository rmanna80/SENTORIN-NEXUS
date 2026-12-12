"use client";
import { create } from "zustand";
import { api } from "@/lib/api";

/* Uploads run here, outside any screen, so moving to another screen does not interrupt them.
   Files are sent a few at a time: progress is real, and one failed request does not lose the rest.
   They stop only if the browser tab is closed or reloaded (the browser then asks first), or on sign-out. */
export type UploadJob = {
  id: number; caseId: string; label: string; total: number; sent: number; accepted: number; rejected: number;
  problems: { name: string; reason: string }[]; state: "uploading" | "finished" | "stopped"; error?: string; startedAt: number;
};
type Store = {
  jobs: UploadJob[];
  start: (caseId: string, label: string, files: File[], fields: Record<string, string>) => void;
  dismiss: (id: number) => void;
};

const BATCH = 5;
let seq = 0;
let chain: Promise<void> = Promise.resolve();     // one job at a time, in the order started, so evidence numbers follow the order chosen

export const useUploads = create<Store>((set, get) => {
  const patch = (id: number, f: (j: UploadJob) => Partial<UploadJob>) => set({ jobs: get().jobs.map((j) => (j.id === id ? { ...j, ...f(j) } : j)) });
  async function run(id: number, caseId: string, files: File[], fields: Record<string, string>) {
    for (let i = 0; i < files.length; i += BATCH) {
      const part = files.slice(i, i + BATCH);
      const form = new FormData();
      form.append("case_id", caseId);
      Object.entries(fields).forEach(([k, v]) => v && form.append(k, v));
      part.forEach((f) => form.append("files", f));
      try {
        const r: any = await api("/evidence/upload", { form });
        patch(id, (j) => ({ sent: j.sent + part.length, accepted: j.accepted + r.accepted, rejected: j.rejected + r.rejected,
          problems: [...j.problems, ...r.items.filter((x: any) => !x.accepted).map((x: any) => ({ name: x.original_filename, reason: `${x.status}: ${x.status_detail || ""}` }))] }));
      } catch (e: any) {
        const left = files.slice(i).map((f) => f.name);
        patch(id, () => ({ state: "stopped", error: `${e?.message || "The upload failed."} ${left.length} file(s) were not sent: ${left.slice(0, 5).join(", ")}${left.length > 5 ? "…" : ""}` }));
        return;
      }
    }
    patch(id, () => ({ state: "finished" }));
  }
  return {
    jobs: [],
    start: (caseId, label, files, fields) => {
      if (!files.length) return;
      const id = ++seq;
      set({ jobs: [...get().jobs, { id, caseId, label, total: files.length, sent: 0, accepted: 0, rejected: 0, problems: [], state: "uploading", startedAt: Date.now() }] });
      chain = chain.then(() => run(id, caseId, files, fields));
    },
    dismiss: (id) => set({ jobs: get().jobs.filter((j) => j.id !== id || j.state === "uploading") }),
  };
});

export const uploading = (jobs: UploadJob[]) => jobs.some((j) => j.state === "uploading");
