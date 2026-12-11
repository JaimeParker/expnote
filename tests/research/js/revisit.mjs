// Unit checks for the visibilitychange refresh (static/revisit.js); prints a JSON report.
import { REVISIT_MIN_INTERVAL_MS, createRevisitRefresh, hasWorkInProgress } from "../../../expnote/research/static/revisit.js";

const checks = [];
const check = (name, ok) => checks.push({ name, ok: Boolean(ok) });

const field = (tagName, value, defaultValue) => ({ tagName, type: "text", value, defaultValue });
function page({ fields = [], confirmOpen = false } = {}) {
  return {
    querySelector: (sel) => (confirmOpen && sel.includes(".confirm-panel") ? {} : null),
    querySelectorAll: () => fields,
  };
}
// The document around `scope`: open dialogs, the body-anchored annotation composer,
// pending writes (aria-busy), the Settings panel, and the live text selection all
// live here, outside the page scope.
function doc({
  dialogOpen = false,
  composerHidden = null,
  pending = false,
  settingsOpen = false,
  selection = "",
} = {}) {
  return {
    visibilityState: "visible",
    getSelection: () => ({ toString: () => selection }),
    querySelector: (sel) => {
      if (sel === "dialog[open]") return dialogOpen ? {} : null;
      if (sel === ".annotation-composer") return composerHidden === null ? null : { hidden: composerHidden };
      if (sel === "[aria-busy='true']") return pending ? {} : null;
      if (sel === "#settingsPanel") return settingsOpen ? { hidden: false } : { hidden: true };
      return null;
    },
    querySelectorAll: () => [],
  };
}
function setup(scope, docOpts) {
  const clock = { t: 100000 };
  const calls = { n: 0 };
  const d = doc(docOpts);
  const onChange = createRevisitRefresh({ doc: d, scope, refresh: () => calls.n++, now: () => clock.t });
  return { clock, calls, doc: d, onChange };
}

{
  const s = setup(page({ fields: [field("INPUT", "", "")] }));
  s.onChange();
  check("refreshes when visible and clean", s.calls.n === 1);
}
{
  const s = setup(page());
  s.doc.visibilityState = "hidden";
  s.onChange();
  check("no refresh while hidden", s.calls.n === 0);
}
{
  const s = setup(page({ fields: [field("INPUT", "ok", "")] }));
  s.onChange();
  check("skipped when an input is dirty", s.calls.n === 0);
}
{
  const s = setup(page({ fields: [field("TEXTAREA", "draft", "")] }));
  s.onChange();
  check("skipped when a textarea is dirty", s.calls.n === 0);
}
{
  const select = { tagName: "SELECT", options: [{ selected: true, defaultSelected: false }] };
  const s = setup(page({ fields: [select] }));
  s.onChange();
  check("skipped when a select changed", s.calls.n === 0);
}
{
  const box = { tagName: "INPUT", type: "checkbox", checked: true, defaultChecked: false };
  const s = setup(page({ fields: [box] }));
  s.onChange();
  check("skipped when a checkbox changed", s.calls.n === 0);
}
{
  const s = setup(page({ confirmOpen: true }));
  s.onChange();
  check("skipped when a confirm is open", s.calls.n === 0);
}
{
  const s = setup(page());
  s.onChange();
  s.clock.t += REVISIT_MIN_INTERVAL_MS - 1;
  s.onChange();
  check("throttled inside the interval", s.calls.n === 1);
  s.clock.t += 1;
  s.onChange();
  check("refreshes again after the interval", s.calls.n === 2);
}
{
  const dirty = [field("INPUT", "x", "")];
  const s = setup(page({ fields: dirty }));
  s.onChange();
  dirty[0].value = "";
  s.onChange();
  check("a skipped refresh does not start the throttle", s.calls.n === 1);
}
{
  const s = setup(page(), { dialogOpen: true });
  s.onChange();
  check("skipped when a dialog is open", s.calls.n === 0);
}
{
  const s = setup(page(), { composerHidden: false });
  s.onChange();
  check("skipped when the annotation composer is open", s.calls.n === 0);
}
{
  const s = setup(page(), { composerHidden: true });
  s.onChange();
  check("refreshes when the annotation composer is hidden", s.calls.n === 1);
}
{
  const s = setup(page(), { settingsOpen: true });
  s.onChange();
  check("skipped when the Settings panel is open", s.calls.n === 0);
}
{
  // The language live-switch re-renders only the page scope, so an open Settings
  // panel (where the language can be changed) does not hold it back; page work does.
  const d = doc({ settingsOpen: true });
  check("an open Settings panel counts as work by default", hasWorkInProgress(page(), d) === true);
  check("{settings: false} ignores the open Settings panel", hasWorkInProgress(page(), d, { settings: false }) === false);
  check("{settings: false} still sees a dirty page field",
    hasWorkInProgress(page({ fields: [field("INPUT", "ok", "")] }), d, { settings: false }) === true);
  check("{settings: false} still sees a pending write",
    hasWorkInProgress(page(), doc({ settingsOpen: true, pending: true }), { settings: false }) === true);
}
{
  const s = setup(page(), { pending: true });
  s.onChange();
  check("skipped while a write is pending", s.calls.n === 0);
}
{
  const s = setup(page(), { selection: "selected text" });
  s.onChange();
  check("skipped when text is selected", s.calls.n === 0);
}
console.log(JSON.stringify({ checks }));
