/* CurricuShift AI — 画面ロジック
 *
 * 設計上の要点:
 *   グラフの再描画は SSE 経由で届く Firestore の書き込みイベントだけが駆動する。
 *   チャットAPIのレスポンスでは一切描画しない。
 *
 *   こうしておくと「エージェントが『変更しました』と言ったのにグラフが動かない」
 *   という状態が原理的に起こらない。画面でノードが動いたことが、そのまま
 *   Firestore が書き換わった証拠になる。
 */

const CID = new URLSearchParams(location.search).get('c') || 'demo';

const NODE_W = 232;
const NODE_H = 62;
const GAP_X = 26;
const GAP_Y = 74;
const PAD = 28;
const REF_GAP = 56;   // 本線と参照資料レーンの間隔

const svg = document.getElementById('canvas');
const emptyBox = document.getElementById('empty');
const logBox = document.getElementById('log');
const form = document.getElementById('form');
const input = document.getElementById('input');
const sendBtn = document.getElementById('send');
const seedBtn = document.getElementById('seed');
const connBadge = document.getElementById('conn');
const suggest = document.getElementById('suggest');

const SVG_NS = 'http://www.w3.org/2000/svg';

/** 直前の描画状態。差分を取って「変わったノード」を光らせるために持つ。 */
let prevSignature = new Map();
let firstPaint = true;

/** ノードごとの概念解説動画の有無。available なノードにだけ再生ボタンを出す。 */
let videoState = {};

async function refreshVideoState() {
  try {
    const res = await fetch(`/api/curricula/${CID}/videos`);
    if (res.ok) videoState = await res.json();
  } catch (_) { /* 動画が無くても本体は動くので握りつぶす */ }
}

/** 概念解説動画をモーダルで再生する。 */
function openVideo(node) {
  const back = document.createElement('div');
  back.className = 'video-modal';

  const box = document.createElement('div');
  box.className = 'video-box';

  const head = document.createElement('div');
  head.className = 'video-head';
  head.innerHTML = `<div><h3></h3><p></p></div>`;
  head.querySelector('h3').textContent = node.title;
  head.querySelector('p').textContent = node.summary || '';

  const close = document.createElement('button');
  close.className = 'video-close';
  close.type = 'button';
  close.textContent = '閉じる';
  head.appendChild(close);

  const video = document.createElement('video');
  video.src = `/api/curricula/${CID}/nodes/${encodeURIComponent(node.id)}/video`;
  video.controls = true;
  video.autoplay = true;
  video.loop = true;
  video.playsInline = true;

  const foot = document.createElement('p');
  foot.className = 'video-foot';
  foot.textContent = 'Veo が生成した概念解説アニメーション';

  box.appendChild(head);
  box.appendChild(video);
  box.appendChild(foot);
  back.appendChild(box);
  document.body.appendChild(back);

  const dismiss = () => back.remove();
  close.addEventListener('click', dismiss);
  back.addEventListener('click', (e) => { if (e.target === back) dismiss(); });
  document.addEventListener('keydown', function onKey(e) {
    if (e.key === 'Escape') { dismiss(); document.removeEventListener('keydown', onKey); }
  });
  close.focus();
}

/* ------------------------------------------------------------ レイアウト */

