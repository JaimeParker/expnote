// Test double for C/D's `annotation-activity.js` (annotation_workflow.mjs).
// It records the arguments of every mount so the contract can be asserted
// without the real module being in the tree.
export function mountAnnotationActivity(args) {
  globalThis.__activityCalls.push(args);
}
