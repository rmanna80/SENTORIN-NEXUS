"use client";
import { useParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import Assistant from "@/components/Assistant";
import FindingsList from "@/components/Findings";
import SourcePreview from "@/components/SourcePreview";
import { Tabs } from "@/components/ui";
import { useUi } from "@/lib/store";

type Tab = "source" | "assistant" | "findings";

/** Case workspace: main analysis area + a resizable, collapsible context panel
    (source preview, contextual assistant, findings). */
export default function CaseLayout({ children }: { children: React.ReactNode }) {
  const { caseId } = useParams<{ caseId: string }>();
  const source = useUi((s) => s.source);
  const [tab, setTab] = useState<Tab>("assistant");
  const [open, setOpen] = useState(false);   // opens by itself when a source is cited or clicked
  const [width, setWidth] = useState(400);
  const dragging = useRef(false);

  useEffect(() => { if (source) { setTab("source"); setOpen(true); } }, [source]);
  useEffect(() => {
    const move = (e: PointerEvent) => { if (dragging.current) setWidth(Math.max(280, Math.min(900, window.innerWidth - e.clientX))); };
    const up = () => (dragging.current = false);
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    return () => { window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", up); };
  }, []);

  return (
    <div className="h-full flex min-w-0">
      <div className="flex-1 min-w-0 overflow-auto">{children}</div>
      {open ? (
        <>
          <div role="separator" aria-orientation="vertical" aria-label="Resize context panel" tabIndex={0}
            className="w-1 cursor-col-resize bg-line hover:bg-accent-dim"
            onPointerDown={() => (dragging.current = true)}
            onKeyDown={(e) => { if (e.key === "ArrowLeft") setWidth((w) => Math.min(900, w + 24)); if (e.key === "ArrowRight") setWidth((w) => Math.max(280, w - 24)); }} />
          <aside style={{ width }} className="shrink-0 bg-ink-850 flex flex-col min-h-0" aria-label="Case context panel">
            <div className="flex items-center justify-between">
              <Tabs<Tab> value={tab} onChange={setTab} items={[["source", "Source preview"], ["assistant", "AI assistant"], ["findings", "Findings"]]} />
              <button className="btn m-1" onClick={() => setOpen(false)} aria-label="Hide the side panel">Hide</button>
            </div>
            <div className="flex-1 min-h-0 overflow-auto">
              {tab === "source" && <SourcePreview caseId={caseId} />}
              {tab === "assistant" && <Assistant caseId={caseId} />}
              {tab === "findings" && <FindingsList caseId={caseId} compact />}
            </div>
          </aside>
        </>
      ) : (
        <button className="shrink-0 w-9 border-l border-line bg-ink-900 text-slate-500 hover:text-slate-200 hover:bg-ink-800" onClick={() => setOpen(true)} aria-label="Sources &amp; assistant: open the side panel"
          title="Open the side panel: source preview, assistant and findings">
          <span className="[writing-mode:vertical-rl] text-[13px] font-medium">Sources &amp; assistant</span>
        </button>
      )}
    </div>
  );
}