function layout(view) {
  const mainNodes = view.nodes.filter(n => !n.is_reference);
  const refNodes = view.nodes.filter(n => n.is_reference);

  const layers = new Map();
  for (const n of mainNodes) {
    if (!layers.has(n.layer)) layers.set(n.layer, []);
    layers.get(n.layer).push(n);
  }
  const layerKeys = [...layers.keys()].sort((a, b) => a - b);

  let widest = Math.max(1, ...layerKeys.map(k => layers.get(k).length), refNodes.length);
  const contentW = widest * NODE_W + (widest - 1) * GAP_X;

  const pos = new Map();

  layerKeys.forEach((key, row) => {
    const bucket = layers.get(key);
    const rowW = bucket.length * NODE_W + (bucket.length - 1) * GAP_X;
    const x0 = PAD + (contentW - rowW) / 2;
    bucket.forEach((n, i) => {
      pos.set(n.id, { x: x0 + i * (NODE_W + GAP_X), y: PAD + row * (NODE_H + GAP_Y) });
    });
  });

  const mainRows = layerKeys.length;
  const refY = PAD + mainRows * (NODE_H + GAP_Y) + REF_GAP;

  if (refNodes.length) {
    const rowW = refNodes.length * NODE_W + (refNodes.length - 1) * GAP_X;
    const x0 = PAD + (contentW - rowW) / 2;
    refNodes.forEach((n, i) => {
      pos.set(n.id, { x: x0 + i * (NODE_W + GAP_X), y: refY });
    });
  }

  const height = (refNodes.length ? refY + NODE_H : PAD + mainRows * (NODE_H + GAP_Y) - GAP_Y) + PAD;
  return { pos, width: contentW + PAD * 2, height, refY, hasRefs: refNodes.length > 0 };
}

/* ------------------------------------------------------------- 描画 */

function el(name, attrs, parent) {
  const node = document.createElementNS(SVG_NS, name);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v !== null && v !== undefined) node.setAttribute(k, v);
  }
  if (parent) parent.appendChild(node);
  return node;
}

function edgePath(a, b) {
  const x1 = a.x + NODE_W / 2, y1 = a.y + NODE_H;
  const x2 = b.x + NODE_W / 2, y2 = b.y;
  const mid = (y1 + y2) / 2;
  return `M ${x1} ${y1} C ${x1} ${mid}, ${x2} ${mid}, ${x2} ${y2}`;
}

function signature(n) {
  // order を含めるのが重要。PROMOTE_PRIORITY は層を動かさないことがあるため、
  // order を見ていないと「変わったノード」として検出できず、
  // 実際には Firestore が書き換わっているのに画面が無反応に見える。
  return [n.status, n.layer, n.index, n.order, n.prereqs.join('|')].join('/');
}

