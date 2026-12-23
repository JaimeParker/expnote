import { register } from "node:module";
register("./loader.mjs", import.meta.url);

// A page script is done when its last top-level await settles. UI timers of
// several seconds (a toast's 12 s dismissal) would otherwise keep node alive
// after that, so they do not hold the process open. A script that awaits one
// at top level still fails: node exits 13 on an unsettled top-level await.
const LONG_MS = 5000;
for (const name of ["setTimeout", "setInterval"]) {
  const original = globalThis[name];
  globalThis[name] = function (callback, delay, ...rest) {
    const timer = original.call(this, callback, delay, ...rest);
    if (Number(delay) >= LONG_MS) timer?.unref?.();
    return timer;
  };
}
