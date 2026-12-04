"use client";
import { create } from "zustand";

export type User = { id: string; email: string; full_name: string; role: string; permissions: string[]; mfa_enabled: boolean };
export type Citation = {
  n?: number; evidence_id: string; evidence_number?: string; filename?: string; evidence_kind?: string; kind?: string;
  passage_id?: string | null; quote?: string; locator?: Record<string, any>; source_kind?: string; extraction_method?: string; stance?: string;
};

type AuthState = { token: string | null; user: User | null; ready: boolean; set: (t: string, u: User) => void; clear: () => void; hydrate: () => void };

/* The session token lives in memory and sessionStorage (cleared when the tab closes). It is sent
   only as an Authorization header, never as a cookie, so cross-site request forgery does not apply. */
export const useAuth = create<AuthState>((set) => ({
  token: null,
  user: null,
  ready: false,
  set: (token, user) => {
    sessionStorage.setItem("nexus.session", JSON.stringify({ token, user }));
    set({ token, user, ready: true });
  },
  clear: () => {
    sessionStorage.removeItem("nexus.session");
    set({ token: null, user: null, ready: true });
  },
  hydrate: () => {
    try {
      const s = JSON.parse(sessionStorage.getItem("nexus.session") || "null");
      set({ token: s?.token || null, user: s?.user || null, ready: true });
    } catch {
      set({ ready: true });
    }
  },
}));

export const can = (u: User | null, perm: string) => !!u?.permissions.includes(perm);

type UiState = { source: Citation | null; openSource: (c: Citation) => void; closeSource: () => void };
export const useUi = create<UiState>((set) => ({ source: null, openSource: (c) => set({ source: c }), closeSource: () => set({ source: null }) }));