function render(view) {
  document.getElementById('cur-title').textContent = view.title || '(無題)';
  document.getElementById('cur-goal').textContent = view.goal || '';

  const mainNodes = view.nodes.filter(n => !n.is_reference);
  const refNodes = view.nodes.filter(n => n.is_reference);
  document.getElementById('count-main').textContent = mainNodes.length;
  document.getElementById('count-ref').textContent = refNodes.length;
  document.getElementById('count-min').textContent =
    mainNodes.reduce((s, n) => s + (n.minutes || 0), 0);

  emptyBox.classList.toggle('hidden', view.nodes.length > 0);
  if (!view.nodes.length) {
    svg.innerHTML = '';
    prevSignature = new Map();
    return;
  }

  const { pos, width, height, refY, hasRefs } = layout(view);
  svg.setAttribute('width', width);
  svg.setAttribute('height', height);
  svg.setAttribute('viewBox', `0 0 ${width} ${height}`);

  // 変化したノードを拾う（初回描画では光らせない）
  const changed = new Set();
  for (const n of view.nodes) {
    const sig = signature(n);
    const before = prevSignature.get(n.id);
    if (!firstPaint && before !== undefined && before !== sig) changed.add(n.id);
    if (!firstPaint && before === undefined) changed.add(n.id);
  }

  svg.innerHTML = '';

  // 参照資料レーンの区切り
  if (hasRefs) {
    const y = refY - REF_GAP / 2;
    el('line', { class: 'lane-rule', x1: PAD, y1: y, x2: width - PAD, y2: y }, svg);
    el('text', { class: 'lane-label', x: PAD, y: y - 8 }, svg)
      .textContent = '参照資料（必須経路外）';
  }

  // 辺を先に描いてノードの下に敷く
  const gEdges = el('g', {}, svg);
  for (const e of view.edges) {
    const a = pos.get(e.from), b = pos.get(e.to);
    if (!a || !b) continue;
    el('path', { class: 'edge', d: edgePath(a, b) }, gEdges);
  }

  // ノード
  for (const n of view.nodes) {
    const p = pos.get(n.id);
    if (!p) continue;

    const g = el('g', {
      class: 'node' + (n.is_reference ? ' is-ref' : '') + (changed.has(n.id) ? ' flash' : ''),
      transform: `translate(${p.x} ${p.y})`,
    }, svg);

    el('rect', { class: 'node-card', width: NODE_W, height: NODE_H, rx: 10 }, g);
    el('rect', {
      class: 'node-accent', width: 3, height: NODE_H - 20, x: 0, y: 10, rx: 1.5,
      fill: n.is_reference ? 'var(--text-faint)' : `var(--t-${n.type})`,
    }, g);

    const title = el('text', { class: 'node-title', x: 14, y: 24 }, g);
    wrap(title, n.title, 27, 14, 24, 15);

    const meta = [n.type, n.difficulty, n.minutes ? `${n.minutes}分` : null]
      .filter(Boolean).join('  ·  ');
    el('text', { class: 'node-meta', x: 14, y: NODE_H - 12 }, g).textContent = meta;

    // 推奨着手順。依存関係（縦の層）とは別の軸なので、番号として別に見せる。
    // PROMOTE_PRIORITY は前提を持つノードの層を動かせないため、
    // これが無いと「繰り上げました」と言われても画面が変わらない。
    if (n.order) {
      const cx = NODE_W - 19, cy = 18;
      el('circle', {
        class: 'order-badge' + (n.order === 1 ? ' is-next' : ''),
        cx, cy, r: 11,
      }, g);
      const t = el('text', {
        class: 'order-num' + (n.order === 1 ? ' is-next' : ''),
        x: cx, y: cy + 4, 'text-anchor': 'middle',
      }, g);
      t.textContent = n.order;
    }

    // 概念解説動画（Veo）がキャッシュ済みのノードには再生ボタンを出す。
    // 未生成のものにはボタンを出さない。押した瞬間に課金が走る作りにしないため、
    // 生成は明示的な操作（サーバー側の generate=true）に限定している。
    if (videoState[n.id] && videoState[n.id].available) {
      const bx = 14, by = NODE_H - 22;
      const btn = el('g', { class: 'play-btn', 'data-node': n.id }, g);
      el('circle', { cx: bx + 7, cy: by + 1, r: 9 }, btn);
      el('path', { d: `M ${bx + 4} ${by - 4} L ${bx + 12} ${by + 1} L ${bx + 4} ${by + 6} Z`, class: 'play-tri' }, btn);
      const lbl = el('text', { class: 'play-label', x: bx + 21, y: by + 5 }, btn);
      lbl.textContent = '解説動画';
      btn.style.cursor = 'pointer';
      btn.addEventListener('click', (ev) => {
        ev.stopPropagation();
        openVideo(n);
      });
      // 再生ボタンと重なるのでメタ情報を右へ寄せる
      g.querySelector('.node-meta').setAttribute('x', bx + 78);
    }

    const tip = el('title', {}, g);
    tip.textContent = n.summary ? `${n.title}\n${n.summary}` : n.title;
  }

  // 光らせた枠は少し経ったら戻す
  if (changed.size) {
    setTimeout(() => {
      svg.querySelectorAll('.node.flash').forEach(node => node.classList.remove('flash'));
    }, 1800);
  }

  prevSignature = new Map(view.nodes.map(n => [n.id, signature(n)]));
  firstPaint = false;
}

