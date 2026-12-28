/** @type {import('tailwindcss').Config} */
module.exports = {
  darkMode: 'class',
  content: [
    "./index.html",
    "./static/**/*.html",
    "./static/js/**/*.js",
    "./routers/**/*.py",
    "./dependencies.py"
  ],
  theme: {
    extend: {}
  },
  plugins: []
};