/* CurricuShift AI — 画面ロジック
 *
 * 設計上の要点:
 *
 * 1. 会話がすべての入口になる。
 *    資料の投入も、逆質問への回答も、学習中の不満も、同じ会話の中で起きる。
 *    フォームやウィザードに切り出すと「入力欄に記入する作業」になってしまい、
 *    協調パートナーではなくなる。
 *
 * 2. グラフの再描画は SSE 経由で届く Firestore の書き込みイベントだけが駆動する。
 *    チャットAPIのレスポンスでは一切描画しない。
 *    こうしておくと「エージェントが『変更しました』と言ったのにグラフが動かない」
 *    という状態が原理的に起こらない。画面でノードが動いたことが、そのまま
 *    Firestore が書き換わった証拠になる。
 */

const CID = new URLSearchParams(location.search).get('c') || 'demo';

const NODE_W = 264;
const NODE_H = 88;
const GAP_X = 30;
const GAP_Y = 82;
const PAD = 32;
const REF_GAP = 64;

// カード内の余白と、順序バッジのために空けておく幅。
// ここを確保しないとタイトルがバッジの下に潜り込む。
const PAD_X = 16;
const BADGE_W = 34;
const TITLE_MAX_LINES = 2;

const SVG_NS = 'http://www.w3.org/2000/svg';

const NODE_TYPE_JA = {
  concept: '直感的理解',
  theory: '理論',
  hands_on: '実践',
  project: '統合課題',
  application: '応用',
  quiz: '確認',
};
const DIFFICULTY_JA = { easy: 'やさしい', medium: 'ふつう', hard: '手ごわい' };

const svg = document.getElementById('canvas');
const stageEmpty = document.getElementById('stage-empty');
const counters = document.getElementById('counters');
const legendBox = document.getElementById('legend');
const logBox = document.getElementById('log');
const form = document.getElementById('form');
const input = document.getElementById('input');
const sendBtn = document.getElementById('send');
const attachBtn = document.getElementById('attach');
const picker = document.getElementById('picker');
const connBadge = document.getElementById('conn');
const dropVeil = document.getElementById('dropveil');
const stagedBox = document.getElementById('staged');
const diffBox = document.getElementById('diff');

/** 送信ボタンを押すまで待機している添付ファイル。 */
let staged = [];

/** 会話の段階。何を待っているかで入力の扱いが変わる。 */
let phase = 'idle';        // idle | ingesting | asking | building | active
let pendingQuestions = []; // 逆質問と、その回答
let lastView = null;

let prevSignature = new Map();
let firstPaint = true;
let videoState = {};

/* ===================================================================
   会話
   =================================================================== */

function scrollLog() {
  logBox.scrollTop = logBox.scrollHeight;
}

function addMsg(role, opts = {}) {
  const wrap = document.createElement('div');
  wrap.className = `msg ${role}`;

  if (role === 'agent') {
    const av = document.createElement('span');
    av.className = 'avatar';
    wrap.appendChild(av);
  }

  const col = document.createElement('div');
  col.className = 'col';
  wrap.appendChild(col);

  if (opts.text) {
    const body = document.createElement('div');
    body.className = 'body';
    body.textContent = opts.text;
    col.appendChild(body);
  }

  logBox.appendChild(wrap);
  scrollLog();
  return { wrap, col };
}

/** 「…」の思考中表示。返り値を remove() で消す。 */
function addThinking(label) {
  const { wrap, col } = addMsg('agent');
  const body = document.createElement('div');
  body.className = 'body thinking';
  body.innerHTML = `<span class="dots"><i></i><i></i><i></i></span><span class="tlabel"></span>`;
  body.querySelector('.tlabel').textContent = label;
  col.appendChild(body);
  scrollLog();
  return wrap;
}

/** 選択肢のチップ。押すとその場で回答として送られる。 */
function addChoices(col, options, onPick) {
  const box = document.createElement('div');
  box.className = 'choices';
  for (const o of options) {
    const b = document.createElement('button');
    b.type = 'button';
    b.textContent = o;
    b.addEventListener('click', () => {
      box.querySelectorAll('button').forEach(x => { x.disabled = true; });
      b.classList.add('sel');
      onPick(o);
    });
    box.appendChild(b);
  }
  col.appendChild(box);
  scrollLog();
  return box;
}

function addTags(col, tags) {
  if (!tags || !tags.length) return;
  const box = document.createElement('div');
  box.className = 'tags';
  for (const t of tags) {
    const s = document.createElement('span');
    s.className = `tag ${t.kind || ''}`;
    s.textContent = t.label;
    box.appendChild(s);
  }
  col.appendChild(box);
  scrollLog();
}

