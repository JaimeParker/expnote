// Simulate both an installed activity module and an older static export.
let absent = false;
export function initialize(data) { absent = Boolean(data?.absent); }
const SPECIFIER = '/research/annotation-activity.js';
const STUB_URL = new URL('./annotation-activity.stub.mjs', import.meta.url).href;

export async function resolve(specifier, context, nextResolve) {
  if (specifier === SPECIFIER && absent) throw new Error('Activity module absent');
  if (specifier === SPECIFIER) return { url: STUB_URL, shortCircuit: true };
  return nextResolve(specifier);
}
