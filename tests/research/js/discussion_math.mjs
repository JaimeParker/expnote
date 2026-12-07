import assert from 'node:assert/strict';
import {Element_, Node_, installDom, toHtml, walk} from './dom_shim.mjs';
import {discussionsPage} from '/research/discussions.js';
import {annotate} from '/research/annotator.js';
import {mathNodes, renderMath} from '/research/math.js';
import {h} from '/research/ui.js';

installDom();

// Supply only the DOM methods KaTeX uses. Elements still have no dataset.
document.compatMode = 'CSS1Compat';
document.head = document.createElement('head');
document.createDocumentFragment = () => new Node_(11);
const appendChild = Node_.prototype.appendChild;
Node_.prototype.appendChild = function (child) {
  if (child.nodeType !== 11) return appendChild.call(this, child);
  for (const node of [...child.childNodes]) appendChild.call(this, node);
  return child;
};
const createElement = document.createElement;
document.createElement = tag => Object.assign(createElement(tag), {style:{}});
Object.defineProperty(Element_.prototype, 'className', {
  set(value) { this.setAttribute('class', value); },
});
Element_.prototype.querySelectorAll = function (selector) {
  if (selector === '.math[data-display]') {
    return this.byClass('math').filter(span => span.hasAttribute('data-display'));
  }
  return [];
};

// Parse the small server-rendered fragments in this fixture so KaTeX can find
// their math spans just as it finds spans built through mathNodes.
Object.defineProperty(Element_.prototype, 'innerHTML', {
  set(html) {
    this.replaceChildren();
    const stack = [this];
    for (const part of html.match(/<[^>]+>|[^<]+/g) || []) {
      const parent = stack.at(-1);
      if (part.startsWith('</')) {
        stack.pop();
      } else if (part.startsWith('<')) {
        const [, tag] = part.match(/^<(\w+)/);
        const el = document.createElement(tag);
        for (const [, name, value] of part.matchAll(/([\w-]+)="([^"]*)"/g)) {
          el.setAttribute(name, value);
        }
        parent.append(el);
        stack.push(el);
      } else {
        parent.append(document.createTextNode(part));
      }
    }
  },
});

const formulas = root => root.byClass('math').map(n => n.getAttribute('data-tex'));
const serverMath = tex => `<span class="math" data-display="0" data-math-index="0" data-tex="${tex}">${tex}</span>`;
const settle = () => new Promise(resolve => setTimeout(resolve, 0));
const assertSafe = root => {
  const html = toHtml(root);
  assert.doesNotMatch(html, /\[object (?:Object|HTMLElement)\]|<(?:script|img)\b/);
  walk(root, node => {
    if (node.nodeType === 1) assert.equal(node.getAttribute('style'), null);
  });
};

const gradient = String.raw`\nabla_a Q^{\pi_k}`;
const equation = String.raw`Q^{\pi_k}(s,a)=r(s,a)+\gamma\,\mathbb{E}_{s'}[V^{\pi_k}(s')]`;
const question = `梯度$${gradient}$，方程 $${equation}$ 里，动作 $a'$，不属于 $a$`;
const example = h('div', null, mathNodes(question));
assert.deepEqual(formulas(example), [gradient, equation, "a'", 'a']);
assert.equal(example.textContent, question);

const displays = '$$x^2$$\n$$\n' + String.raw`\boxed{a} \\` + '\nb*c*d\n$$';
const displayed = h('div', null, mathNodes(displays));
assert.deepEqual(formulas(displayed), ['x^2', String.raw`\boxed{a} \\` + '\nb*c*d']);
assert.ok(displayed.byClass('math').every(n => n.getAttribute('data-display') === '1'));
assert.equal(displayed.textContent, displays);

for (const plain of [
  '$5 and $10', 'single $', 'Find excerpt $$\\frac{1}{2}', 'set $OUT and $PATH first',
  '$x $ or $ x$', '$a\n \nb$', '$$ $$', '`$x$` and ``x ` $y$``',
  '```js\n$x$\n```\n~~~\n$y$\n~~~',
]) {
  const node = h('div', null, mathNodes(plain));
  assert.equal(node.textContent, plain);
  assert.deepEqual(formulas(node), [], plain);
}
const escaped = h('div', null, mathNodes(String.raw`price \$5, slash \\$a$, norm $\|x\|$`));
assert.equal(escaped.textContent, String.raw`price $5, slash \\$a$, norm $\|x\|$`);
assert.deepEqual(formulas(escaped), ['a', String.raw`\|x\|`]);
const hostile = `<img src="x" onerror="alert(1)"> & ' $` + `<script>x</script>"&'$`;
const safe = h('div', null, mathNodes(hostile));
assert.equal(safe.firstChild.nodeType, 3);
assert.equal(safe.textContent, hostile);
assert.deepEqual(formulas(safe), [`<script>x</script>"&'`]);
assertSafe(safe);

