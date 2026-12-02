/** Colours are CSS variables defined in src/index.css (light and dark palettes). */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        bg: "var(--bg)", paper: "var(--paper)", ink: "var(--ink)", muted: "var(--muted)", line: "var(--line)",
        accent: "var(--accent)", accent2: "var(--accent2)", wash: "var(--wash)",
      },
      fontFamily: {
        sans: ['"Inter Variable"', "Inter", "system-ui", "sans-serif"],
        serif: ['"Source Serif 4 Variable"', '"Source Serif 4"', "Georgia", "serif"],
        mono: ['"IBM Plex Mono"', "ui-monospace", "Menlo", "monospace"],
      },
      borderRadius: { DEFAULT: "2px", md: "3px", lg: "4px" },
    },
  },
  plugins: [],
};