/** 資料間の対応関係カード。会話の中に差し込む。 */
function addFindings(col, gaps) {
  if (!gaps.length) return;
  const head = document.createElement('p');
  head.className = 'finding-head';
  head.textContent = '語彙が違うので検索では結びつかない箇所が見つかりました。';
  col.appendChild(head);

  for (const x of gaps.slice(0, 3)) {
    const card = document.createElement('div');
    card.className = 'finding';
    card.innerHTML = `
      <div class="side"><span class="src"></span><q></q></div>
      <div class="link">≒</div>
      <div class="side"><span class="src"></span><q></q></div>
      <p class="rel"></p>`;
    const sides = card.querySelectorAll('.side');
    sides[0].querySelector('.src').textContent = `${x.left.source} / ${x.left.locator}`;
    sides[0].querySelector('q').textContent = x.left.quote;
    sides[1].querySelector('.src').textContent = `${x.right.source} / ${x.right.locator}`;
    sides[1].querySelector('q').textContent = x.right.quote;
    card.querySelector('.rel').textContent = x.relation;
    col.appendChild(card);
  }
  scrollLog();
}

/** 会話の中に置くドロップ枠。 */
function addDropInvite(col) {
  const zone = document.createElement('button');
  zone.type = 'button';
  zone.className = 'inline-drop';
  zone.innerHTML = `
    <span class="idrop-icon"></span>
    <span class="idrop-main">資料をここに落とす、またはクリックして選ぶ</span>
    <span class="idrop-sub">PDF / 画像 / 音声 / テキスト、混ざっていて構いません</span>`;
  zone.addEventListener('click', () => picker.click());
  col.appendChild(zone);
  scrollLog();
  return zone;
}

/* ===================================================================
   会話の流れ
   =================================================================== */

function setBusy(busy) {
  sendBtn.disabled = busy;
  input.disabled = busy;
  attachBtn.disabled = busy;
}

function greet() {
  phase = 'idle';
  const { col } = addMsg('agent', {
    text: 'こんにちは。学習カリキュラムを一緒に作るパートナーです。\n'
        + 'まず、手元にある資料をまとめて渡してください。'
        + '講義PDF、走り書きのメモ、撮っただけの板書写真、聞き返していない音声メモ。'
        + '整理されていなくて構いません。散らかったままの方が、むしろ手がかりが多く残っています。',
  });
  addDropInvite(col);
}

function recap(view) {
  phase = 'active';
  const { col } = addMsg('agent', {
    text: `「${view.title}」の続きですね。\n`
        + '学習中に感じたことを何でも書いてください。'
        + '難しすぎる、もう知っている、締切ができた——そう伝えてもらえれば、'
        + '左の地図そのものを組み替えます。',
  });
  addChoices(col, [
    'この章は難しすぎる',
    'ここはもう知っている',
    '締切ができた',
    '目的が変わった',
  ], (o) => {
    const map = {
      'この章は難しすぎる': '今の理論のところ、分量が重くて心が折れそうです。もっと噛み砕いてほしい。',
      'ここはもう知っている': 'その分野は仕事で毎日扱っているので、説明は不要です。',
      '締切ができた': '来週までに間に合わせないといけなくなりました。',
      '目的が変わった': '理論の深掘りはいいので、人に説明する練習を早めにやりたいです。',
    };
    sendUtterance(map[o] || o);
  });
}

async function uploadFiles(files, note = '') {
  if (!files.length) return;
  if (phase === 'ingesting' || phase === 'building') return;

  // ユーザー側の発言として、渡した資料を並べる
  const { col } = addMsg('user', { text: note || 'これが手元にある資料です。' });
  const box = document.createElement('div');
  box.className = 'attachments';
  for (const f of files) {
    const chip = document.createElement('span');
    chip.className = 'file-chip';
    chip.innerHTML = `<i class="ft"></i><span class="fn"></span><span class="fs"></span>`;
    chip.querySelector('.ft').textContent = kindIcon(f.name);
    chip.querySelector('.fn').textContent = f.name;
    chip.querySelector('.fs').textContent = `${Math.max(1, Math.round(f.size / 1024))} KB`;
    box.appendChild(chip);
  }
  col.appendChild(box);
  scrollLog();

  phase = 'ingesting';
  setBusy(true);
  const thinking = addThinking('資料を横断して読んでいます。要約ではなく、資料どうしの関係を探しています…');

  const fd = new FormData();
  for (const f of files) fd.append('files', f, f.name);

  try {
    const res = await fetch(`/api/curricula/${CID}/ingest`, { method: 'POST', body: fd });
    const data = await res.json();
    thinking.remove();

    if (!res.ok) {
      addMsg('agent', { text: data.detail || '資料の読み込みに失敗しました。もう一度試してください。' });
      phase = 'idle';
      return;
    }
    presentFindings(data);
  } catch (err) {
    thinking.remove();
    addMsg('agent', { text: `資料の読み込みに失敗しました: ${err}` });
    phase = 'idle';
  } finally {
    setBusy(false);
  }
}

