// Settings > Avatars: the user's own picture and a per-product override of the
// shipped logos. Images are stored by the server (`user.sqlite`).
import { avatarEl, overrideKey, overrideUrl, productName, productSlugs, setOverride } from '/research/avatars.js';
import { fetchJson } from '/research/request.js';
import { t, bind, formatError } from '/research/i18n-research.js';
import { h } from '/research/ui.js';

export const MAX_AVATAR_BYTES = 512 * 1024;
const ACCEPT = 'image/png,image/jpeg,image/webp';

function text(tag, key, props = null) {
  const node = h(tag, props, t(key));
  bind(node, 'text', () => t(key));
  return node;
}

async function send(method, key, body) {
  const token = globalThis.document?.querySelector?.('meta[name="expnote-token"]')?.getAttribute?.('content') || '';
  const { response, body: envelope } = await fetchJson(`/api/research/avatars/${encodeURIComponent(key)}`, {
    method, body, headers: { 'X-Expnote-Token': token },
  });
  if (!response.ok || !envelope?.ok) {
    const error = new Error(envelope?.error?.message || `HTTP ${response.status}`);
    error.code = envelope?.error?.code;
    error.status = response.status;
    throw error;
  }
  return envelope.data;
}

export function wireAvatarSettings({ panel, upload = send }) {
  function row(author, label) {
    const key = overrideKey(author);
    const fail = h('p', { class: 'annotation-error small', role: 'alert', hidden: true });
    const say = message => { fail.textContent = message; fail.hidden = !message; if (message) fail.removeAttribute('hidden'); else fail.setAttribute('hidden', ''); };
    const remove = text('button', 'common.avatars.remove', { type: 'button', class: 'btn small avatar-remove' });
    const syncRemove = () => { if (overrideUrl(key)) remove.removeAttribute('hidden'); else remove.setAttribute('hidden', ''); };
    const run = async fn => {
      say('');
      try { await fn(); syncRemove(); }
      catch (error) { say(formatError(error).message || error.message); }
    };
    const file = h('input', { type: 'file', accept: ACCEPT, class: 'avatar-upload' });
    bind(file, 'aria-label', () => t('common.avatars.uploadFor', { name: label() }));
    file.addEventListener('change', () => run(async () => {
      const picked = file.files?.[0];
      if (!picked) return;
      try {
        if (picked.size > MAX_AVATAR_BYTES) throw new Error(t('common.avatars.tooLarge'));
        const saved = await upload('PUT', key, picked);
        setOverride(key, saved.sha256);
      } finally { file.value = ''; }
    }));
    remove.addEventListener('click', () => run(async () => {
      await upload('DELETE', key);
      setOverride(key, null);
    }));
    syncRemove();
    const name = h('span', { class: 'avatar-setting-name' });
    bind(name, 'text', label);
    return h('div', { class: 'avatar-setting', 'data-avatar-row': key }, avatarEl(author), name, file, remove, fail);
  }

  let built = false;
  return {
    open() {
      if (built) return;
      built = true;
      panel.append(
        text('p', 'common.avatars.note', { class: 'settings-note small' }),
        row({ type: 'user' }, () => t('common.avatars.you')),
        text('h3', 'common.avatars.agents'),
        ...productSlugs().map(slug => row(
          { type: 'agent', product: slug, productName: productName(slug), productInferred: false },
          () => productName(slug))),
      );
    },
  };
}
