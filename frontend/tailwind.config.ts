import type { Config } from "tailwindcss";

const config: Config = {
  content: [
    "./app/**/*.{js,ts,jsx,tsx,mdx}",
    "./components/**/*.{js,ts,jsx,tsx,mdx}",
    "./lib/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  theme: {
    extend: {
      colors: {
        navy: {
          DEFAULT: "#12263F",
          hover: "#1A3557",
          deep: "#0B1A2E",
        },
        beige: {
          DEFAULT: "#F5EFE4",
          subtle: "#EFE7D8",
        },
        paper: {
          DEFAULT: "#FBF8F2",
          white: "#FFFFFF",
        },
        sand: {
          DEFAULT: "#E4DAC8",
          strong: "#D4C6AE",
        },
        gold: {
          DEFAULT: "#C9A24B",
          hover: "#B38C37",
          ink: "#84631B",
        },
        ink: {
          DEFAULT: "#1F2A37",
          muted: "#5B6675",
        },
        status: {
          success: "#2F7D5B",
          "success-bg": "#EAF4EF",
          warning: "#C98A1B",
          "warning-ink": "#8C5C08",
          "warning-bg": "#FDF5E6",
          risk: "#B4402F",
          "risk-bg": "#FBECE9",
        },
      },
      fontFamily: {
        heading: ["var(--font-heading)", "system-ui", "-apple-system", "sans-serif"],
        sans: ["var(--font-sans)", "system-ui", "-apple-system", "sans-serif"],
        mono: ["var(--font-mono)", "ui-monospace", "SFMono-Regular", "monospace"],
      },
      fontSize: {
        "scale-12": ["0.75rem", { lineHeight: "1.4" }],
        "scale-14": ["0.875rem", { lineHeight: "1.5" }],
        "scale-16": ["1rem", { lineHeight: "1.6" }],
        "scale-18": ["1.125rem", { lineHeight: "1.55" }],
        "scale-24": ["1.5rem", { lineHeight: "1.28" }],
        "scale-32": ["2rem", { lineHeight: "1.18" }],
        "scale-48": ["3rem", { lineHeight: "1.1" }],
        "scale-64": ["4rem", { lineHeight: "1.05" }],
      },
      borderRadius: {
        card: "12px",
        control: "8px",
      },
      boxShadow: {
        soft: "0 1px 2px rgba(18, 38, 63, 0.05)",
        card: "0 8px 24px rgba(18, 38, 63, 0.07)",
        elevated: "0 16px 40px rgba(11, 26, 46, 0.10)",
      },
      maxWidth: {
        site: "1200px",
      },
    },
  },
  plugins: [],
};

export default config;