function presentFindings(data) {
  const gaps = (data.cross_references || []).filter(x => x.vocabulary_gap);

  const { col } = addMsg('agent', {
    text: `${data.source_count} 件の資料を読みました。`,
  });
  addFindings(col, gaps);

  if (data.learner_signals && data.learner_signals.length) {
    const p = document.createElement('p');
    p.className = 'signals';
    p.textContent = data.learner_signals[0];
    col.appendChild(p);
  }

  pendingQuestions = (data.questions || []).map(q => ({ ...q, answer: null }));
  if (!pendingQuestions.length) {
    buildCurriculum();
    return;
  }
  phase = 'asking';
  askNext();
}

function askNext() {
  const q = pendingQuestions.find(x => !x.answer);
  if (!q) { buildCurriculum(); return; }

  const { col } = addMsg('agent', { text: q.text });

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
    col.appendChild(ev);
  }

  if (q.options && q.options.length) {
    addChoices(col, q.options, (picked) => {
      addMsg('user', { text: picked });
      q.answer = picked;
      askNext();
    });
  }
  scrollLog();
}

async function buildCurriculum() {
  phase = 'building';
  setBusy(true);
  const thinking = addThinking('あなたの答えに合わせて、学習の順序を組み立てています…');

  const answers = pendingQuestions.filter(q => q.answer)
    .map(q => ({ question: q.text, answer: q.answer }));

  try {
    const res = await fetch(`/api/curricula/${CID}/build`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ answers }),
    });
    const data = await res.json();
    thinking.remove();

    if (!res.ok) {
      addMsg('agent', { text: data.detail || 'カリキュラムの生成に失敗しました。' });
      phase = 'asking';
      return;
    }

    firstPaint = true;
    prevSignature = new Map();
    await refreshVideoState();

    // グラフの描画は SSE が担当する。ここでは会話だけ進める。
    const { col } = addMsg('agent', {
      text: `「${data.title}」として組みました。左の地図をご覧ください。\n\n${data.ordering_rationale}`,
    });
    addTags(col, [
      { label: `${data.node_count} ステップ` },
      { label: `傾向: ${personaJa(data.persona)}` },
    ]);

    const { col: col2 } = addMsg('agent', {
      text: '進めながら、感じたことをそのまま書いてください。地図の方を作り変えます。',
    });
    addChoices(col2, ['この章は難しすぎる', 'ここはもう知っている', '締切ができた'], (o) => {
      const map = {
        'この章は難しすぎる': '今の理論のところ、分量が重くて心が折れそうです。もっと噛み砕いてほしい。',
        'ここはもう知っている': 'その分野は仕事で毎日扱っているので、説明は不要です。',
        '締切ができた': '来週までに間に合わせないといけなくなりました。',
      };
      sendUtterance(map[o] || o);
    });

    phase = 'active';
  } catch (err) {
    thinking.remove();
    addMsg('agent', { text: `生成に失敗しました: ${err}` });
    phase = 'asking';
  } finally {
    setBusy(false);
  }
}

async function sendUtterance(text) {
  if (!text.trim()) return;

  // 逆質問に答えている途中なら、自由記述もその回答として扱う
  if (phase === 'asking') {
    const q = pendingQuestions.find(x => !x.answer);
    if (q) {
      addMsg('user', { text });
      q.answer = text;
      askNext();
      return;
    }
  }

  if (phase !== 'active') {
    addMsg('user', { text });
    addMsg('agent', {
      text: 'まだカリキュラムがありません。先に資料を渡してください（左下の ＋ から追加できます）。',
    });
    return;
  }

  addMsg('user', { text });
  setBusy(true);
  const thinking = addThinking('地図を組み替えるべきか考えています…');

  try {
    const res = await fetch(`/api/curricula/${CID}/chat`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ utterance: text }),
    });
    const data = await res.json();
    thinking.remove();

    if (!res.ok) {
      addMsg('agent', { text: data.detail || '処理に失敗しました。' });
      return;
    }

    const { col } = addMsg('agent', { text: data.message });
    const tags = [{
      label: data.mutated ? MUTATION_JA[data.mutation_type] || data.mutation_type : '構造は変えていません',
      kind: data.mutated ? 'mutated' : 'nochange',
    }];
    if (data.mutated) {
      if (data.node_count_before !== data.node_count_after) {
        tags.push({ label: `${data.node_count_before} → ${data.node_count_after} ステップ` });
      }
      tags.push({ label: `${data.changed_node_ids.length} 箇所を更新` });
    }
    addTags(col, tags);

    // 見せ場の数秒だけ、地図の側で変化を語る
    if (data.mutated) startSpotlight(data);
  } catch (err) {
    thinking.remove();
    addMsg('agent', { text: `通信に失敗しました: ${err}` });
  } finally {
    setBusy(false);
    input.focus();
  }
}

