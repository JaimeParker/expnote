// Base class for run components (contract 9.3), layer 2 of the toolbox: static helpers
// (ui.js, table.js, ...) -> this base -> concrete components. A concrete component either
// extends RunComponent (stateful, one instance per mounted section) or is a plain definition
// object (9.2); `defineComponent` turns the former into the latter, so the registry only ever
// sees one shape. No imports: this module is pure and loads in any test.
export class RunComponent {
  static id = "";
  static version = 1;
  static accepts = {};
  static needs = [];

  constructor(ctx) { this.ctx = ctx; }

  // Fill `el`, an empty <div class="section-body"> this component owns. Override.
  render(el) {} // eslint-disable-line no-unused-vars

  // The page replaced the (frozen) ctx: after a save or a language change. Default:
  // remember it. Override to redraw.
  update(ctx) { this.ctx = ctx; }

  // The layout changed width: measure again.
  refit() {}

  // The section is going away: stop timers, observers and requests.
  destroy() {}
}

const isClass = (value) => typeof value === "function" && value.prototype instanceof RunComponent;

// Normalise a class (or a plain definition) into the plain definition object of 9.2.
// A plain definition is returned as it is (same identity), so `registry.get(id) === def`.
export function defineComponent(classOrDef) {
  if (!isClass(classOrDef)) return classOrDef;
  const Cls = classOrDef;
  return {
    id: Cls.id,
    version: Cls.version,
    accepts: Cls.accepts,
    needs: Cls.needs,
    render(el, ctx) {
      const instance = new Cls(ctx);
      const out = instance.render(el);
      const handle = {
        update: (next) => instance.update(next),
        refit: () => instance.refit(),
        destroy: () => instance.destroy(),
      };
      // `render` may be async: the handle is returned once it settles.
      return out && typeof out.then === "function" ? out.then(() => handle) : handle;
    },
  };
}
