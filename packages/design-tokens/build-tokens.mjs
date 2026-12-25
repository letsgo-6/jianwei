import { existsSync, readFileSync, writeFileSync } from 'node:fs';

function writePreservingEol(filePath, content) {
  let eol = '\n';
  if (existsSync(filePath)) {
    const existing = readFileSync(filePath, 'utf-8');
    if (existing.includes('\r\n')) eol = '\r\n';
  }
  const normalized = content.replace(/\r?\n/g, eol);
  writeFileSync(filePath, normalized, 'utf-8');
}
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = dirname(fileURLToPath(import.meta.url));
const tokensPath = resolve(__dirname, 'tokens.json');
const tokens = JSON.parse(readFileSync(tokensPath, 'utf-8'));

const val = (entry) => (typeof entry === 'object' && entry !== null ? entry.value : entry);
const note = (entry) => (typeof entry === 'object' && entry !== null ? entry.note : undefined);

// 1. 生成 tokens.css（所有 CSS 变量落入 :root，preset 统一引用 var(--...)）
const cssLines = [
  '/* 由 packages/design-tokens/build-tokens.mjs 自动生成，请勿手工修改 */',
  ':root {',
];

const emitCssGroup = (groupObj, indent = '  ') => {
  for (const [k, raw] of Object.entries(groupObj)) {
    const comment = note(raw);
    if (comment) {
      cssLines.push(`${indent}/* ${comment} */`);
    }
    cssLines.push(`${indent}${k}: ${val(raw)};`);
  }
};

for (const [groupName, groupContent] of Object.entries(tokens)) {
  cssLines.push(`  /* ── ${groupName} ── */`);
  if (groupName === 'color') {
    for (const [subName, subObj] of Object.entries(groupContent)) {
      cssLines.push(`  /* color.${subName} */`);
      emitCssGroup(subObj);
    }
  } else {
    emitCssGroup(groupContent);
  }
}

cssLines.push('}');
cssLines.push('');
cssLines.push('.tabular-nums {');
cssLines.push('  font-variant-numeric: tabular-nums;');
cssLines.push('  font-feature-settings: "tnum" 1, "lnum" 1;');
cssLines.push('}');
cssLines.push('');

writePreservingEol(resolve(__dirname, 'tokens.css'), cssLines.join('\n'));

// 2. 生成 tailwind.preset.ts（严格遵循 04_设计规格_见微.md §2.6 映射规则）
const colors = {};
for (const subObj of Object.values(tokens.color)) {
  for (const [k, raw] of Object.entries(subObj)) {
    const name = k.replace(/^--color-/, '');
    colors[name] = { value: `var(${k})`, note: note(raw) };
  }
}

const fontFamily = {};
const fontSize = {};
const fontWeight = {};
const letterSpacing = {};

for (const [k, raw] of Object.entries(tokens.typography)) {
  const v = val(raw);
  const n = note(raw);
  if (k.startsWith('--font-')) {
    fontFamily[k.replace(/^--font-/, '')] = { value: `var(${k})`, note: n };
  } else if (k.startsWith('--text-')) {
    const [size, lineHeight] = v.split('/').map((s) => s.trim());
    fontSize[k.replace(/^--text-/, '')] = { value: [size, { lineHeight }], note: n };
  } else if (k.startsWith('--weight-')) {
    fontWeight[k.replace(/^--weight-/, '')] = { value: `var(${k})`, note: n };
  } else if (k.startsWith('--tracking-')) {
    letterSpacing[k.replace(/^--tracking-/, '')] = { value: `var(${k})`, note: n };
  }
}

const spacing = {};
for (const k of Object.keys(tokens.spacing)) {
  spacing[k.replace(/^--space-/, '')] = { value: `var(${k})` };
}

const borderRadius = {};
for (const [k, raw] of Object.entries(tokens.radius)) {
  borderRadius[k.replace(/^--radius-/, '')] = { value: `var(${k})`, note: note(raw) };
}

const boxShadow = {};
for (const [k, raw] of Object.entries(tokens.shadow)) {
  boxShadow[k.replace(/^--shadow-/, '')] = { value: `var(${k})`, note: note(raw) };
}

const transitionDuration = {};
const transitionTimingFunction = {};
for (const [k, raw] of Object.entries(tokens.motion)) {
  if (k.startsWith('--duration-')) {
    transitionDuration[k.replace(/^--duration-/, '')] = { value: `var(${k})`, note: note(raw) };
  } else if (k.startsWith('--ease-')) {
    transitionTimingFunction[k.replace(/^--ease-/, '')] = { value: `var(${k})`, note: note(raw) };
  }
}

const zIndex = {};
for (const k of Object.keys(tokens.zIndex)) {
  zIndex[k.replace(/^--z-/, '')] = { value: `var(${k})` };
}

const width = {};
const maxWidth = {};
const height = {};
const layoutSpacing = {};

for (const k of Object.keys(tokens.layout)) {
  const name = k.replace(/^--/, '');
  if (name === 'sidebar-w' || name === 'sidebar-w-collapsed' || name === 'rail-w') {
    width[name] = { value: `var(${k})` };
  } else if (name === 'content-max' || name === 'reading-col') {
    maxWidth[name] = { value: `var(${k})` };
  } else if (name.endsWith('-h') || name.startsWith('row-')) {
    height[name] = { value: `var(${k})` };
  } else if (name === 'gutter') {
    layoutSpacing[name] = { value: `var(${k})` };
  }
}

const formatSection = (obj, indent = '      ') => {
  const out = [];
  for (const [key, item] of Object.entries(obj)) {
    if (item.note) {
      out.push(`${indent}// ${item.note}`);
    }
    const serialized = typeof item.value === 'string'
      ? JSON.stringify(item.value)
      : JSON.stringify(item.value);
    out.push(`${indent}${JSON.stringify(key)}: ${serialized},`);
  }
  return out.join('\n');
};

const tsContent = `// 由 packages/design-tokens/build-tokens.mjs 自动生成，请勿手工修改
import type { Config } from 'tailwindcss';

const preset: Partial<Config> = {
  theme: {
    extend: {
      colors: {
${formatSection(colors, '        ')}
      },
      fontFamily: {
${formatSection(fontFamily, '        ')}
      },
      fontSize: {
${formatSection(fontSize, '        ')}
      },
      fontWeight: {
${formatSection(fontWeight, '        ')}
      },
      letterSpacing: {
${formatSection(letterSpacing, '        ')}
      },
      spacing: {
${formatSection({ ...spacing, ...layoutSpacing }, '        ')}
      },
      width: {
${formatSection(width, '        ')}
      },
      maxWidth: {
${formatSection(maxWidth, '        ')}
      },
      height: {
${formatSection(height, '        ')}
      },
      borderRadius: {
${formatSection(borderRadius, '        ')}
      },
      boxShadow: {
${formatSection(boxShadow, '        ')}
      },
      transitionDuration: {
${formatSection(transitionDuration, '        ')}
      },
      transitionTimingFunction: {
${formatSection(transitionTimingFunction, '        ')}
      },
      zIndex: {
${formatSection(zIndex, '        ')}
      },
    },
  },
};

export default preset;
`;

writePreservingEol(resolve(__dirname, 'tailwind.preset.ts'), tsContent);
console.log('Generated tokens.css and tailwind.preset.ts');
