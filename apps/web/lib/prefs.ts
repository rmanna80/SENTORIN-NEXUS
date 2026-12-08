"use client";
import { create } from "zustand";

/* Per-browser display preferences. Stored in localStorage; reading can fail (private mode, blocked storage),
   in which case the defaults apply and nothing is remembered. Nothing here affects what the server returns. */
type Prefs = {
  theme: "light" | "dark";
  technical: boolean;             // show hashes, method names, model versions
  guides: Record<string, boolean>; // page id -> expanded
  setTheme: (t: "light" | "dark") => void;
  setTechnical: (v: boolean) => void;
  setGuide: (id: string, open: boolean) => void;
  hydrate: () => void;
};

const KEY = "nexus.prefs";
const save = (s: Pick<Prefs, "theme" | "technical" | "guides">) => {
  try { localStorage.setItem(KEY, JSON.stringify({ theme: s.theme, technical: s.technical, guides: s.guides })); } catch { /* not remembered */ }
};
const apply = (s: Pick<Prefs, "theme" | "technical">) => {
  document.documentElement.classList.toggle("dark", s.theme === "dark");
  document.documentElement.classList.toggle("tech", s.technical);
};

export const usePrefs = create<Prefs>((set, get) => ({
  theme: "light",
  technical: false,
  guides: {},
  setTheme: (theme) => { set({ theme }); apply(get()); save(get()); },
  setTechnical: (technical) => { set({ technical }); apply(get()); save(get()); },
  setGuide: (id, open) => { set({ guides: { ...get().guides, [id]: open } }); save(get()); },
  hydrate: () => {
    try {
      const s = JSON.parse(localStorage.getItem(KEY) || "null");
      if (s) set({ theme: s.theme === "dark" ? "dark" : "light", technical: !!s.technical, guides: s.guides || {} });
    } catch { /* defaults */ }
    apply(get());
  },
}));
