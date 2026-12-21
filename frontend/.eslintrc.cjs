/* ESLint 8 configuration for the EduNotes frontend (Vite + React 18, new JSX transform). */
module.exports = {
  root: true,
  env: { browser: true, es2022: true, node: false },
  parserOptions: { ecmaVersion: 'latest', sourceType: 'module', ecmaFeatures: { jsx: true } },
  settings: { react: { version: '18.3' } },
  plugins: ['react', 'react-hooks'],
  extends: ['eslint:recommended', 'plugin:react/recommended', 'plugin:react/jsx-runtime', 'plugin:react-hooks/recommended'],
  ignorePatterns: ['dist', 'node_modules', '*.cjs', 'vite.config.js', 'tailwind.config.js', 'postcss.config.js'],
  rules: {
    // Props are documented by usage; adding PropTypes everywhere would be churn, not safety.
    'react/prop-types': 'off',
    'react/no-unescaped-entities': 'off',
    'no-unused-vars': ['error', { varsIgnorePattern: '^_', argsIgnorePattern: '^_', ignoreRestSiblings: true }],
  },
}
