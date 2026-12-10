import js from '@eslint/js';
import globals from 'globals';
import reactHooks from 'eslint-plugin-react-hooks';
import tseslint from 'typescript-eslint';
import prettierConfig from 'eslint-config-prettier';

export default tseslint.config(
  { ignores: ['dist', 'node_modules'] },
  {
    extends: [js.configs.recommended, ...tseslint.configs.recommended, prettierConfig],
    files: ['**/*.{ts,tsx}'],
    languageOptions: {
      ecmaVersion: 2022,
      globals: globals.browser,
    },
    plugins: {
      'react-hooks': reactHooks,
    },
    rules: {
      ...reactHooks.configs.recommended.rules,
    },
  },
  // Motion rules (DESIGN_DIRECTION §6): animation libraries are reachable only through
  // src/motion, so every animation goes through the token-driven, reduced-motion-aware layer.
  // Showcase fixtures (src/dev/fixtures) may only be imported by /dev pages: app code never
  // renders sample data. Tests may use the typed fixtures as API responses (MSW); production
  // bundles are still checked for fixture strings by scripts/check-dist.mjs.
  {
    files: ['src/**/*.{ts,tsx}'],
    ignores: ['src/motion/**', 'src/dev/**', 'src/**/*.test.{ts,tsx}', 'src/test/**'],
    rules: {
      'no-restricted-imports': [
        'error',
        {
          paths: [
            { name: 'motion', message: 'Import animation helpers from src/motion instead.' },
            { name: 'motion/react', message: 'Import animation helpers from src/motion instead.' },
            { name: 'framer-motion', message: 'Import animation helpers from src/motion instead.' },
            {
              name: '@number-flow/react',
              message: 'Use AnimatedNumber/AnimatedMoney from src/motion.',
            },
          ],
          patterns: [
            {
              regex: '(^|/)dev/fixtures(/|$)',
              message: 'Fixtures are for /dev pages only; app code must render live API data.',
            },
          ],
        },
      ],
    },
  },
);
