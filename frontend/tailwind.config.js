/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        ink: {
          950: '#07090d',
          900: '#0c0f15',
          850: '#11151d',
          800: '#161b25',
          700: '#222a37',
          600: '#334052',
          400: '#8592a6',
          300: '#a9b4c4',
          100: '#e6ebf2',
        },
        brand: { 400: '#5eead4', 500: '#2dd4bf', 600: '#14b8a6' },
      },
      fontFamily: {
        sans: ['Inter', 'ui-sans-serif', 'system-ui', 'Segoe UI', 'Roboto', 'sans-serif'],
        mono: ['JetBrains Mono', 'ui-monospace', 'SFMono-Regular', 'Consolas', 'monospace'],
      },
    },
  },
  plugins: [],
};
