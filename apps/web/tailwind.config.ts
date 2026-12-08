import type { Config } from "tailwindcss";

/* Every colour resolves to a CSS variable defined in app/globals.css (light set on :root, dark set on html.dark). */
const v = (name: string) => `rgb(var(--${name}) / <alpha-value>)`;

export default {
  content: ["./app/**/*.{ts,tsx}", "./components/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        slate: { 50: v("slate-50"), 100: v("slate-100"), 200: v("slate-200"), 300: v("slate-300"), 400: v("slate-400"), 500: v("slate-500"), 600: v("slate-600"), 700: v("slate-700"), 800: v("slate-800"), 900: v("slate-900"), 950: v("slate-950") },
        sky: { 50: v("sky-50"), 100: v("sky-100"), 200: v("sky-200"), 300: v("sky-300"), 400: v("sky-400"), 500: v("sky-500"), 600: v("sky-600"), 700: v("sky-700"), 800: v("sky-800"), 900: v("sky-900"), 950: v("sky-950") },
        emerald: { 50: v("emerald-50"), 100: v("emerald-100"), 200: v("emerald-200"), 300: v("emerald-300"), 400: v("emerald-400"), 500: v("emerald-500"), 600: v("emerald-600"), 700: v("emerald-700"), 800: v("emerald-800"), 900: v("emerald-900"), 950: v("emerald-950") },
        amber: { 50: v("amber-50"), 100: v("amber-100"), 200: v("amber-200"), 300: v("amber-300"), 400: v("amber-400"), 500: v("amber-500"), 600: v("amber-600"), 700: v("amber-700"), 800: v("amber-800"), 900: v("amber-900"), 950: v("amber-950") },
        red: { 50: v("red-50"), 100: v("red-100"), 200: v("red-200"), 300: v("red-300"), 400: v("red-400"), 500: v("red-500"), 600: v("red-600"), 700: v("red-700"), 800: v("red-800"), 900: v("red-900"), 950: v("red-950") },
        cyan: { 50: v("cyan-50"), 100: v("cyan-100"), 200: v("cyan-200"), 300: v("cyan-300"), 400: v("cyan-400"), 500: v("cyan-500"), 600: v("cyan-600"), 700: v("cyan-700"), 800: v("cyan-800"), 900: v("cyan-900"), 950: v("cyan-950") },
        ink: { 950: v("ink-950"), 900: v("ink-900"), 850: v("ink-850"), 800: v("ink-800"), 700: v("ink-700"), 600: v("ink-600"), 500: v("ink-500") },
        line: v("line"),
        accent: { DEFAULT: v("accent"), dim: v("accent-dim") },
      },
      fontFamily: {
        sans: ["Inter", "Segoe UI Variable Text", "Segoe UI", "system-ui", "-apple-system", "Roboto", "Helvetica Neue", "Arial", "sans-serif"],
        mono: ["ui-monospace", "Cascadia Mono", "SFMono-Regular", "Menlo", "Consolas", "monospace"],
      },
    },
  },
  plugins: [],
} satisfies Config;