// Exercise the installed KaTeX via the attribute path and check that rerenders are idempotent.
await renderMath(example);
assert.equal(example.byClass('katex').length, 4);
assert.ok(example.byClass('math').every(n => n.getAttribute('data-math-done') === '1'));
const firstMath = example.byClass('katex')[0];
await renderMath(example);
assert.equal(example.byClass('katex')[0], firstMath);
await renderMath(displayed);
assert.equal(displayed.byClass('katex-display').length, 2, displayed.byClass('math-error').map(n => n.title).join(', '));
const invalid = h('div', null, mathNodes(String.raw`$$ \unknown   $$`));
await renderMath(invalid);
assert.equal(invalid.textContent, String.raw`$$ \unknown   $$`);
assert.equal(invalid.byClass('math-error').length, 1);
await renderMath({});
assertSafe(example);
assertSafe(displayed);

const rawLabel = "**用** $a'$ < $b$ & 保留";
const docs = [
  {doc_kind:'summary', doc_id:'summary', title:'Summary $S$', seq:1},
  {doc_kind:'report', doc_id:'report', title:'Report $T$', seq:2},
  {doc_kind:'note', doc_id:'note', title:'Note $U$', seq:3},
].map(doc => ({...doc, current_version_seq:2}));
docs[0].titleHtml = `<em>Summary</em> ${serverMath('S')}`;
const ruling = {
  id:'D-002', number:2, target:'D-002', title:'Ruling $r_t$', decided:'Decided $r_d$',
  basisQuote:'Basis $r_b$', reason:'Reason $r_q$', authorization:'Authorization $r_a$',
  restatedFrom:[{id:'D-001', basisQuote:'Restated $r_s$'}],
  warning:'Warning $r_w$', adds:'Addition $r_e$', needsReview:true, inForce:true,
  rewordedAt:'2026-12-03', previousWording:[{why:'Why $r_y$', title:'Old $r_o$', decided:'Previous $r_p$'}],
  predecessors:[{id:'D-001', number:1, title:'Predecessor $r_f$', decided:'Earlier $r_i$'}],
  decidedHtml:`<ul><li><em>Decided</em> ${serverMath('r_d')}</li></ul>`,
  reasonHtml:`<p><strong>Reason</strong> ${serverMath('r_q')}</p>`,
  authorizationHtml:`<p><code>Authorization</code> ${serverMath('r_a')}</p>`,
};
const mapNode = {
  node_id:'N1', kind:'claim', status:'open', main_line:1, statement:'Claim $m_c$',
  statusReason:'Reason $m_r$ D-009', evidence:[{seq:1, section:'Proof $m_s$'}, {seq:99, section:'Other $m_o$'}],
  statementHtml:`<p><strong>Claim</strong> ${serverMath('m_c')}</p>`,
};
const data = {
  title:'Topic $H$',
  docs,
  decisions:[
    {id:'DQ-0020', round:1, status:'open', question, version:7,
      questionHtml:`<p><strong>Comfortable?</strong></p><ul><li>${serverMath(gradient)}</li><li>${serverMath(equation)}</li></ul>`,
      options:[{label:rawLabel, labelHtml:`<em>用</em> ${serverMath("a'")} ${serverMath('b')}`,
        description:'描述 $o_d$', descriptionHtml:`<code>描述</code> ${serverMath('o_d')}`, recommended:true}]},
    {id:'DQ-0021', round:1, status:'open', turn:'waiting-for-agent', question:'Waiting $d_w$', options:[],
      thread:[{kind:'ask-back', author:'user', body:'Ask $d_q$'}, {kind:'reply', author:'agent', body:'Reply $d_r$'},
        {kind:'previous-answer', author:'user', body:'Previous $d_p$', reason:'Reopen $d_e$'}]},
    {id:'DQ-0022', round:1, status:'answered', question:'Answered $d_h$', answer:{option:'Option $d_o$', text:'Text $d_t$'}},
  ],
  briefs:[
    {id:'BR-2', body:'Fallback $b_f$', documents:[{docId:'summary', label:'01', title:'Published $b_p$'}]},
    {id:'BR-1', html:'<p>Server-rendered brief</p>', body:'Unused $b_u$'},
  ],
  unconfirmed:[{
    id:'ANN-1', target:'ANN-1', queueKind:'relayed-words', quote:'Raw $q_x$', body:'Recorded $q_b$',
    warning:'Warning $q_w$', adds:'Added $q_a$', anchor:{formula:{tex:'q_f', display:true}},
  }, {id:'ANN-2', target:'ANN-2', queueKind:'ruling', quote:'**Plain quote** $q_x$', body:'Recorded $q_d$',
    bodyHtml:`<p><em>Recorded</em> ${serverMath('q_d')}</p>`}],
  annotations:[{
    id:'ANN-3', kind:'agent_question', status:'open', doc_id:'summary', version_seq:2,
    anchor:{exact:"a'", formula:{tex:"a'", display:false}}, body:'Question $g_q$',
    warning:'Warning $g_w$', adds:'Added $g_a$',
  }],
  rulings:[ruling],
  main_decisions:{groups:[{id:'M-1', subject:'lane', subjectTitle:'Subject $s_h$', statement:'Statement $s_s$', members:[ruling]}]},
  map:{nodes:[mapNode]},
  roadmap:{subjects:[{title:'Lane $l_t$', nodes:['L1']}], nodes:[{key:'L1', status:'open', statement:'Step $l_s$', needsNext:'Next $l_n$'}]},
  rounds:[{round_no:1, status:'closed', docs, open_note:'Opened $t_o$', close_note:'Closed $t_c$',
    map_diff:[{op:'add', target:'N1', after:{statement:'Diff $t_d$'}}],
    replies:[{body:'Reply $t_r$', refs:['01 §Section $t_s$']}],
  }],
  approvals:[{approved_by:'user', summary:'Approved $p_s$'}],
  open_feedback:[{id:'ANN-4', doc_id:'summary', status:'open', body:'Feedback $f_b$'}],
  handled_feedback:[{id:'ANN-5', body:'Handled $f_h$'}],
};
const posts = [];
globalThis.fetch = async (url, options) => {
  posts.push([url, JSON.parse(options.body)]);
  return {ok:true, json:async () => ({})};
};
const ctx = {
  project:'test', arg:'topic', kind:'round', params:new URLSearchParams(),
  api:async path => {
    if (path.endsWith('/find')) return {data:{hits:[
      {type:'document', docId:'summary', sectionPath:['Heading $f_s$'], excerpt:'Text $f_e$',
        excerptHtml:`<p><strong>Text</strong> ${serverMath('f_e')}</p>`},
      {type:'document', docId:'summary', excerpt:'Incomplete $$x^2', excerptHtml:'<p>Incomplete $$x^2</p>'},
    ]}};
    if (path.endsWith('/decisions/9')) return {data:{decision:{
      number:9, title:'Fetched ruling', sectionsHtml:{decided:'<p><em>Fetched decision</em></p>',
        reason:`<p><strong>Fetched reason</strong> ${serverMath('f_r')}</p>`},
      authorization:'*raw authorization*', authorizationHtml:'<p><em>Authorized</em></p>',
    }}};
    if (path.endsWith('/docs/summary')) return {data:{...docs[0], versionSeq:2,
      title:'Preview $v_t$', titleHtml:`<em>Preview</em> ${serverMath('v_t')}`, html:'<p>Document</p>'}};
    return {data};
  },
};
const topic = (await discussionsPage(ctx)).node;
const tab = key => topic.query(el => el.getAttribute('data-tab') === key)[0];
const checkFormulas = (surface, expected) => {
  for (const tex of expected) {
    const matches = surface.byClass('math').filter(n => n.getAttribute('data-tex') === tex);
    assert.ok(matches.length, `missing formula ${tex}`);
    assert.ok(matches.every(n => n.byClass('katex').length === 1), `unrendered formula ${tex}`);
  }
};
checkFormulas(topic.byTag('h1')[0], ['H']);
checkFormulas(topic.byClass('discuss-brief-panel')[0], ['b_f','b_p']);
assert.match(topic.byClass('discuss-brief-older')[0].textContent, /Server-rendered brief/);
assert.ok(!formulas(topic).includes('b_u'));
checkFormulas(tab('overview'), [
  gradient, equation, "a'", 'b', 'o_d', 'd_w','d_q','d_r','d_p','d_e','d_h','d_o','d_t',
  'q_f','q_x','q_b','q_d','q_w','q_a','g_q','g_w','g_a',
  'r_t','r_d','r_b','r_s','r_w','r_e','r_y','r_o','r_p','r_f','r_i','s_h','s_s','S',
]);
const quote = topic.byClass('discuss-queue-quote')[0].byClass('math')[0];
assert.equal(quote.getAttribute('data-display'), '1');
assert.equal(quote.getAttribute('data-math-index'), null);
assert.equal(topic.byClass('discuss-questions')[0].byTag('blockquote')[0].byClass('math')[0].getAttribute('data-display'), '0');
const queueQuote = topic.query(el => el.getAttribute('data-queue-quote') === 'ANN-2')[0];
assert.match(queueQuote.textContent, /^\*\*Plain quote\*\*/);
assert.equal(queueQuote.byTag('strong').length, 0);
assert.equal(tab('overview').byClass('discuss-decision-question')[0].byTag('li').length, 2);
const fallback = tab('overview').byClass('discuss-decision-question')[1];
assert.match(fallback.textContent, /^Waiting /);
assert.match(fallback.getAttribute('class'), /discussion-verbatim/);
checkFormulas(tab('map'), ['l_t','l_s','l_n']);
checkFormulas(tab('rounds'), ['t_o','t_c','t_d','t_r','t_s','p_s','S','T','U']);
checkFormulas(tab('feedback'), ['f_b','f_h','S']);

