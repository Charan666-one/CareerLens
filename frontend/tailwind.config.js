export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        ink: "rgb(var(--ink-rgb) / <alpha-value>)",
        "ink-raised": "var(--ink-raised)",
        "ink-line": "var(--ink-line)",
        "ink-text": "var(--ink-text)",
        "ink-text-dim": "var(--ink-text-dim)",
        "ink-active": "var(--ink-active)",
        "ink-active-text": "var(--ink-active-text)",

        band: "rgb(var(--band-rgb) / <alpha-value>)",
        "band-line": "var(--band-line)",
        "band-text": "var(--band-text)",
        "band-text-dim": "var(--band-text-dim)",
        "band-accent": "rgb(var(--band-accent-rgb) / <alpha-value>)",
        "band-accent-ink": "var(--band-accent-ink)",

        footer: "rgb(var(--footer-rgb) / <alpha-value>)",
        "footer-text": "var(--footer-text)",

        stone: "var(--stone)",
        "stone-raised": "var(--stone-raised)",
        "stone-line": "var(--stone-line)",
        text: "var(--text)",
        "text-dim": "var(--text-dim)",

        cream: "rgb(var(--cream-rgb) / <alpha-value>)",
        amber: "rgb(var(--amber-rgb) / <alpha-value>)",
        orange: "rgb(var(--orange-rgb) / <alpha-value>)",
        brown: "rgb(var(--brown-rgb) / <alpha-value>)",

        brass: "rgb(var(--brass-rgb) / <alpha-value>)",
        "brass-strong": "var(--brass-strong)",
        good: "rgb(var(--good-rgb) / <alpha-value>)",
        warn: "rgb(var(--warn-rgb) / <alpha-value>)",
      },
      fontFamily: {
        // Headings. A pixel face, so it wants tracking and never a
        // small size — see the `h-*` utilities in index.css.
        // Quoted deliberately: Tailwind emits family names verbatim,
        // and an unquoted multi-word family is fragile — a previous
        // face here was `Jersey 15`, which is invalid unquoted because
        // `15` cannot begin an identifier, and the whole declaration
        // was silently dropped.
        // Weight and tracking are applied in index.css, not here:
        // Tailwind's fontFamily options emit only font-feature-settings
        // and font-variation-settings, so a `fontWeight` passed here is
        // silently dropped.
        display: ['"Arimo"', '"Helvetica Neue"', "Arial", "sans-serif"],
        // Prose and anything long enough to read as a sentence.
        serif: ['"Playfair Display"', '"Iowan Old Style"', "Palatino", "Georgia", "serif"],
        // Small interface chrome: labels, buttons, figures. Neither of
        // the two display faces stays legible at 12-13px, and that is
        // where most of an interface actually lives.
        body: ["Inter", '"Helvetica Neue"', "Helvetica", "Arial", "sans-serif"],
        mono: ["ui-monospace", '"SF Mono"', "Menlo", "Consolas", "monospace"],
      },
      borderRadius: {
        DEFAULT: "3px",
      },
    },
  },
  plugins: [],
}