/* --------------------------------------------- 変化のスポットライト（B案）
 *
 * 通常は A の配置（左に地図・右に会話）のまま。
 * 変異が起きた瞬間だけ、変わっていないノードを沈め、変わったノードを立たせ、
 * 「何がどう変わったか」を地図の上で語る。
 *
 * 会話と地図で視線が往復する A の弱点を、見せ場の数秒だけ B の強さで補う。
 */

let spotlight = null;
let spotlightTimer = null;

function startSpotlight(data) {
  spotlight = {
    type: data.mutation_type,
    label: MUTATION_JA[data.mutation_type] || data.mutation_type,
    message: data.message,
    before: data.node_count_before,
    after: data.node_count_after,
    changed: new Set(data.changed_node_ids || []),
  };
  applySpotlight();
  clearTimeout(spotlightTimer);
  spotlightTimer = setTimeout(endSpotlight, 7000);
}

function endSpotlight() {
  spotlight = null;
  clearTimeout(spotlightTimer);
  diffBox.classList.add('hidden');
  diffBox.innerHTML = '';
  svg.querySelectorAll('.node').forEach(g => g.classList.remove('dim', 'spot'));
}

/** 現在の DOM にスポットライトを反映する。SSE の再描画後にも呼ばれる。 */
function applySpotlight() {
  if (!spotlight) return;

  svg.querySelectorAll('.node').forEach(g => {
    const id = g.getAttribute('data-id');
    const hit = spotlight.changed.has(id);
    g.classList.toggle('dim', !hit);
    g.classList.toggle('spot', hit);
  });

  const titles = [...svg.querySelectorAll('.node.spot')]
    .map(g => g.getAttribute('aria-label')).filter(Boolean);

  diffBox.innerHTML = '';
  const kicker = document.createElement('div');
  kicker.className = 'diff-kicker';
  kicker.textContent = 'STRUCTURE CHANGED';
  diffBox.appendChild(kicker);

  const h = document.createElement('div');
  h.className = 'diff-title';
  h.textContent = spotlight.label;
  diffBox.appendChild(h);

  const p = document.createElement('p');
  p.className = 'diff-msg';
  p.textContent = spotlight.message;
  diffBox.appendChild(p);

  if (spotlight.before !== spotlight.after) {
    const c = document.createElement('div');
    c.className = 'diff-count';
    c.innerHTML = `<span class="was"></span><span class="arrow">→</span><span class="now"></span>`;
    c.querySelector('.was').textContent = `${spotlight.before} ステップ`;
    c.querySelector('.now').textContent = `${spotlight.after} ステップ`;
    diffBox.appendChild(c);
  }

  if (titles.length) {
    const ul = document.createElement('ul');
    ul.className = 'diff-list';
    for (const t of titles.slice(0, 4)) {
      const li = document.createElement('li');
      li.textContent = t;
      ul.appendChild(li);
    }
    if (titles.length > 4) {
      const li = document.createElement('li');
      li.className = 'more';
      li.textContent = `ほか ${titles.length - 4} 件`;
      ul.appendChild(li);
    }
    diffBox.appendChild(ul);
  }

  const close = document.createElement('button');
  close.type = 'button';
  close.className = 'diff-close';
  close.textContent = '閉じる';
  close.addEventListener('click', endSpotlight);
  diffBox.appendChild(close);

  diffBox.classList.remove('hidden');
}

const MUTATION_JA = {
  NODE_SPLIT: 'ステップを分割しました',
  PREREQ_REWIRE: '順序をつなぎ替えました',
  DEMOTE_TO_REFERENCE: '必須経路から外しました',
  PROMOTE_PRIORITY: '優先順位を繰り上げました',
  NO_CHANGE: '構造は変えていません',
};

function personaJa(p) {
  return {
    practice_first: '手を動かしてから理解する',
    theory_first: '原理を押さえてから進む',
    visual: '図解で理解する',
    teaching_oriented: '人に説明することを前提に学ぶ',
    unknown: '未判定',
  }[p] || p;
}

function kindIcon(name) {
  const ext = name.split('.').pop().toLowerCase();
  if (['pdf'].includes(ext)) return 'PDF';
  if (['png', 'jpg', 'jpeg', 'webp', 'gif'].includes(ext)) return 'IMG';
  if (['wav', 'mp3', 'm4a'].includes(ext)) return 'AUD';
  if (['mp4', 'mov'].includes(ext)) return 'VID';
  return 'TXT';
}

/* ===================================================================
   入力
   =================================================================== */

/* ------------------------------------------------------ 添付のステージング */

