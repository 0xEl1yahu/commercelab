import noLiteralColours from "./eslint-rules/no-literal-colours.mjs";
import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTs from "eslint-config-next/typescript";

const eslintConfig = defineConfig([
  ...nextVitals,
  ...nextTs,
  {
    files: ["{app,components}/**/*.{jsx,tsx}"],
    plugins: { storefront: { rules: { "no-literal-colours": noLiteralColours } } },
    rules: { "storefront/no-literal-colours": "error" },
  },
  // Override default ignores of eslint-config-next.
  globalIgnores([
    // Default ignores of eslint-config-next:
    ".next/**",
    "out/**",
    "build/**",
    "next-env.d.ts",
    // Playwright output (coordinator fix after F3: lint failed after any e2e run).
    "playwright-report/**",
    "test-results/**",
  ]),
]);

export default eslintConfig;