const option = topic.query(el => el.getAttribute('data-option') === rawLabel)[0];
checkFormulas(option.byTag('strong')[0], ["a'", 'b']);
checkFormulas(option.byClass('muted')[0], ['o_d']);
assert.equal(option.byTag('em')[0].textContent, '用');
assert.equal(option.byTag('code')[0].textContent, '描述');
const mapCard = topic.byClass('map-node')[0];
assert.match(mapCard.textContent, /\$m_c\$/);
assert.deepEqual(formulas(mapCard), []);
mapCard.dispatch('click');
await settle();
checkFormulas(topic.byClass('map-detail')[0], ['m_c','m_r','m_s','m_o']);
assert.equal(topic.byClass('map-detail-statement')[0].byTag('strong')[0].textContent, 'Claim');

const peek = topic.byClass('discuss-peek')[0];
topic.byClass('discuss-ruling-link')[0].dispatch('click');
await settle();
checkFormulas(peek, ['r_t','r_d','r_q','r_a','r_y','r_e']);
assert.equal(peek.byTag('em')[0].textContent, 'Decided');
assert.equal(peek.byTag('code')[0].textContent, 'Authorization');

const search = topic.query(el => el.getAttribute('aria-label') === 'Find in topic')[0];
search.value = 'Formula';
search.dispatch('keydown', {key:'Enter'});
await settle();
const hits = topic.byClass('discuss-find-hit');
assert.equal(hits.length, 2);
checkFormulas(hits[0], ['f_s','f_e']);
assert.equal(hits[0].byTag('strong')[0].textContent, 'Text');
assert.match(hits[1].textContent, /Incomplete \$\$x\^2/);
assert.deepEqual(formulas(hits[1]), []);
hits[0].byTag('a')[0].dispatch('click');
await settle();
checkFormulas(peek, ['v_t']);
topic.byClass('map-detail-reason')[0].byTag('a')[0].dispatch('click');
await settle();
assert.equal(peek.byTag('em')[0].textContent, 'Fetched decision');
assert.equal(peek.byTag('em')[1].textContent, 'Authorized');
checkFormulas(peek, ['f_r']);
assertSafe(topic);