function renderStaged() {
  stagedBox.innerHTML = '';
  stagedBox.classList.toggle('hidden', staged.length === 0);

  staged.forEach((f, i) => {
    const li = document.createElement('li');
    li.className = 'staged-chip';
    li.innerHTML = `<i class="ft"></i><span class="fn"></span><span class="fs"></span>`;
    li.querySelector('.ft').textContent = kindIcon(f.name);
    li.querySelector('.fn').textContent = f.name;
    li.querySelector('.fs').textContent = `${Math.max(1, Math.round(f.size / 1024))} KB`;

    const rm = document.createElement('button');
    rm.type = 'button';
    rm.className = 'chip-x';
    rm.setAttribute('aria-label', `${f.name} を外す`);
    rm.textContent = '×';
    rm.addEventListener('click', () => { staged.splice(i, 1); renderStaged(); syncSendLabel(); });
    li.appendChild(rm);

    stagedBox.appendChild(li);
  });
}

function addStaged(files) {
  for (const f of files) {
    // 同じファイルを二重に積まない
    if (!staged.some(x => x.name === f.name && x.size === f.size)) staged.push(f);
  }
  renderStaged();
  syncSendLabel();
  input.focus();
}

function syncSendLabel() {
  sendBtn.textContent = staged.length ? `${staged.length} 件を渡す` : '送信';
}

form.addEventListener('submit', (e) => {
  e.preventDefault();
  const v = input.value;
  input.value = '';
  input.style.height = 'auto';

  if (staged.length) {
    const files = staged.slice();
    staged = [];
    renderStaged();
    syncSendLabel();
    uploadFiles(files, v.trim());
    return;
  }
  sendUtterance(v);
});

input.addEventListener('input', () => {
  input.style.height = 'auto';
  input.style.height = Math.min(input.scrollHeight, 140) + 'px';
});

input.addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault();
    form.requestSubmit();
  }
});

attachBtn.addEventListener('click', () => picker.click());
picker.addEventListener('change', () => {
  addStaged([...picker.files]);
  picker.value = '';
});

// 画面のどこにでもドロップできるようにする
let dragDepth = 0;
window.addEventListener('dragenter', (e) => {
  if (!e.dataTransfer || ![...e.dataTransfer.types].includes('Files')) return;
  dragDepth++;
  dropVeil.classList.remove('hidden');
});
window.addEventListener('dragover', (e) => e.preventDefault());
window.addEventListener('dragleave', () => {
  dragDepth = Math.max(0, dragDepth - 1);
  if (!dragDepth) dropVeil.classList.add('hidden');
});
window.addEventListener('drop', (e) => {
  e.preventDefault();
  dragDepth = 0;
  dropVeil.classList.add('hidden');
  // ドロップも一旦ステージに積む。落とした瞬間に走り出すと取り消せない。
  if (e.dataTransfer && e.dataTransfer.files.length) addStaged([...e.dataTransfer.files]);
});

document.getElementById('reset').addEventListener('click', async () => {
  if (!confirm('カリキュラムと会話を消して、最初からやり直しますか？')) return;
  setBusy(true);
  try {
    await fetch(`/api/curricula/${CID}`, { method: 'DELETE' });
    logBox.innerHTML = '';
    pendingQuestions = [];
    firstPaint = true;
    prevSignature = new Map();
    videoState = {};
    greet();
  } finally {
    setBusy(false);
  }
});

/* ===================================================================
   グラフ描画
   =================================================================== */

function el(name, attrs, parent) {
  const node = document.createElementNS(SVG_NS, name);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v !== null && v !== undefined) node.setAttribute(k, v);
  }
  if (parent) parent.appendChild(node);
  return node;
}

/* 文字数で折り返すと、日本語・英数字・記号で1文字あたりの幅が違うため
   実際の描画幅と合わない。カードからはみ出したり、順序バッジの下に
   潜り込んだりする（実際に発生した）。getComputedTextLength() で実測する。 */

let measurer = null;

function measureWidth(str, cls) {
  if (!measurer || !measurer.isConnected) {
    measurer = el('text', { class: cls, x: -9999, y: -9999 }, svg);
  }
  measurer.setAttribute('class', cls);
  measurer.textContent = str;
  return measurer.getComputedTextLength();
}

function fitLines(str, maxWidth, maxLines, cls) {
  const lines = [];
  let rest = str;

  for (let li = 0; li < maxLines && rest; li++) {
    if (measureWidth(rest, cls) <= maxWidth) { lines.push(rest); rest = ''; break; }

    let lo = 1, hi = rest.length, best = 1;
    while (lo <= hi) {
      const mid = (lo + hi) >> 1;
      if (measureWidth(rest.slice(0, mid), cls) <= maxWidth) { best = mid; lo = mid + 1; }
      else { hi = mid - 1; }
    }
    if (li === maxLines - 1) {
      let cut = best;
      while (cut > 1 && measureWidth(rest.slice(0, cut) + '…', cls) > maxWidth) cut--;
      lines.push(rest.slice(0, cut) + '…');
      rest = '';
    } else {
      lines.push(rest.slice(0, best));
      rest = rest.slice(best);
    }
  }
  return lines;
}

