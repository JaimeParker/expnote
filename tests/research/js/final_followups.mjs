// The page's TIMEOUT wording (invented placeholder content): a request the server did not answer
// in time may or may not have been recorded, so the text says the outcome is unknown and that
// reloading the page shows the current state; it does not say the act was not recorded.
import assert from 'node:assert/strict';
import {installDom} from './dom_shim.mjs';

installDom();
globalThis.MutationObserver=class {observe(){} disconnect(){}};
globalThis.innerWidth=1200;globalThis.innerHeight=800;
const {RequestTimeout}=await import('/research/request.js');
const {publishRefusal}=await import('/research/annotator.js');

const timeout=new RequestTimeout(30000);
assert.equal(timeout.code,'TIMEOUT');
assert.match(timeout.message,/服务器 30 秒内没有回应/);
assert.match(timeout.remediation,/是否已经记录/);
assert.match(timeout.remediation,/Whether the act was recorded is unknown/);
assert.match(timeout.remediation,/重新载入页面会显示当前的状态/);
assert.match(timeout.remediation,/reloading the page shows the current state/);
for (const text of [timeout.message,timeout.remediation]) {
  assert.doesNotMatch(text,/可能没有生效|may not have been recorded|请求已放弃/);
}

const {lead}=publishRefusal(timeout);
assert.match(lead,/发布没有得到回应/);
assert.match(lead,/无法知道这一批是否已经发布/);
assert.match(lead,/重新载入页面查看当前状态/);
assert.doesNotMatch(lead,/可能没有发布/);
console.log('final follow-ups ok');
