"use client";
import { usePathname } from "next/navigation";
import { GUIDES, guideFor } from "@/lib/guides";
import { usePrefs } from "@/lib/prefs";

/** A strip under the top bar: one sentence on what this screen is for, and an expandable "how to use this page". */
export default function Guide() {
  const path = usePathname();
  const id = guideFor(path, "");
  const open = usePrefs((s) => (id ? s.guides[id] : false)) ?? false;
  const setGuide = usePrefs((s) => s.setGuide);
  if (!id) return null;
  const g = GUIDES[id];
  return (
    <div className="shrink-0 border-b border-line bg-ink-900" data-testid="page-guide">
      <div className="flex items-start gap-3 px-5 py-2">
        <span aria-hidden className="mt-0.5 inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-sky-950 text-sky-300 text-[13px] font-bold">i</span>
        <p className="grow text-[13px] text-slate-400"><span className="font-semibold text-slate-200">{g.title}.</span> {g.purpose}</p>
        <button className="shrink-0 text-[13px] font-medium link" aria-expanded={open} aria-controls="page-guide-body" onClick={() => setGuide(id, !open)}>
          {open ? "Hide help" : "How to use this page"}
        </button>
      </div>
      {open && (
        <div id="page-guide-body" className="grid gap-4 px-5 pb-4 pt-1 md:grid-cols-3 text-[13px]">
          <div>
            <div className="font-semibold text-slate-200 mb-1">What you should get from it</div>
            <p className="text-slate-400">{g.get}</p>
          </div>
          <div>
            <div className="font-semibold text-slate-200 mb-1">How to use it</div>
            <ol className="list-decimal pl-4 space-y-0.5 text-slate-400">{g.steps.map((s) => <li key={s}>{s}</li>)}</ol>
          </div>
          {g.limits && (
            <div>
              <div className="font-semibold text-slate-200 mb-1">Keep in mind</div>
              <p className="text-slate-400">{g.limits}</p>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
