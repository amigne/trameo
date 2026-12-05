import { defineConfig } from "i18next-cli";

/**
 * Message extraction of one package (ADR 0027): English keys in the code, one catalog per
 * language in `locales/`. `hooks` names the package's hook that returns its `t`.
 */
export function messagesConfig(hooks: readonly string[] = []) {
  return defineConfig({
    locales: ["en", "fr"],
    extract: {
      input: ["src/**/*.{ts,tsx}"],
      ignore: ["src/**/*.test.{ts,tsx}"],
      output: "locales/{{language}}.json",
      defaultNS: false,
      keySeparator: false,
      nsSeparator: false,
      functions: ["t", "*.t", "msg"],
      useTranslationNames: ["useTranslation", "useT", ...hooks],
      primaryLanguage: "en",
      removeUnusedKeys: true,
      extractFromComments: false,
      outputFormat: "json",
    },
  });
}