function drawLines(parent, lines, cls, x, y, lineHeight) {
  const t = el('text', { class: cls, x, y }, parent);
  lines.forEach((line, i) => {
    const span = document.createElementNS(SVG_NS, 'tspan');
    span.setAttribute('x', x);
    span.setAttribute('y', y + i * lineHeight);
    span.textContent = line;
    t.appendChild(span);
  });
  return t;
}

function layout(view) {
  const mainNodes = view.nodes.filter(n => !n.is_reference);
  const refNodes = view.nodes.filter(n => n.is_reference);

  const layers = new Map();
  for (const n of mainNodes) {
    if (!layers.has(n.layer)) layers.set(n.layer, []);
    layers.get(n.layer).push(n);
  }
  const layerKeys = [...layers.keys()].sort((a, b) => a - b);
  const widest = Math.max(1, ...layerKeys.map(k => layers.get(k).length), refNodes.length);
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

  const height = (refNodes.length
    ? refY + NODE_H
    : PAD + mainRows * (NODE_H + GAP_Y) - GAP_Y) + PAD;
  return { pos, width: contentW + PAD * 2, height, refY, hasRefs: refNodes.length > 0 };
}

function edgePath(a, b) {
  const x1 = a.x + NODE_W / 2, y1 = a.y + NODE_H;
  const x2 = b.x + NODE_W / 2, y2 = b.y;
  const mid = (y1 + y2) / 2;
  return `M ${x1} ${y1} C ${x1} ${mid}, ${x2} ${mid}, ${x2} ${y2}`;
}

function signature(n) {
  // order を含める。PROMOTE_PRIORITY は層を動かさないことがあるため、
  // order を見ていないと「変わったノード」として検出できない。
  return [n.status, n.layer, n.index, n.order, n.prereqs.join('|')].join('/');
}

