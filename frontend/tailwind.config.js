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
        "ink-accent": "rgb(var(--ink-accent-rgb) / <alpha-value>)",
        "ink-accent-ink": "var(--ink-accent-ink)",

        stone: "var(--stone)",
        "stone-raised": "var(--stone-raised)",
        "stone-line": "var(--stone-line)",
        text: "var(--text)",
        "text-dim": "var(--text-dim)",

        teal: "rgb(var(--teal-rgb) / <alpha-value>)",
        "teal-deep": "rgb(var(--teal-deep-rgb) / <alpha-value>)",
        navy: "rgb(var(--navy-rgb) / <alpha-value>)",

        brass: "rgb(var(--brass-rgb) / <alpha-value>)",
        "brass-strong": "var(--brass-strong)",
        good: "rgb(var(--good-rgb) / <alpha-value>)",
        warn: "rgb(var(--warn-rgb) / <alpha-value>)",
      },
      fontFamily: {
        // Headings. A pixel face, so it wants tracking and never a
        // small size — see the `h-*` utilities in index.css.
        // Quoted deliberately. Tailwind emits family names verbatim, and
        // `Jersey 15` unquoted is invalid CSS — `15` cannot begin an
        // identifier — so the whole declaration was being dropped and
        // every `font-display` heading silently fell back to the body
        // face. The nested quotes survive into the output.
        display: ['"Jersey 15"', '"Courier New"', "monospace"],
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
