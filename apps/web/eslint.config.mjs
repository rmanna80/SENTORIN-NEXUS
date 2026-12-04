import nextVitals from "eslint-config-next/core-web-vitals";

const config = [
  { ignores: [".next/**", "node_modules/**", "playwright-report/**", "test-results/**", "next-env.d.ts"] },
  ...nextVitals,
  {
    rules: {
      "react/jsx-key": "off",
      "react-hooks/exhaustive-deps": "off",
      // Four effects clear stale blob URLs / selection before an async reload. That is a deliberate
      // reset (a stale image must never be shown against a new evidence id), not derived state.
      "react-hooks/set-state-in-effect": "off",
    },
  },
];

export default config;
