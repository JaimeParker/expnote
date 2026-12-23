// The pieces of an annotation conversation: message rows, who is awaited, the
// @mention hint, the picker for a highlight several threads cover, and which
// threads a new selection overlaps.
import { dayLabel, h } from '/research/ui.js';
import { t, bind } from '/research/i18n-research.js';
import { avatarEl, productName, productSlugs } from '/research/avatars.js';

// The author object the server sends; rows without one (older payloads) keep
// what their flat fields say.
export function authorOf(row) {
  if (row?.author) return row.author;
  const agent = row?.author_type === 'agent';
  return {
    type: agent ? 'agent' : 'user', product: null, productName: null,
    productInferred: false, model: agent && row.author_model !== 'agent' ? row.author_model || null : null,
  };
}

export function timeText(iso) {
  const date = new Date(iso || '');
  if (Number.isNaN(date.getTime())) return '';
  const pad = n => String(n).padStart(2, '0');
  const day = `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
  return `${dayLabel(day)} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

// One message: avatar, then a line with the name, the model and the time over
// the body. `userLabel` says how a user's message got there (direct edit, ...).
export function messageRow(tag, row, { userLabel = null, body = [], props = {} } = {}) {
  const author = authorOf(row);
  const name = h('strong', { class: 'annotation-msg-name' });
  // An agent of unknown product is named by its model, so that is not said twice.
  const unnamed = author.type === 'agent' && !author.product;
  bind(name, 'text', () => (author.type === 'agent'
    ? author.productName || t('ann.author.agent', { model: author.model || 'agent' })
    : (userLabel ? userLabel() : t('ann.msg.you'))));
  const meta = h('div', { class: 'annotation-msg-meta' }, name);
  if (author.model && !unnamed) meta.append(h('span', { class: 'annotation-msg-model muted small' }, author.model));
  if (row.created_at) {
    const time = h('time', { class: 'annotation-msg-time muted small', datetime: row.created_at, title: row.created_at });
    bind(time, 'text', () => timeText(row.created_at));
    meta.append(time);
  }
  return h(tag, { class: 'annotation-msg', 'data-author': author.type, ...props },
    avatarEl(author),
    h('div', { class: 'annotation-msg-main' }, meta, ...body));
}

// Who wrote the replies of a folded thread: one avatar per distinct author
// (the user, each agent product, or each unnamed model), in reply order.
export function replyAuthors(replies) {
  const seen = new Set();
  const node = h('span', { class: 'annotation-fold-authors' });
  for (const reply of replies || []) {
    const author = authorOf(reply);
    const key = author.type === 'agent' ? `agent:${author.product || author.model || ''}` : 'user';
    if (seen.has(key)) continue;
    seen.add(key);
    node.append(avatarEl(author));
  }
  return seen.size ? node : null;
}

// "Waiting for" the products in `awaitingAgents`; `["*"]` is any agent.
export function awaitingLine(awaiting) {
  if (!Array.isArray(awaiting) || !awaiting.length) return null;
  const line = h('p', { class: 'annotation-awaiting muted small' });
  const label = h('span');
  bind(label, 'text', () => t('ann.awaiting.label'));
  line.append(label);
  if (awaiting.includes('*')) {
    const any = h('span', { class: 'annotation-awaiting-any' });
    bind(any, 'text', () => t('ann.awaiting.any'));
    line.append(any);
    return line;
  }
  for (const slug of awaiting) {
    line.append(h('span', { class: 'annotation-awaiting-agent' },
      avatarEl({ type: 'agent', product: slug, productName: productName(slug), productInferred: false }),
      h('span', null, productName(slug))));
  }
  return line;
}

// ---- threads ----------------------------------------------------------------
export function lastActivity(ann) {
  return [ann, ...(ann?.replies || [])].reduce((best, row) => {
    const at = String(row?.created_at || '');
    return at > best ? at : best;
  }, '');
}
export function lastAuthorOf(ann) {
  return authorOf((ann?.replies || []).at(-1) || ann);
}
export function firstLine(text) {
  return String(text || '').split(/\r?\n/).map(s => s.trim()).find(Boolean) || '';
}
export function threadProducts(ann) {
  const found = [];
  for (const row of ann ? [ann, ...(ann.replies || [])] : []) {
    const product = authorOf(row).product;
    if (product && !found.includes(product)) found.push(product);
  }
  return found;
}
// Threads whose text shares at least one character with `selection`
// ({start, end}), most recently active first. `offsetsOf(ann)` locates a
// thread's quote in the shown text, or returns null.
export function overlappingThreads(annotations, selection, offsetsOf) {
  const start = selection?.startOffset ?? selection?.start;
  const end = selection?.endOffset ?? selection?.end;
  if (!Number.isFinite(start) || !Number.isFinite(end)) return [];
  return (annotations || [])
    .filter(ann => {
      const at = offsetsOf(ann);
      return at && at.start < end && start < at.end;
    })
    .sort((a, b) => lastActivity(b).localeCompare(lastActivity(a)));
}

// The popover for a highlight covered by several threads.
export function threadPicker(threads, { labelFor, onPick, onClose }) {
  const node = h('div', { class: 'annotation-picker', role: 'menu' });
  bind(node, 'aria-label', () => t('ann.picker.aria'));
  for (const ann of threads) {
    const item = h('button', {
      type: 'button', role: 'menuitem', class: 'annotation-picker-item', 'data-ann-id': ann.id,
      onclick: () => onPick(ann),
    },
    avatarEl(lastAuthorOf(ann)),
    h('span', { class: 'num annotation-picker-label' }, labelFor(ann)),
    h('span', { class: 'annotation-picker-line' }, firstLine(ann.body)));
    if (ann.unreadCount > 0) {
      const mark = h('span', { class: 'chip warn annotation-picker-unread' });
      bind(mark, 'text', () => t('ann.thread.unread', { count: ann.unreadCount }));
      item.append(mark);
    }
    node.append(item);
  }
  node.addEventListener('keydown', e => {
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation?.(); onClose(); return; }
    if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
    e.preventDefault();
    const items = node.children;
    const at = items.indexOf ? items.indexOf(globalThis.document?.activeElement)
      : Array.prototype.indexOf.call(items, globalThis.document?.activeElement);
    items[(at + (e.key === 'ArrowDown' ? 1 : items.length - 1) + items.length) % items.length]?.focus?.();
  });
  return node;
}

