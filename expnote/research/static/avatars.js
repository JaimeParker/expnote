// Round avatars of the people and agent products that write in annotation threads.
// What is known up front comes from the shell's bootstrap meta: the product names,
// the logos shipped under `/research/avatars/`, and the user's own images (sha per
// key, so an avatar never asks the server for an image that is not there).
import { h, icon } from '/research/ui.js';
import { t, bind } from '/research/i18n-research.js';

// Single-colour marks are painted with the text colour (a CSS mask), so they
// read in light and dark themes alike; the others keep their own colours.
export const MONO_LOGOS = ['codex', 'cursor', 'github-copilot', 'opencode', 'pi'];

let state = null;
function readState() {
  let data = {};
  try {
    const meta = globalThis.document?.querySelector?.('meta[name="expnote-bootstrap"]');
    data = JSON.parse(meta?.getAttribute?.('content') || '{}') || {};
  } catch { data = {}; }
  return {
    products: data.agentProducts || {},
    logos: data.agentLogos || {},
    overrides: { ...(data.avatars || {}) },
  };
}
export function avatarState() {
  if (!state) state = readState();
  return state;
}
export function resetAvatarState(next = null) { state = next; }
export function productSlugs() { return Object.keys(avatarState().products); }
export function productName(slug) { return avatarState().products[slug] || slug; }
export function overrideKey(author) {
  if (author?.type !== 'agent') return 'user';
  return author.product ? `agent:${author.product}` : null;
}
export function overrideUrl(key) {
  const sha = avatarState().overrides[key];
  return sha ? `/api/research/avatars/${encodeURIComponent(key)}?v=${sha.slice(0, 12)}` : null;
}

// The order: the user's override, else (user) a person glyph; (agent) the shipped
// logo, else the product's initial, else (no product) a generic agent glyph.
export function avatarKind(author) {
  const key = overrideKey(author);
  if (key && overrideUrl(key)) return 'override';
  if (author?.type !== 'agent') return 'user';
  const product = author.product;
  if (!product) return 'agent';
  if (!avatarState().logos[product]) return 'initial';
  return MONO_LOGOS.includes(product) ? 'mono' : 'logo';
}

function fill(node, author) {
  const kind = avatarKind(author);
  node.setAttribute('data-avatar', kind);
  node.replaceChildren();
  if (kind === 'override') node.append(h('img', { src: overrideUrl(overrideKey(author)), alt: '' }));
  else if (kind === 'logo') node.append(h('img', { class: 'avatar-mark', src: `/research/avatars/${avatarState().logos[author.product]}`, alt: '' }));
  else if (kind === 'mono') node.append(h('span', { class: `avatar-mono avatar-mono-${author.product}` }));
  else if (kind === 'initial') node.append(String(author.productName || author.product).trim().charAt(0).toUpperCase());
  else node.append(icon(kind === 'user' ? 'user' : 'bot'));
}

// `title` names who it is; a product guessed from the model name says so.
export function avatarEl(author) {
  const node = h('span', { class: 'avatar', role: 'img' });
  const name = () => (author?.type !== 'agent' ? t('ann.msg.you') : author.productName || t('ann.msg.agent'));
  const title = () => (author?.productInferred ? `${name()} · ${t('ann.msg.inferred')}` : name());
  bind(node, 'title', title);
  bind(node, 'aria-label', title);
  if (author?.productInferred) node.setAttribute('data-inferred', '');
  node.avatarAuthor = author;
  fill(node, author);
  return node;
}

export function setOverride(key, sha) {
  const { overrides } = avatarState();
  if (sha) overrides[key] = sha;
  else delete overrides[key];
  for (const node of globalThis.document?.body?.querySelectorAll?.('.avatar') || []) {
    if (node.avatarAuthor) fill(node, node.avatarAuthor);
  }
}
