"use client";
import { useParams } from "next/navigation";
import Assistant from "@/components/Assistant";

export default function AssistantPage() {
  const { caseId } = useParams<{ caseId: string }>();
  return (
    <div className="h-full flex flex-col">
      <div className="px-4 py-3 border-b border-line"><h1 className="text-[22px] leading-7 font-semibold text-slate-100">AI Case Assistant</h1>
        <p className="text-[12px] text-slate-500">Scoped to this case only. Click any citation to open the exact source in the context panel.</p></div>
      <div className="flex-1 min-h-0 max-w-4xl w-full"><Assistant caseId={caseId} /></div>
    </div>
  );
}
