// One request with a time limit. The page gives up on a server that does not answer, and says
// so, instead of leaving a pressed button waiting for ever.

import { getLang, t } from "/research/i18n-research.js";

export const REQUEST_TIMEOUT_MS = 30000;

export class RequestTimeout extends Error {
  constructor(ms) {
    const seconds = Math.round(ms / 1000);
    super(t("error.TIMEOUT", { seconds }, { lang: getLang() }));
    this.name = 'RequestTimeout';
    this.code = 'TIMEOUT';
    this.status = 0;
    this.seconds = seconds;
    this.remediation = t("error.TIMEOUT.remediation", { seconds }, { lang: getLang() });
  }
}

// `{response, body}`: the response and its JSON body (null when the body is not JSON). The limit
// covers waiting for the answer and reading it. A caller's own `signal` still aborts the request
// (an AbortError, not a timeout).
export async function fetchJson(url, options = {}, ms = REQUEST_TIMEOUT_MS) {
  const controller = new AbortController();
  const outer = options.signal;
  const abortWithOuter = () => controller.abort();
  let timedOut = false;
  const timer = setTimeout(() => { timedOut = true; controller.abort(); }, ms);
  if (outer) {
    if (outer.aborted) controller.abort();
    else outer.addEventListener('abort', abortWithOuter, {once: true});
  }
  try {
    const response = await globalThis.fetch(url, {...options, signal: controller.signal});
    let body = null;
    try {
      body = await response.json();
    } catch (cause) {
      if (timedOut || cause?.name === 'AbortError') throw cause;
    }
    return {response, body};
  } catch (cause) {
    if (timedOut) throw new RequestTimeout(ms);
    throw cause;
  } finally {
    clearTimeout(timer);
    outer?.removeEventListener?.('abort', abortWithOuter);
  }
}
