/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        bg: "#0A0C0F",
        panel: "#111419",
        raised: "#161A20",
        line: "#22272F",
        "line-strong": "#2E3540",
        ink: "#E7EAEF",
        muted: "#8C95A3",
        dim: "#5C6573",
        accent: { DEFAULT: "#5B93FF", soft: "#5B93FF22" },
        good: "#3DD68C",
        warn: "#F5B94A",
        bad: "#F0616D",
      },
      fontFamily: {
        sans: ["Inter", "system-ui", "sans-serif"],
        mono: ["JetBrains Mono", "ui-monospace", "monospace"],
      },
      fontSize: { "2xs": ["10.5px", "14px"] },
      boxShadow: { pop: "0 8px 30px rgba(0,0,0,.45)" },
    },
  },
  plugins: [],
};
