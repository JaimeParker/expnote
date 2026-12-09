// One request with a time limit. The page gives up on a server that does not answer, and says
// so, instead of leaving a pressed button waiting for ever.

export const REQUEST_TIMEOUT_MS = 30000;

export class RequestTimeout extends Error {
  constructor(ms) {
    const seconds = Math.round(ms / 1000);
    super(`服务器 ${seconds} 秒内没有回应，页面不再等待 · The server did not answer within ${seconds} seconds.`);
    this.name = 'RequestTimeout';
    this.code = 'TIMEOUT';
    this.status = 0;
    this.remediation = '这次操作是否已经记录，页面无法知道：重新载入页面会显示当前的状态，再决定是否重做；也请确认 `expnote web` 仍在运行 · Whether the act was recorded is unknown: reloading the page shows the current state, then decide whether to act again; also check that `expnote web` is running.';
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
