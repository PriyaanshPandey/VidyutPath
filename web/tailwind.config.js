/** @type {import('tailwindcss').Config} */
export default {
  darkMode: "class",
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      opacity: {
        98: "0.98",
      },
      colors: {
        canvas: "rgb(var(--ux-surface-rgb) / <alpha-value>)",
        graphite: "rgb(var(--ux-bg-rgb) / <alpha-value>)",
        rail: "rgb(var(--ux-panel-rgb) / <alpha-value>)",
        subpanel: "rgb(var(--ux-subpanel-rgb) / <alpha-value>)",
        charcoal: "rgb(var(--ux-elevated-rgb) / <alpha-value>)",
        "soft-charcoal": "rgb(var(--ux-hover-rgb) / <alpha-value>)",
        "slate-graphite": "rgb(var(--ux-slate-rgb) / <alpha-value>)",
        champagne: "rgb(var(--ux-accent-rgb) / <alpha-value>)",
        "gold-text": "rgb(var(--ux-accent-text-rgb) / <alpha-value>)",
        ivory: "rgb(var(--ux-text-rgb) / <alpha-value>)",
        "ivory-soft": "rgb(var(--ux-text-soft-rgb) / <alpha-value>)",
        stone: "rgb(var(--ux-muted-rgb) / <alpha-value>)",
        ash: "rgb(var(--ux-border-rgb) / <alpha-value>)",
        sage: "rgb(var(--ux-success-rgb) / <alpha-value>)",
        "muted-amber": "rgb(var(--ux-warning-rgb) / <alpha-value>)",
        "dusty-coral": "rgb(var(--ux-error-rgb) / <alpha-value>)",
        "tint-gold": "rgb(var(--ux-tint-gold-rgb) / <alpha-value>)",
        "tint-sage": "rgb(var(--ux-tint-sage-rgb) / <alpha-value>)",
        "tint-amber": "rgb(var(--ux-tint-amber-rgb) / <alpha-value>)",
        "tint-coral": "rgb(var(--ux-tint-coral-rgb) / <alpha-value>)",
      },
    },
  },
  plugins: [],
};
