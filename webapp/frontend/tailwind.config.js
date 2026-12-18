/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      colors: {
        dof: {
          crimson: '#C82829',
          'crimson-dark': '#A61E1F',
          navy: '#1B2E59',
          'navy-dark': '#111F3D',
          canvas: '#F5F6F8',
          border: '#E2E8F0',
        },
      },
    },
  },
  plugins: [],
};
