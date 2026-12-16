# KaTeX (vendored)

- Version: 0.19.0
- Source: npm `katex@0.19.0` (https://www.npmjs.com/package/katex)
- Files: `katex.mjs` (ES module build), `katex.min.css`, `fonts/*.woff2`, `LICENSE` (MIT)

Update with (from an empty scratch dir):

```
npm init -y && npm install katex@<VERSION> && cp node_modules/katex/dist/katex.mjs node_modules/katex/dist/katex.min.css node_modules/katex/LICENSE <this-dir>/ && cp node_modules/katex/dist/fonts/*.woff2 <this-dir>/fonts/
```

Local change: `katex.min.css` is wrapped in `@layer base{ ... }` so the app's layered
(`@layer cockpit`/user) rules outrank it. Re-apply the wrapper after updating.
