// ES module manifest for the whole app (Research and Runs share one shell).
// Imports the shared classic runtime and every domain catalog once, via
// /research/... specifiers so both the live server, Node test loader, and
// export_demo_app.py rewrite work cleanly with zero build step.
import "/research/i18n.js";

import "/research/i18n-common-en.js";
import "/research/i18n-common-zh.js";
import "/research/i18n-common-mixed.js";

import "/research/i18n-core-en.js";
import "/research/i18n-core-zh.js";
import "/research/i18n-core-mixed.js";

import "/research/i18n-methodology-en.js";
import "/research/i18n-methodology-zh.js";
import "/research/i18n-methodology-mixed.js";

import "/research/i18n-discussions-en.js";
import "/research/i18n-discussions-zh.js";
import "/research/i18n-discussions-mixed.js";

import "/research/i18n-runs-en.js";
import "/research/i18n-runs-zh.js";
import "/research/i18n-runs-mixed.js";

const i18n = globalThis.ExpnoteI18n;

export const {
  STORAGE_KEY,
  LANGUAGES,
  register,
  init,
  getLang,
  setLang,
  onLangChange,
  has,
  t,
  tEnum,
  parts,
  bind,
  applyDom,
  formatUiText,
  formatError,
  withLangHref,
  _inspect,
} = i18n;

export default i18n;
