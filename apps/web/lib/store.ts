"use client";
import { create } from "zustand";

export type User = { id: string; email: string; full_name: string; role: string; permissions: string[]; mfa_enabled: boolean };
export type Citation = {
  n?: number; evidence_id: string; evidence_number?: string; filename?: string; evidence_kind?: string; kind?: string;
  passage_id?: string | null; quote?: string; locator?: Record<string, any>; source_kind?: string; extraction_method?: string; stance?: string;
};

type AuthState = {
  user: User | null; csrf: string | null; ready: boolean;
  set: (u: User, csrf: string) => void; clear: () => void; hydrate: () => Promise<void>;
};

/* The session lives in an HttpOnly cookie that scripts cannot read, so an injected script cannot copy it out of the
   browser. Requests that change something also carry a CSRF token that is held only in memory here; after a reload
   it is fetched again from /auth/me. Nothing about the session is written to sessionStorage or localStorage. */
export const useAuth = create<AuthState>((set) => ({
  user: null,
  csrf: null,
  ready: false,
  set: (user, csrf) => set({ user, csrf, ready: true }),
  clear: () => set({ user: null, csrf: null, ready: true }),
  hydrate: async () => {
    try {
      sessionStorage.removeItem("nexus.session"); // left by versions before 0.9, which kept the token here
    } catch { /* storage unavailable */ }
    try {
      const res = await fetch(`${(process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000")}/api/v1/auth/me`,
        { credentials: "include", cache: "no-store", headers: { "X-Nexus-Client": "web" } });
      if (!res.ok) {
        await res.text().catch(() => ""); // read the body so the request completes (an unread one stays open)
        set({ user: null, csrf: null, ready: true });
        return;
      }
      const me = await res.json();
      set({ user: me, csrf: me.csrf_token ?? null, ready: true });
    } catch {
      set({ user: null, csrf: null, ready: true });
    }
  },
}));

export const can = (u: User | null, perm: string) => !!u?.permissions.includes(perm);

type UiState = { source: Citation | null; openSource: (c: Citation) => void; closeSource: () => void };
export const useUi = create<UiState>((set) => ({ source: null, openSource: (c) => set({ source: c }), closeSource: () => set({ source: null }) }));
