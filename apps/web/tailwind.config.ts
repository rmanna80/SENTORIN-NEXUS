import type { Config } from "tailwindcss";

export default {
  content: ["./app/**/*.{ts,tsx}", "./components/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        ink: { 950: "#05070b", 900: "#080b12", 850: "#0b101a", 800: "#0f1623", 700: "#152033", 600: "#1d2b44", 500: "#2a3b59" },
        line: "#1e2a3f",
        accent: { DEFAULT: "#38bdf8", dim: "#0e7490" },
      },
      fontFamily: {
        sans: ["ui-sans-serif", "system-ui", "Segoe UI", "Roboto", "Helvetica Neue", "Arial", "sans-serif"],
        mono: ["ui-monospace", "SFMono-Regular", "Menlo", "Consolas", "monospace"],
      },
    },
  },
  plugins: [],
} satisfies Config;