globalThis.MutationObserver = class { observe() {} };
const docBody = h('article', null, 'Document body');
const annotationPanel = annotate(docBody, {project_id:'test', topic_docs:docs, annotations:[{
  id:'ANN-6', status:'open', visibility:'published', body:'Annotation $a_b$',
  replies:[{body:'Answer $a_r$', bodyHtml:`<p><strong>Answer</strong> ${serverMath('a_r')}</p>`,
    refs:['01 §Proof $a_p$']}],
}]}, null, null, true, h('div'));
await settle();
checkFormulas(annotationPanel, ['a_b','a_r','a_p']);
assert.equal(annotationPanel.byClass('discuss-md')[0].byTag('strong')[0].textContent, 'Answer');
assert.equal(docBody.textContent, 'Document body');
assertSafe(annotationPanel);

option.dispatch('click');
await settle();
assert.ok(posts[0][0].endsWith('/decisions/DQ-0020/answer'));
assert.equal(posts[0][1].option, rawLabel);
assert.equal(posts[0][1].expectedVersion, 7);
assertSafe(topic);

// Clamping never removes or duplicates formulas, including the next step.
const roadmapCard = topic.byClass('discuss-roadmap-step')[0];
const roadmapBody = roadmapCard.byClass('discuss-roadmap-step-body')[0];
const roadmapToggle = roadmapCard.byClass('discuss-roadmap-toggle')[0];
checkFormulas(roadmapBody, ['l_s', 'l_n']);
const mathBefore = roadmapBody.byClass('math');
assert.equal(mathBefore.length, 2);
roadmapToggle.dispatch('click');
assert.equal(roadmapToggle.textContent, '收起');
assert.deepEqual(roadmapBody.byClass('math'), mathBefore);
roadmapToggle.dispatch('click');
assert.equal(roadmapToggle.textContent, '展开');
checkFormulas(roadmapBody, ['l_s', 'l_n']);