function render(view) {
  lastView = view;

  const hasNodes = view.nodes.length > 0;
  document.getElementById('cur-title').textContent =
    hasNodes ? (view.title || '(無題)') : 'まだカリキュラムはありません';
  document.getElementById('cur-goal').textContent = hasNodes ? (view.goal || '') : '';

  const mainNodes = view.nodes.filter(n => !n.is_reference);
  const refNodes = view.nodes.filter(n => n.is_reference);
  counters.classList.toggle('hidden', !hasNodes);
  document.getElementById('count-main').textContent = mainNodes.length;
  document.getElementById('count-ref').textContent = refNodes.length;
  document.getElementById('ref-counter').classList.toggle('hidden', refNodes.length === 0);
  document.getElementById('count-min').textContent =
    mainNodes.reduce((s, n) => s + (n.minutes || 0), 0);

  stageEmpty.classList.toggle('hidden', hasNodes);
  renderLegend(view);

  if (!hasNodes) {
    svg.innerHTML = '';
    prevSignature = new Map();
    return;
  }

  const { pos, width, height, refY, hasRefs } = layout(view);

  // 変化したノードを拾う（初回描画では光らせない）
  const changed = new Set();
  for (const n of view.nodes) {
    const sig = signature(n);
    const before = prevSignature.get(n.id);
    if (!firstPaint && before !== sig) changed.add(n.id);
  }

  svg.innerHTML = '';
  measurer = null;

  // 画面に収まるよう自動でスケールする。小さくなりすぎる場合だけスクロールに切り替える。
  const wrapEl = document.querySelector('.canvas-wrap');
  const availW = wrapEl.clientWidth - 8;
  const availH = wrapEl.clientHeight - 8;
  const scale = Math.min(1, availW / width, availH / height);
  svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
  svg.setAttribute('preserveAspectRatio', 'xMidYMid meet');
  if (scale >= 0.62) {
    svg.setAttribute('width', '100%');
    svg.setAttribute('height', '100%');
    wrapEl.style.overflow = 'hidden';
  } else {
    svg.setAttribute('width', Math.round(width * 0.62));
    svg.setAttribute('height', Math.round(height * 0.62));
    wrapEl.style.overflow = 'auto';
  }

  if (hasRefs) {
    const y = refY - REF_GAP / 2;
    el('line', { class: 'lane-rule', x1: PAD, y1: y, x2: width - PAD, y2: y }, svg);
    el('text', { class: 'lane-label', x: PAD, y: y - 9 }, svg)
      .textContent = '参照資料（必須経路から外れたもの）';
  }

  const gEdges = el('g', {}, svg);
  for (const e of view.edges) {
    const a = pos.get(e.from), b = pos.get(e.to);
    if (!a || !b) continue;
    el('path', { class: 'edge', d: edgePath(a, b) }, gEdges);
  }

  const byId = Object.fromEntries(view.nodes.map(n => [n.id, n]));

  for (const n of view.nodes) {
    const p = pos.get(n.id);
    if (!p) continue;

    const g = el('g', {
      class: 'node' + (n.is_reference ? ' is-ref' : '') + (changed.has(n.id) ? ' flash' : ''),
      transform: `translate(${p.x} ${p.y})`,
      'data-id': n.id,
      tabindex: '0', role: 'button', 'aria-label': n.title,
    }, svg);

    el('rect', { class: 'node-card', width: NODE_W, height: NODE_H, rx: 12 }, g);
    el('rect', {
      class: 'node-accent', width: 4, height: NODE_H - 24, x: 0, y: 12, rx: 2,
      fill: n.is_reference ? 'var(--text-faint)' : `var(--t-${n.type})`,
    }, g);

    // 順序バッジを先に置き、その分の幅をタイトルから差し引く
    const hasBadge = !!n.order;
    if (hasBadge) {
      const cx = NODE_W - 21, cy = 21;
      el('circle', { class: 'order-badge' + (n.order === 1 ? ' is-next' : ''), cx, cy, r: 12 }, g);
      const t = el('text', {
        class: 'order-num' + (n.order === 1 ? ' is-next' : ''),
        x: cx, y: cy + 4, 'text-anchor': 'middle',
      }, g);
      t.textContent = n.order;
    }

    const titleW = NODE_W - PAD_X * 2 - (hasBadge ? BADGE_W : 0);
    drawLines(g, fitLines(n.title, titleW, TITLE_MAX_LINES, 'node-title'),
              'node-title', PAD_X, 27, 17);

    const hasVideo = !!(videoState[n.id] && videoState[n.id].available);
    const metaFull = [NODE_TYPE_JA[n.type] || n.type,
                      DIFFICULTY_JA[n.difficulty] || n.difficulty,
                      n.minutes ? `${n.minutes}分` : null].filter(Boolean).join(' · ');
    const metaW = NODE_W - PAD_X * 2 - (hasVideo ? 30 : 0);
    drawLines(g, fitLines(metaFull, metaW, 1, 'node-meta'), 'node-meta', PAD_X, NODE_H - 16, 0);

    if (hasVideo) {
      const cx = NODE_W - 22, cy = NODE_H - 21;
      const btn = el('g', { class: 'play-btn', 'data-node': n.id }, g);
      el('circle', { cx, cy, r: 11 }, btn);
      el('path', {
        class: 'play-tri',
        d: `M ${cx - 3.5} ${cy - 5} L ${cx + 5} ${cy} L ${cx - 3.5} ${cy + 5} Z`,
      }, btn);
      el('title', {}, btn).textContent = '概念解説動画を再生';
      btn.style.cursor = 'pointer';
      btn.addEventListener('click', (ev) => { ev.stopPropagation(); openVideo(n); });
    }

    g.style.cursor = 'pointer';
    g.addEventListener('click', () => openDetail(n, byId));
    g.addEventListener('keydown', (ev) => {
      if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); openDetail(n, byId); }
    });
  }

  if (changed.size) {
    setTimeout(() => {
      svg.querySelectorAll('.node.flash').forEach(node => node.classList.remove('flash'));
    }, 2000);
  }

  // SSE による再描画で DOM が作り直されるので、スポットライトを貼り直す
  applySpotlight();

  prevSignature = new Map(view.nodes.map(n => [n.id, signature(n)]));
  firstPaint = false;
}

/** 実際に使われている種別だけ凡例に出す。 */
function renderLegend(view) {
  legendBox.innerHTML = '';
  if (!view.nodes.length) return;

  const types = [...new Set(view.nodes.filter(n => !n.is_reference).map(n => n.type))];
  for (const t of types) {
    const s = document.createElement('span');
    s.innerHTML = `<i class="sw"></i>`;
    s.querySelector('.sw').style.background = `var(--t-${t})`;
    s.appendChild(document.createTextNode(NODE_TYPE_JA[t] || t));
    legendBox.appendChild(s);
  }
  if (view.nodes.some(n => n.is_reference)) {
    const sep = document.createElement('span');
    sep.className = 'sep';
    legendBox.appendChild(sep);
    const s = document.createElement('span');
    s.innerHTML = `<i class="sw is-ref"></i>`;
    s.appendChild(document.createTextNode('参照資料'));
    legendBox.appendChild(s);
  }
  const hint = document.createElement('span');
  hint.className = 'legend-hint';
  hint.textContent = 'ステップをクリックすると詳細が見られます';
  legendBox.appendChild(hint);
}

let resizeTimer = null;
window.addEventListener('resize', () => {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => { if (lastView) { firstPaint = true; render(lastView); } }, 150);
});

