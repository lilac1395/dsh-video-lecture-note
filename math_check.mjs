import katex from 'katex';
import { readFileSync } from 'node:fs';

// One renderer process for the whole note; nothing is fetched or executed from TeX.
const formulas = JSON.parse(readFileSync(0, 'utf8'));
const errors = [];
for (const formula of formulas) {
  try {
    katex.renderToString(formula.tex, {
      displayMode: formula.display, throwOnError: true, trust: false,
      strict: 'ignore', maxExpand: 1000, maxSize: 20,
    });
  } catch (error) {
    errors.push(`第 ${formula.line} 行公式无法渲染：${error.message}`);
  }
}
process.stdout.write(JSON.stringify({ errors }));