/** SVG は自動改行しないので、文字数で 2 行までに畳む。 */
function wrap(textEl, str, perLine, x, y, lineHeight) {
  const lines = [];
  for (let i = 0; i < str.length && lines.length < 2; i += perLine) {
    lines.push(str.slice(i, i + perLine));
  }
  if (str.length > perLine * 2) {
    lines[1] = lines[1].slice(0, perLine - 1) + '…';
  }
  lines.forEach((line, i) => {
    const t = document.createElementNS(SVG_NS, 'tspan');
    t.setAttribute('x', x);
    t.setAttribute('y', y + i * lineHeight);
    t.textContent = line;
    textEl.appendChild(t);
  });
}

/* ------------------------------------------------------- リアルタイム購読 */

function connect() {
  const es = new EventSource(`/api/curricula/${CID}/stream`);

  es.onopen = () => {
    connBadge.textContent = 'Firestore 購読中';
    connBadge.className = 'conn conn-on';
  };

  es.onmessage = (ev) => {
    const view = JSON.parse(ev.data);
    if (view.error) { console.warn('stream error', view.error); return; }
    render(view);
  };

  es.onerror = () => {
    connBadge.textContent = '再接続中…';
    connBadge.className = 'conn conn-off';
  };
}

/* ---------------------------------------------------------------- 対話 */

function addMessage(role, text, tags) {
  const wrapEl = document.createElement('div');
  wrapEl.className = `msg ${role}`;

  const who = document.createElement('div');
  who.className = 'who';
  who.textContent = role === 'user' ? 'あなた' : 'CurricuShift';
  wrapEl.appendChild(who);

  const body = document.createElement('div');
  body.className = 'body';
  body.textContent = text;
  wrapEl.appendChild(body);

  if (tags && tags.length) {
    const box = document.createElement('div');
    box.className = 'tags';
    for (const t of tags) {
      const s = document.createElement('span');
      s.className = `tag ${t.kind || ''}`;
      s.textContent = t.label;
      box.appendChild(s);
    }
    wrapEl.appendChild(box);
  }

  logBox.appendChild(wrapEl);
  logBox.scrollTop = logBox.scrollHeight;
  return wrapEl;
}

function setBusy(busy) {
  sendBtn.disabled = busy;
  input.disabled = busy;
  seedBtn.disabled = busy;
  suggest.querySelectorAll('button').forEach(b => { b.disabled = busy; });
}

async function send(utterance) {
  if (!utterance.trim()) return;
  addMessage('user', utterance);
  input.value = '';
  setBusy(true);

  const pending = addMessage('agent', 'カリキュラムを検討しています…');
  pending.classList.add('pending');

  try {
    const res = await fetch(`/api/curricula/${CID}/chat`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ utterance }),
    });
    const data = await res.json();
    pending.remove();

    if (!res.ok) {
      addMessage('agent', data.detail || '処理に失敗しました。');
      return;
    }

    const tags = [
      { label: data.mutation_type, kind: data.mutated ? 'mutated' : 'nochange' },
      { label: `trigger: ${data.trigger}` },
    ];
    if (data.mutated) {
      tags.push({ label: `ノード ${data.node_count_before} → ${data.node_count_after}` });
      tags.push({ label: `変更 ${data.changed_node_ids.length} 件` });
    }
    addMessage('agent', data.message, tags);
  } catch (err) {
    pending.remove();
    addMessage('agent', `通信に失敗しました: ${err}`);
  } finally {
    setBusy(false);
    input.focus();
  }
}

form.addEventListener('submit', (e) => {
  e.preventDefault();
  send(input.value);
});

input.addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
    e.preventDefault();
    send(input.value);
  }
});

suggest.addEventListener('click', (e) => {
  const btn = e.target.closest('button[data-u]');
  if (btn) send(btn.dataset.u);
});

seedBtn.addEventListener('click', async () => {
  setBusy(true);
  seedBtn.textContent = '初期化中…';
  try {
    await fetch(`/api/curricula/${CID}/seed`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ scenario: 'cooking' }),
    });
    logBox.innerHTML = '';
    firstPaint = true;
    prevSignature = new Map();
    addMessage('agent', 'デモ用のカリキュラムを読み込みました。左のロードマップに対して、学習中に感じたことを書いてみてください。');
  } finally {
    seedBtn.textContent = 'デモを初期化';
    setBusy(false);
  }
});