// ---- @mention hint ------------------------------------------------------------
// The `@token` the cursor is in, under the server's rule for what a mention is.
export function mentionToken(text, cursor = text.length) {
  const found = /(^|[^A-Za-z0-9_.@/\\-])@([A-Za-z0-9-]*)$/.exec(text.slice(0, cursor));
  return found ? { query: found[2].toLowerCase(), start: cursor - found[2].length - 1, end: cursor } : null;
}
// Products already in the thread first, then the known ones.
export function mentionOptions(query, inThread = []) {
  const all = [...new Set([...inThread, ...productSlugs()])];
  return all.filter(slug => slug.startsWith(query) || productName(slug).toLowerCase().startsWith(query));
}

// Attach to a textarea; `node` goes right after it. `handleKey` returns true
// when the hint used the key, so the box's own Enter / Escape must not run.
export function mentionHint(textarea, inThread = () => []) {
  const node = h('ul', { class: 'annotation-mentions', role: 'listbox', hidden: true });
  bind(node, 'aria-label', () => t('ann.mention.aria'));
  let token = null, options = [], active = 0;
  const hide = () => {
    token = null; options = [];
    node.setAttribute('hidden', ''); node.hidden = true;
    node.replaceChildren();
  };
  const choose = slug => {
    if (!token) return;
    const text = textarea.value;
    const insert = `@${slug} `;
    textarea.value = text.slice(0, token.start) + insert + text.slice(token.end).replace(/^ /, '');
    const at = token.start + insert.length;
    textarea.selectionStart = textarea.selectionEnd = at;
    hide();
    textarea.focus?.();
  };
  const draw = () => {
    node.replaceChildren(...options.map((slug, i) => {
      const item = h('li', {
        role: 'option', 'data-slug': slug, 'aria-selected': String(i === active),
        onpointerdown: e => e.preventDefault(), onclick: () => choose(slug),
      },
      avatarEl({ type: 'agent', product: slug, productName: productName(slug), productInferred: false }),
      h('span', null, productName(slug)), h('span', { class: 'muted small' }, `@${slug}`));
      return item;
    }));
  };
  const update = () => {
    const value = String(textarea.value || '');
    token = mentionToken(value, Number.isInteger(textarea.selectionStart) ? textarea.selectionStart : value.length);
    options = token ? mentionOptions(token.query, inThread()) : [];
    // A slug typed in full needs no hint.
    if (!options.length || (options.length === 1 && options[0] === token.query)) { hide(); return; }
    active = 0;
    node.removeAttribute('hidden'); node.hidden = false;
    draw();
  };
  textarea.addEventListener('input', update);
  textarea.addEventListener('click', update);
  textarea.addEventListener('blur', hide);
  const handleKey = e => {
    if (!options.length || e.isComposing || e.keyCode === 229) return false;
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      active = (active + (e.key === 'ArrowDown' ? 1 : options.length - 1)) % options.length;
      draw();
    } else if ((e.key === 'Enter' && !e.shiftKey) || e.key === 'Tab') choose(options[active]);
    else if (e.key === 'Escape') { hide(); e.stopPropagation?.(); }
    else return false;
    e.preventDefault();
    return true;
  };
  return { node, handleKey, hide, update };
}
