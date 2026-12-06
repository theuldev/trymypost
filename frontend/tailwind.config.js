import defaultColors from 'tailwindcss/colors.js'

// Linear's status hues. Light tints mix them into white; dark tints into the panel color,
// so callouts and badges read as quiet washes with a hairline instead of solid blocks.
const mix = (from, to, amount) => from.map((value, i) => Math.round(value + (to[i] - value) * amount))
const hex = (rgb) => `#${rgb.map((value) => value.toString(16).padStart(2, '0')).join('')}`
const WHITE = [255, 255, 255]
const PANEL = [19, 20, 21]
function statusScale(rgb, base) {
  return {
    ...base,
    50: hex(mix(WHITE, rgb, 0.05)),
    100: hex(mix(WHITE, rgb, 0.1)),
    200: hex(mix(WHITE, rgb, 0.22)),
    300: hex(mix(WHITE, rgb, 0.4)),
    500: hex(rgb),
    700: hex(mix(PANEL, rgb, 0.32)),
    800: hex(mix(PANEL, rgb, 0.18)),
    900: hex(mix(PANEL, rgb, 0.11)),
    950: hex(mix(PANEL, rgb, 0.07)),
  }
}

/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  darkMode: 'class',
  theme: {
    extend: {
      colors: {
        red: statusScale([235, 87, 87], defaultColors.red),
        amber: statusScale([240, 191, 0], defaultColors.amber),
        emerald: statusScale([39, 166, 68], defaultColors.emerald),
        blue: statusScale([78, 167, 252], defaultColors.blue),
        app: 'rgb(var(--app-background) / <alpha-value>)',
        sidebar: 'rgb(var(--sidebar-background) / <alpha-value>)',
        route: 'rgb(var(--route-background) / <alpha-value>)',
        elevated: 'rgb(var(--surface-elevated) / <alpha-value>)',
        'surface-hover': 'rgb(var(--surface-hover) / <alpha-value>)',
        selected: 'rgb(var(--surface-selected) / <alpha-value>)',
        pressed: 'rgb(var(--surface-pressed) / <alpha-value>)',
        'border-subtle': 'rgb(var(--border-color) / <alpha-value>)',
        'border-hover': 'rgb(var(--border-hover) / <alpha-value>)',
        'ink-primary': 'rgb(var(--text-primary) / <alpha-value>)',
        'ink-label': 'rgb(var(--text-label) / <alpha-value>)',
        'ink-secondary': 'rgb(var(--text-secondary) / <alpha-value>)',
        'ink-muted': 'rgb(var(--text-muted) / <alpha-value>)',
        'ink-disabled': 'rgb(var(--text-disabled) / <alpha-value>)',
        primary: {
          50: 'rgb(var(--primary-50) / <alpha-value>)',
          100: 'rgb(var(--primary-100) / <alpha-value>)',
          200: 'rgb(var(--primary-200) / <alpha-value>)',
          300: 'rgb(var(--primary-300) / <alpha-value>)',
          400: 'rgb(var(--primary-400) / <alpha-value>)',
          500: 'rgb(var(--primary-500) / <alpha-value>)',
          600: 'rgb(var(--primary-600) / <alpha-value>)',
          700: 'rgb(var(--primary-700) / <alpha-value>)',
          800: 'rgb(var(--primary-800) / <alpha-value>)',
          900: 'rgb(var(--primary-900) / <alpha-value>)',
          950: 'rgb(var(--primary-950) / <alpha-value>)',
        },
        surface: {
          50: 'rgb(var(--surface-50) / <alpha-value>)',
          100: 'rgb(var(--surface-100) / <alpha-value>)',
          200: 'rgb(var(--surface-200) / <alpha-value>)',
          300: 'rgb(var(--surface-300) / <alpha-value>)',
          400: 'rgb(var(--surface-400) / <alpha-value>)',
          500: 'rgb(var(--surface-500) / <alpha-value>)',
          600: 'rgb(var(--surface-600) / <alpha-value>)',
          700: 'rgb(var(--surface-700) / <alpha-value>)',
          800: 'rgb(var(--surface-800) / <alpha-value>)',
          900: 'rgb(var(--surface-900) / <alpha-value>)',
          950: 'rgb(var(--surface-950) / <alpha-value>)',
        },
      },
      fontFamily: {
        sans: ['var(--font-sans)'],
        mono: ['var(--font-mono)'],
      },
      // Linear's scale: 12px labels, 13px body, 14px reading text, 16-24px titles.
      fontSize: {
        '2xs': ['11px', '14px'],
        xs: ['12px', '16px'],
        sm: ['13px', '19.5px'],
        base: ['14px', '21px'],
        lg: ['16px', '24px'],
        xl: ['18px', '26px'],
        '2xl': ['20px', '28px'],
        '3xl': ['24px', '32px'],
      },
      fontWeight: {
        normal: 'var(--font-weight-body)',
        medium: 'var(--font-weight-medium)',
        semibold: 'var(--font-weight-semibold)',
        bold: 'var(--font-weight-bold)',
      },
      boxShadow: {
        sm: 'var(--shadow-sm)',
        md: 'var(--shadow-md)',
        lg: 'var(--shadow-lg)',
        card: 'var(--shadow-sm)',
        'card-hover': 'var(--shadow-md)',
      },
      borderRadius: {
        sm: '4px',
        md: '6px',
        lg: '8px',
        xl: '9px',
        '2xl': '12px',
      },
    },
  },
  plugins: [],
}