/* ------------------------------------- 資料投入 → 逆質問 → カリキュラム生成 */

const ob = document.getElementById('onboarding');
const obTitle = document.getElementById('ob-title');
const obSub = document.getElementById('ob-sub');
const drop = document.getElementById('drop');
const picker = document.getElementById('picker');
const fileList = document.getElementById('filelist');
const btnIngest = document.getElementById('ob-ingest');
const btnBuild = document.getElementById('ob-build');
const findingsBox = document.getElementById('findings');
const questionsBox = document.getElementById('questions');
const loadingMsg = document.getElementById('loading-msg');

let picked = [];
let askedQuestions = [];

function obStep(name) {
  for (const id of ['drop', 'loading', 'ask']) {
    document.getElementById(`ob-step-${id}`).classList.toggle('hidden', id !== name);
  }
}

function openOnboarding() {
  picked = [];
  askedQuestions = [];
  fileList.innerHTML = '';
  findingsBox.innerHTML = '';
  questionsBox.innerHTML = '';
  btnIngest.disabled = true;
  btnBuild.disabled = true;
  obTitle.textContent = '手元の資料をまとめて渡してください';
  obSub.textContent = '形式はバラバラで構いません。PDF・手書きノートの写真・音声メモ・記事、何でも一緒に入れてください。';
  obStep('drop');
  ob.classList.remove('hidden');
}

function renderPicked() {
  fileList.innerHTML = '';
  for (const f of picked) {
    const li = document.createElement('li');
    const kb = Math.max(1, Math.round(f.size / 1024));
    li.innerHTML = `<span class="fn"></span><span class="fs">${kb} KB</span>`;
    li.querySelector('.fn').textContent = f.name;
    fileList.appendChild(li);
  }
  btnIngest.disabled = picked.length === 0;
  btnIngest.textContent = picked.length
    ? `${picked.length} 件の資料を読み込む`
    : '資料を読み込む';
}

picker.addEventListener('change', () => {
  picked = [...picker.files];
  renderPicked();
});

['dragenter', 'dragover'].forEach(ev => drop.addEventListener(ev, e => {
  e.preventDefault();
  drop.classList.add('over');
}));
['dragleave', 'drop'].forEach(ev => drop.addEventListener(ev, e => {
  e.preventDefault();
  drop.classList.remove('over');
}));
drop.addEventListener('drop', e => {
  picked = [...e.dataTransfer.files];
  renderPicked();
});

btnIngest.addEventListener('click', async () => {
  obStep('loading');
  loadingMsg.textContent = '資料を横断して読み込んでいます…';

  const fd = new FormData();
  for (const f of picked) fd.append('files', f, f.name);

  try {
    const res = await fetch(`/api/curricula/${CID}/ingest`, { method: 'POST', body: fd });
    const data = await res.json();
    if (!res.ok) {
      obStep('drop');
      alert(data.detail || '読み込みに失敗しました');
      return;
    }
    renderFindings(data);
    obStep('ask');
  } catch (err) {
    obStep('drop');
    alert(`読み込みに失敗しました: ${err}`);
  }
});

