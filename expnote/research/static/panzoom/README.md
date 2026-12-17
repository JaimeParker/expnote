# Vendored: @panzoom/panzoom 4.6.2

- Source: https://registry.npmjs.org/@panzoom/panzoom/-/panzoom-4.6.2.tgz
- Integrity (registry `dist.integrity`, verified against the downloaded tarball):
  `sha512-Zn3B5/hwa6eYIPRSKX0xf2clv8nviTX8AnAU5kU/EugiTDhG41ya2wlBqYrZJYCWQROr/5XkWObZhIkepi89qw==`
- File: `package/dist/panzoom.es.js`, copied unmodified (ESM build, MIT, see `LICENSE`).
- Audited: no `eval`, `new Function`, injected `<style>`, `cssText` or `setAttribute('style')`;
  it writes `style.transform`/`cursor`/`touch-action` through the CSSOM only, which the
  `default-src 'self'` CSP allows.
- Loaded lazily by `static/diagram-canvas.js` (`/research/panzoom/panzoom.es.js`) the first
  time a rendered diagram is mounted; pages without a diagram never fetch it.
