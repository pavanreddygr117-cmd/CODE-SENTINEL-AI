// Minimal ESLint 9 flat config used by CODE SENTINEL AI (no plugins required).
export default [
  {
    files: ["**/*.js", "**/*.jsx", "**/*.mjs"],
    languageOptions: { ecmaVersion: "latest", sourceType: "module" },
    rules: {
      "no-unused-vars": "warn", "eqeqeq": "warn", "no-eval": "error", "no-implied-eval": "error",
      "no-var": "warn", "no-redeclare": "error", "no-dupe-keys": "error", "no-unreachable": "warn",
      "no-self-assign": "error", "use-isnan": "error", "no-cond-assign": "error",
    },
  },
];