/** 資料間で見つかった対応関係と、逆質問を描く。 */
function renderFindings(data) {
  obTitle.textContent = `${data.source_count} 件の資料を読みました`;
  obSub.textContent = '語彙が違うために検索では結びつかない対応関係が見つかりました。';

  findingsBox.innerHTML = '';
  const gaps = (data.cross_references || []).filter(x => x.vocabulary_gap);
  for (const x of gaps.slice(0, 3)) {
    const card = document.createElement('div');
    card.className = 'finding';
    card.innerHTML = `
      <p class="rel"></p>
      <div class="pair">
        <div class="side"><span class="src"></span><q></q></div>
        <span class="link">≒</span>
        <div class="side"><span class="src"></span><q></q></div>
      </div>`;
    card.querySelector('.rel').textContent = x.relation;
    const sides = card.querySelectorAll('.side');
    sides[0].querySelector('.src').textContent = `${x.left.source} / ${x.left.locator}`;
    sides[0].querySelector('q').textContent = x.left.quote;
    sides[1].querySelector('.src').textContent = `${x.right.source} / ${x.right.locator}`;
    sides[1].querySelector('q').textContent = x.right.quote;
    findingsBox.appendChild(card);
  }

  askedQuestions = data.questions || [];
  questionsBox.innerHTML = '';
  askedQuestions.forEach((q, i) => {
    const box = document.createElement('div');
    box.className = 'question';

    const h = document.createElement('p');
    h.className = 'qtext';
    h.textContent = q.text;
    box.appendChild(h);

    if (q.evidence && q.evidence.length) {
      const ev = document.createElement('ul');
      ev.className = 'evidence';
      for (const e of q.evidence) {
        const li = document.createElement('li');
        li.innerHTML = `<span class="src"></span><q></q>`;
        li.querySelector('.src').textContent = `${e.source} / ${e.locator}`;
        li.querySelector('q').textContent = e.quote;
        ev.appendChild(li);
      }
      box.appendChild(ev);
    }

    const opts = document.createElement('div');
    opts.className = 'options';
    for (const o of (q.options || [])) {
      const b = document.createElement('button');
      b.type = 'button';
      b.textContent = o;
      b.addEventListener('click', () => {
        opts.querySelectorAll('button').forEach(x => x.classList.remove('sel'));
        b.classList.add('sel');
        free.value = '';
        q.__answer = o;
        btnBuild.disabled = !askedQuestions.some(x => x.__answer);
      });
      opts.appendChild(b);
    }
    box.appendChild(opts);

    const free = document.createElement('textarea');
    free.rows = 2;
    free.className = 'freetext';
    free.placeholder = '自分の言葉で答える（任意）';
    free.addEventListener('input', () => {
      if (free.value.trim()) {
        opts.querySelectorAll('button').forEach(x => x.classList.remove('sel'));
        q.__answer = free.value.trim();
      } else {
        delete q.__answer;
      }
      btnBuild.disabled = !askedQuestions.some(x => x.__answer);
    });
    box.appendChild(free);

    questionsBox.appendChild(box);
  });
}

btnBuild.addEventListener('click', async () => {
  obStep('loading');
  loadingMsg.textContent = 'あなたの回答に合わせてカリキュラムを組んでいます…';

  const answers = askedQuestions
    .filter(q => q.__answer)
    .map(q => ({ question: q.text, answer: q.__answer }));

  try {
    const res = await fetch(`/api/curricula/${CID}/build`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ answers }),
    });
    const data = await res.json();
    if (!res.ok) {
      obStep('ask');
      alert(data.detail || 'カリキュラムの生成に失敗しました');
      return;
    }
    // グラフの描画は SSE が担当する。ここでは閉じるだけ。
    ob.classList.add('hidden');
    logBox.innerHTML = '';
    firstPaint = true;
    prevSignature = new Map();
    await refreshVideoState();
    addMessage('agent', data.ordering_rationale, [
      { label: `${data.node_count} ノード` },
      { label: `persona: ${data.persona}` },
    ]);
  } catch (err) {
    obStep('ask');
    alert(`生成に失敗しました: ${err}`);
  }
});

document.getElementById('onboard').addEventListener('click', openOnboarding);
document.getElementById('ob-close').addEventListener('click', () => ob.classList.add('hidden'));

/* ------------------------------------------------------------- 起動 */

(async function boot() {
  await refreshVideoState();
  try {
    const res = await fetch(`/api/curricula/${CID}/graph`);
    if (res.ok) render(await res.json());
    else emptyBox.classList.remove('hidden');
  } catch (_) {
    emptyBox.classList.remove('hidden');
  }
  connect();
})();
