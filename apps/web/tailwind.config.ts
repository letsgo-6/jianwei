import type { Config } from 'tailwindcss';
import designTokensPreset from '../../packages/design-tokens/tailwind.preset';

const config: Config = {
  presets: [designTokensPreset as Config],
  content: [
    './app/**/*.{js,ts,jsx,tsx,mdx}',
    './components/**/*.{js,ts,jsx,tsx,mdx}',
  ],
  theme: {
    extend: {},
  },
  plugins: [],
};

export default config;