/* ===================================================================
   ノード詳細 / 動画
   =================================================================== */

function closeOverlays() {
  document.querySelectorAll('.overlay').forEach(o => o.remove());
}

function overlay(build) {
  closeOverlays();
  const back = document.createElement('div');
  back.className = 'overlay';
  const box = document.createElement('div');
  box.className = 'overlay-box';
  build(box, () => back.remove());
  back.appendChild(box);
  back.addEventListener('click', (e) => { if (e.target === back) back.remove(); });
  document.addEventListener('keydown', function onKey(e) {
    if (e.key === 'Escape') { back.remove(); document.removeEventListener('keydown', onKey); }
  });
  document.body.appendChild(back);
  return back;
}

function openDetail(node, byId) {
  overlay((box, close) => {
    const head = document.createElement('div');
    head.className = 'ov-head';
    head.innerHTML = `<div><h3></h3><p class="ov-meta"></p></div>`;
    head.querySelector('h3').textContent = node.title;
    head.querySelector('.ov-meta').textContent = [
      NODE_TYPE_JA[node.type] || node.type,
      DIFFICULTY_JA[node.difficulty] || node.difficulty,
      node.minutes ? `${node.minutes}分` : null,
      node.is_reference ? '参照資料（必須経路外）' : null,
      node.order ? `推奨着手順 ${node.order} 番目` : null,
    ].filter(Boolean).join(' · ');

    const btn = document.createElement('button');
    btn.className = 'btn-ghost';
    btn.type = 'button';
    btn.textContent = '閉じる';
    btn.addEventListener('click', close);
    head.appendChild(btn);
    box.appendChild(head);

    const body = document.createElement('div');
    body.className = 'ov-body';

    if (node.summary) {
      const p = document.createElement('p');
      p.className = 'ov-summary';
      p.textContent = node.summary;
      body.appendChild(p);
    }

    // 前提条件は node_id ではなくタイトルで見せる。IDのままでは人が読めない。
    const h = document.createElement('p');
    h.className = 'ov-label';
    h.textContent = 'これを始める前に終えておくステップ';
    body.appendChild(h);

    const ul = document.createElement('ul');
    ul.className = 'ov-prereqs';
    const prereqs = (node.prereqs || []).map(id => byId[id]).filter(Boolean);
    if (!prereqs.length) {
      const li = document.createElement('li');
      li.className = 'none';
      li.textContent = 'なし（いつでも始められます）';
      ul.appendChild(li);
    } else {
      for (const p of prereqs) {
        const li = document.createElement('li');
        li.textContent = p.title;
        ul.appendChild(li);
      }
    }
    body.appendChild(ul);

    if (videoState[node.id] && videoState[node.id].available) {
      const v = document.createElement('button');
      v.className = 'btn-primary';
      v.type = 'button';
      v.textContent = '概念解説動画を見る';
      v.addEventListener('click', () => { close(); openVideo(node); });
      body.appendChild(v);
    }

    box.appendChild(body);
  });
}

function openVideo(node) {
  overlay((box, close) => {
    const head = document.createElement('div');
    head.className = 'ov-head';
    head.innerHTML = `<div><h3></h3><p class="ov-meta"></p></div>`;
    head.querySelector('h3').textContent = node.title;
    head.querySelector('.ov-meta').textContent = node.summary || '';
    const btn = document.createElement('button');
    btn.className = 'btn-ghost';
    btn.type = 'button';
    btn.textContent = '閉じる';
    btn.addEventListener('click', close);
    head.appendChild(btn);
    box.appendChild(head);

    const video = document.createElement('video');
    video.src = `/api/curricula/${CID}/nodes/${encodeURIComponent(node.id)}/video`;
    video.controls = true;
    video.autoplay = true;
    video.loop = true;
    video.playsInline = true;
    box.appendChild(video);

    const foot = document.createElement('p');
    foot.className = 'ov-foot';
    foot.textContent = 'Veo が生成した概念解説アニメーション';
    box.appendChild(foot);
  });
}

/* ===================================================================
   リアルタイム購読
   =================================================================== */

async function refreshVideoState() {
  try {
    const res = await fetch(`/api/curricula/${CID}/videos`);
    if (res.ok) videoState = await res.json();
  } catch (_) { /* 動画が無くても本体は動く */ }
}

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

/* ===================================================================
   起動
   =================================================================== */

(async function boot() {
  await refreshVideoState();
  let view = null;
  try {
    const res = await fetch(`/api/curricula/${CID}/graph`);
    if (res.ok) view = await res.json();
  } catch (_) { /* 未作成 */ }

  if (view && view.nodes.length) {
    render(view);
    recap(view);
  } else {
    render({ title: '', goal: '', nodes: [], edges: [] });
    greet();
  }
  connect();
})();
