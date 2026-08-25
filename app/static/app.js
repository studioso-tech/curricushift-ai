/* Wayfinder — 画面ロジック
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

// フォントを大きくしたぶん、カードも広げる。
// ここを据え置くとタイトルが2行に収まらず、末尾が … で切れてしまう。
const NODE_W = 296;
const NODE_H = 96;
const GAP_X = 32;
const GAP_Y = 86;
const PAD = 32;
const REF_GAP = 68;

// カード内の余白と、順序バッジのために空けておく幅。
// ここを確保しないとタイトルがバッジの下に潜り込む。
const PAD_X = 18;
const BADGE_W = 38;
const TITLE_MAX_LINES = 2;

const SVG_NS = 'http://www.w3.org/2000/svg';

function nodeTypeLabel(type) { return t(`type.${type}`) !== `type.${type}` ? t(`type.${type}`) : type; }
function difficultyLabel(d) { return t(`diff.${d}`) !== `diff.${d}` ? t(`diff.${d}`) : d; }


/** 応答を読む。JSON でなくても落ちないようにする。
 *
 *  サーバーが 500 を返すと本文は素のテキスト（"Internal Server Error"）になる。
 *  res.json() をそのまま呼ぶと SyntaxError になり、画面には
 *  「Unexpected token 'I' ... is not valid JSON」とだけ出て、
 *  本当の原因が学習者にも開発者にも見えなくなる（実際に起きた）。
 */
async function readBody(res) {
  const text = await res.text();
  try {
    return JSON.parse(text);
  } catch (_) {
    return { detail: text.trim().slice(0, 300) || `HTTP ${res.status}` };
  }
}


/* オープニング画面の最低表示時間。
 *
 * この画面はタイマーではなく「カリキュラムが無い間だけ出る」作りなので、
 * 既にカリキュラムがある状態で開くと、地図が描かれた瞬間に消える。
 * 手元では 0.2 秒ほどしか映らず、何が出たのか分からないまま切り替わる。
 *
 * データの取得を遅らせるわけではない。取得は先に進めたまま、
 * 消えるタイミングだけを遅らせる。
 */
const OPENING_MIN_MS = 2600;

const bootAt = performance.now();
let openingDone = false;
let openingTimer = null;
// オープニングを実際に出したか。出していないなら引っ込める演出も要らない。
let openingShown = false;

/** オープニング画面の出し入れ。初回だけ最低表示時間を守る。 */
function setEmptyVisible(show) {
  if (show) {
    clearTimeout(openingTimer);
    openingShown = true;
    stageEmpty.classList.remove('hidden', 'is-leaving');
    return;
  }

  // 既にカリキュラムがある人には、そもそもオープニングを見せない。
  // 最低表示時間を無条件に効かせていたため、地図の上に大きな犬と
  // 「右の会話から始めてください」が2.6秒かぶさっていた（収録で発覚）。
  // 待つ意味があるのは「まだ何も無い」ときだけ。
  if (!openingShown) {
    stageEmpty.classList.add('hidden');
    openingDone = true;
    return;
  }

  const hide = () => {
    openingDone = true;
    // 消える瞬間を見せる。いきなり差し替わると、何かを見落とした感じになる。
    stageEmpty.classList.add('is-leaving');
    openingTimer = setTimeout(() => stageEmpty.classList.add('hidden'), 420);
  };

  if (openingDone) {
    stageEmpty.classList.add('hidden');
    return;
  }

  const remain = OPENING_MIN_MS - (performance.now() - bootAt);
  clearTimeout(openingTimer);
  if (remain <= 0) { hide(); return; }
  openingTimer = setTimeout(hide, remain);
}


/* ===================================================================
   利用者の識別と、生成上限

   認証が無いので、この端末を表す匿名IDを1つ作って持ち回る。
   個人を特定するものではなく、「同じ端末からの使いすぎ」を数えるためだけの値。
   サーバー側は、これが無ければ接続元IPに落として数える。
   =================================================================== */

const USER_KEY = 'wayfinder.uid';

function currentUser() {
  let id = localStorage.getItem(USER_KEY);
  if (!id) {
    id = (crypto.randomUUID ? crypto.randomUUID() : String(Date.now()) + Math.random())
      .replace(/-/g, '').slice(0, 24);
    localStorage.setItem(USER_KEY, id);
  }
  return id;
}

/** 生成を伴う取得。上限に達していれば 429 が返る。 */
function withUser(headers = {}) {
  return { ...headers, 'X-Wayfinder-User': currentUser() };
}

/** 429 だったら理由を会話欄に出す。それ以外は false を返して呼び出し側に任せる。 */
async function handleBudget(res) {
  if (res.status !== 429) return false;
  let detail = '';
  try { detail = (await res.clone().json()).detail || ''; } catch (_) { /* 本文が無い */ }
  addMsg('agent', { text: detail || t('budget.reached') });
  return true;
}

const svg = document.getElementById('canvas');
const cardsBox = document.getElementById('cards');
const dueBadge = document.getElementById('due-badge');
const tutor = document.getElementById('tutor');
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
const bridgeBox = document.getElementById('bridge');

/** 送信ボタンを押すまで待機している添付ファイル。 */
let staged = [];

/** 会話の段階。何を待っているかで入力の扱いが変わる。 */
let phase = 'idle';        // idle | topic | intake_outcome | intake_prior
                           // | intake_materials | ingesting | asking
                           // | building | active
let pendingQuestions = []; // 逆質問と、その回答
let lastView = null;

let prevSignature = new Map();
let firstPaint = true;
let videoState = {};

/* ===================================================================
   会話
   =================================================================== */


/** 本文を描く。**〜** だけ太字にする。
 *
 *  これまで textContent で入れていたため、アスタリスクがそのまま画面に出ていた。
 *  innerHTML は使わない。ここにはモデルの生成文も流れてくる。
 */
function setRichText(el, text) {
  el.textContent = '';
  for (const [i, part] of String(text).split('**').entries()) {
    if (!part) continue;
    if (i % 2) {
      const b = document.createElement('strong');
      b.textContent = part;
      el.appendChild(b);
    } else {
      el.appendChild(document.createTextNode(part));
    }
  }
}

/** 会話欄に出ている定型文と選択肢を、いまの言語で書き直す。
 *
 *  data-i18n を持つ静的な要素と違い、会話の吹き出しは動的に作られるので
 *  applyStaticStrings() では拾えない。由来を持つものだけ書き直す。
 */
function refreshChatStrings() {
  logBox.querySelectorAll('[data-i18n-msg]').forEach(el => {
    const vars = el.dataset.i18nVars ? JSON.parse(el.dataset.i18nVars) : undefined;
    setRichText(el, t(el.dataset.i18nMsg, vars));
  });
  logBox.querySelectorAll('.choices[data-i18n-keys]').forEach(box => {
    const keys = JSON.parse(box.dataset.i18nKeys);
    box.querySelectorAll('button').forEach((b, i) => {
      if (keys[i]) b.textContent = t(keys[i]);
    });
  });
}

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
    setRichText(body, opts.text);
    // 定型文は言語を切り替えたときに書き直せるよう、由来を残しておく。
    // モデルが生成した文には付けない。切替のたびに訳し直すことになり、
    // 学習者が読んだ内容が後から変わってしまう。
    if (opts.key) {
      body.dataset.i18nMsg = opts.key;
      if (opts.vars) body.dataset.i18nVars = JSON.stringify(opts.vars);
    }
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

/** 選択肢のチップ。押すとその場で回答として送られる。
 *
 * 新しい組を出すときは、**それまでの組をすべて無効にする。**
 * 以前は押した組だけを無効にしていた。選択肢が1度しか出ない作りでは
 * 問題にならなかったが、ヒヤリングで4回続けて出すようにしたところ、
 * 最初のテーマ例が最後まで押せる状態で残った（実機で発覚）。
 * answered questions の選択肢を押せると、会話の順序が壊れる。
 */
function addChoices(col, options, onPick, keys = null) {
  logBox.querySelectorAll('.choices button').forEach(b => { b.disabled = true; });

  const box = document.createElement('div');
  box.className = 'choices';
  // 由来があれば残す。言語を切り替えたときに文言を差し替えるため。
  if (keys) box.dataset.i18nKeys = JSON.stringify(keys);
  options.forEach((o, index) => {
    const b = document.createElement('button');
    b.type = 'button';
    b.textContent = o;
    b.addEventListener('click', () => {
      box.querySelectorAll('button').forEach(x => { x.disabled = true; });
      b.classList.add('sel');
      // 押した「位置」を渡す。文言は切替で変わりうるので、
      // 文字列で照合すると切り替えた後に選べなくなる。
      onPick(b.textContent, index);
    });
    box.appendChild(b);
  });
  col.appendChild(box);
  scrollLog();
  return box;
}

function addTags(col, tags) {
  if (!tags || !tags.length) return;
  const box = document.createElement('div');
  box.className = 'tags';
  // ループ変数を t にしない。翻訳関数 t() を覆い隠してしまう。
  for (const tag of tags) {
    const s = document.createElement('span');
    s.className = `tag ${tag.kind || ''}`;
    s.textContent = tag.label;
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
  head.textContent = t('chat.findingHead');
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
    <span class="idrop-main"></span>
    <span class="idrop-sub"></span>`;
  zone.querySelector('.idrop-main').textContent = t('chat.dropInviteMain');
  zone.querySelector('.idrop-sub').textContent = t('chat.dropInviteSub');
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

  // 待ち時間は長い。取り込みは実測50〜90秒、採点も数秒〜十数秒かかる。
  // その間ずっと平常の姿だと、動いているのか止まっているのか分からない。
  // 考えている姿勢にしておけば、待たされていることの説明になる。
  //
  // hold: 0 で自動では戻さない。待ちが終わったときに戻す。
  if (busy) setMood('think', { hold: 0 });
  else if (tutor && tutor.src.includes('/mascot/think.png')) restMood();

  // カリキュラムがまだ無い間、先生役は隠れていて開始画面の絵が出ている。
  // **取り込みの80秒はそこ**なので、こちらも合わせないと一番長い待ち時間が
  // 静止画のままになる（収録で実際にそうなっていた）。
  const opening = stageEmpty && stageEmpty.querySelector('.mascot');
  if (opening) {
    opening.src = busy ? '/mascot/think.png' : '/mascot.png?v=1';
    opening.classList.toggle('mood-in', busy);
  }
}

/* 会話の入口は「何を学びたいか」から。
 *
 * いきなり資料を求めると、学習者は何を渡せばいいか判断できない。
 * また、目的が分かってから資料を読む方が、拾うべき対応関係を絞れる。
 * ここで得たテーマは学習スロットの goal をそのまま埋める。
 */
function greet() {
  phase = 'topic';
  const { col } = addMsg('agent', { text: t('chat.askTopic'), key: 'chat.askTopic' });
  const keys = ['chat.topicExample1', 'chat.topicExample2'];
  addChoices(col, keys.map(t), (picked) => submitTopic(picked), keys);
  input.focus();
}

/* ヒヤリング（資料より先に、学習者を知る）
 *
 * 以前は学習テーマの直後に資料を求めていた。そのため手元に資料が無い人は
 * そこで詰み、何を書いても同じ案内文が返るだけだった（実地テストで判明）。
 *
 * 入口で訊くのは3つだけ。判定基準は「これが無いと最初のDAGが一本も引けないか」。
 *
 *   goal        題材が決まらない        → 必須
 *   outcome     構成が大きく変わる      → 必須。後から直すコストが高い
 *   prior_level どこから始めるか決まらない → 必須
 *
 * 残り（使える時間・期日・既習分野）は訊かない。走りながら埋まる。
 * とくに既習分野を訊いてはいけない。「もう知っている分野は？」と訊いても
 * 学習者は正確に答えられない。クイズ1問の方が確実で、
 * それはこの製品の主張そのもの（Their answers know first）。
 */

/** ヒヤリングで集めた回答。/build へ渡して構造に反映させる。 */
let intakeAnswers = [];

async function submitTopic(topic) {
  addMsg('user', { text: topic });
  setBusy(true);
  try {
    const res = await fetch(`/api/curricula/${CID}/topic`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ topic, lang: currentLang() }),
    });
    if (!res.ok) throw new Error('failed');
    intakeAnswers = [{ question: t('chat.askTopic'), answer: topic }];
    askOutcome();
  } catch (err) {
    addMsg('agent', { text: t('err.network', { e: err }) });
  } finally {
    setBusy(false);
    input.focus();
  }
}

/** 出口を訊く。3択＋「まだ決まっていない」。
 *
 * 「まだ決まっていない」を必ず用意する。無いと、迷っている学習者が
 * 適当に選び、**間違った前提で組まれたことに誰も気づけない**。
 * MutationType.NO_CHANGE を用意した理由と同じ構造で、
 * 「該当なし」の逃げ場が無いと嘘が入る。
 */
function askOutcome() {
  phase = 'intake_outcome';
  const { col } = addMsg('agent', { text: t('chat.askOutcome'), key: 'chat.askOutcome' });
  const keys = [
    'chat.outcomePractice',
    'chat.outcomeTeach',
    'chat.outcomeExam',
    'chat.outcomeUndecided',
  ];
  addChoices(col, keys.map(t), (picked) => {
    addMsg('user', { text: picked });
    intakeAnswers.push({ question: t('chat.askOutcome'), answer: picked });
    askPriorLevel();
  }, keys);
}

/** 前提知識を訊く。**申告ベースで、正確でなくてよい。**
 *
 * ここで得るのは最初の道を引くための足がかりであって、確定値ではない。
 * 実際の水準はこの後の理解度チェックで判明し、そこで構造が直る。
 * だから1問で足りる。厳密に訊こうとするほど離脱を招く。
 *
 * 自由入力も受け付ける（選択肢に収まらない水準の人がいるため）。
 */
function askPriorLevel() {
  phase = 'intake_prior';
  const { col } = addMsg('agent', {
    text: t('chat.askPriorLevel'), key: 'chat.askPriorLevel',
  });
  const keys = ['chat.priorNone', 'chat.priorSome', 'chat.priorPractice'];
  addChoices(col, keys.map(t), (picked) => {
    submitPriorLevel(picked);
  }, keys);
}

function submitPriorLevel(text) {
  addMsg('user', { text });
  intakeAnswers.push({ question: t('chat.askPriorLevel'), answer: text });
  askHasMaterials();
}

/** ここで初めて資料の話をする。無くても先へ進める。 */
function askHasMaterials() {
  phase = 'intake_materials';
  const { col } = addMsg('agent', {
    text: t('chat.askHasMaterials'), key: 'chat.askHasMaterials',
  });
  const keys = ['chat.hasMaterials', 'chat.noMaterials'];
  addChoices(col, keys.map(t), (picked, index) => {
    addMsg('user', { text: picked });
    // 文言ではなく位置で判定する。言語を切り替えると文字列は変わる。
    if (index === 0) {
      phase = 'idle';
      const topic = intakeAnswers[0].answer;
      const invite = addMsg('agent', {
        text: t('chat.askMaterials', { topic }),
        key: 'chat.askMaterials', vars: { topic },
      });
      addDropInvite(invite.col);
    } else {
      buildWithoutMaterials();
    }
  }, keys);
}

/** 資料なしで、ヒヤリングの結果だけからカリキュラムを組む。 */
async function buildWithoutMaterials() {
  addMsg('agent', {
    text: t('chat.buildingWithoutMaterials'), key: 'chat.buildingWithoutMaterials',
  });
  phase = 'building';
  setBusy(true);
  const thinking = addThinking(t('think.build'));
  try {
    const res = await fetch(`/api/curricula/${CID}/build`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ answers: intakeAnswers, lang: currentLang() }),
    });
    const data = await readBody(res);
    thinking.remove();
    if (!res.ok) {
      addMsg('agent', { text: data.detail || t('err.build') });
      phase = 'idle';
      return;
    }
    phase = 'active';
    const { col } = addMsg('agent', {
      text: t('chat.builtAs', { title: data.title, rationale: data.ordering_rationale }),
    });
    addQuickChoices(col);
  } catch (err) {
    thinking.remove();
    addMsg('agent', { text: t('err.network', { e: err }) });
    phase = 'idle';
  } finally {
    setBusy(false);
  }
}

/** よく使う申告のショートカット。押すと本文の発話として送られる。 */
const QUICK_KEYS = ['tooHard', 'known', 'deadline', 'goalShift'];

function addQuickChoices(col, keys = QUICK_KEYS) {
  addChoices(
    col,
    keys.map(k => t(`quick.${k}`)),
    (picked, index) => sendUtterance(keys[index] ? t(`quick.${keys[index]}.say`) : picked),
    keys.map(k => `quick.${k}`),
  );
}

function recap(view) {
  phase = 'active';
  const { col } = addMsg('agent', {
    text: t('chat.recap', { title: view.title }),
    key: 'chat.recap', vars: { title: view.title },
  });
  addQuickChoices(col);
  // 戻ってきた人を出迎える。開いた瞬間だけで、すぐ平常へ戻る。
  // 学習の邪魔にならない長さにとどめる。
  setMood('welcome', { hold: 3200 });
}

async function uploadFiles(files, note = '') {
  if (!files.length) return;
  if (phase === 'ingesting' || phase === 'building') return;

  // ユーザー側の発言として、渡した資料を並べる
  const { col } = addMsg('user', { text: note || t('chat.myMaterials') });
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
  const thinking = addThinking(t('think.ingest'));

  const fd = new FormData();
  const gcsRefs = [];

  try {
    // 大きいファイル（音声メモなど）は Cloud Run を通さず GCS へ直送する。
    // 通せば 32MB の壁に当たる。小さい資料は今まで通り multipart で送る。
    for (const f of files) {
      if (f.size > DIRECT_UPLOAD_THRESHOLD) {
        gcsRefs.push(await uploadToGcsDirect(f));
      } else {
        fd.append('files', f, f.name);
      }
    }
    fd.append('gcs_files', JSON.stringify(gcsRefs));
    fd.append('lang', currentLang());

    const res = await fetch(`/api/curricula/${CID}/ingest`, { method: 'POST', body: fd, headers: withUser() });
    const data = await readBody(res);
    thinking.remove();

    if (!res.ok) {
      addMsg('agent', { text: data.detail || t('err.ingest') });
      phase = 'idle';
      return;
    }
    presentFindings(data);
  } catch (err) {
    thinking.remove();
    addMsg('agent', { text: t('err.network', {e: err}) });
    phase = 'idle';
  } finally {
    setBusy(false);
  }
}

// これを超えたファイルは Cloud Run を経由させず、ブラウザから直接 GCS へ送る。
const DIRECT_UPLOAD_THRESHOLD = 8 * 1024 * 1024;

async function uploadToGcsDirect(file) {
  const sessionRes = await fetch(`/api/curricula/${CID}/upload-session`, {
    method: 'POST',
    headers: withUser({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({
      filename: file.name,
      content_type: file.type || 'application/octet-stream',
    }),
  });
  if (!sessionRes.ok) {
    throw new Error(`upload-session: HTTP ${sessionRes.status}`);
  }
  const { upload_url, gcs_uri } = await sessionRes.json();

  const putRes = await fetch(upload_url, {
    method: 'PUT',
    headers: { 'Content-Type': file.type || 'application/octet-stream' },
    body: file,
  });
  if (!putRes.ok) {
    throw new Error(`GCS PUT: HTTP ${putRes.status}`);
  }

  return { gcs_uri, filename: file.name };
}

function presentFindings(data) {
  const gaps = (data.cross_references || []).filter(x => x.vocabulary_gap);

  const { col } = addMsg('agent', {
    text: t('chat.readCount', { n: data.source_count }),
  });
  addFindings(col, gaps);

  // 会話欄は狭い。ここに 12px で並べても「読めるが、効かない」。
  // 同じものを大きな面で見せる。地図ができるまでの空白が埋まるだけでなく、
  // **自分の言葉が通じた**という、この仕組みで一番効く瞬間がここにある。
  showBridges(gaps);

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
  const thinking = addThinking(t('think.build'));

  // ヒヤリングの回答も一緒に送る。
  //
  // 逆質問の回答だけを送っていたため、入口で訊いた出口や前提水準が
  // 構造に反映されていなかった。訊いたのに使わないなら訊く意味がない。
  const answers = [
    ...intakeAnswers,
    ...pendingQuestions.filter(q => q.answer)
      .map(q => ({ question: q.text, answer: q.answer })),
  ];

  try {
    const res = await fetch(`/api/curricula/${CID}/build`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ answers, lang: currentLang() }),
    });
    const data = await readBody(res);
    thinking.remove();

    if (!res.ok) {
      addMsg('agent', { text: data.detail || t('err.build') });
      phase = 'asking';
      return;
    }

    firstPaint = true;
    prevSignature = new Map();
    await refreshVideoState();
    await refreshVisualState();
    await refreshDueBadge();
    // 判断はステップ数ぶんの LLM 呼び出しを含む。地図の表示を待たせないよう
    // 裏で取る。届くまでは「全部要る」とみなすので、表示が壊れることはない。
    refreshMediaPlan();

    // グラフの描画は SSE が担当する。ここでは会話だけ進める。
    const { col } = addMsg('agent', {
      text: t('chat.builtAs', { title: data.title, rationale: data.ordering_rationale }),
    });
    addTags(col, [
      { label: t('tag.steps', { n: data.node_count }) },
      { label: t('tag.persona', { p: personaLabel(data.persona) }) },
    ]);

    const { col: col2 } = addMsg('agent', {
      text: t('chat.afterBuild'), key: 'chat.afterBuild',
    });
    addQuickChoices(col2, ['tooHard', 'known', 'deadline']);

    phase = 'active';
  } catch (err) {
    thinking.remove();
    addMsg('agent', { text: t('err.network', {e: err}) });
    phase = 'asking';
  } finally {
    setBusy(false);
  }
}

async function sendUtterance(text) {
  if (!text.trim()) return;

  // 会話の最初。入力は学習テーマとして扱う。
  if (phase === 'topic') {
    submitTopic(text.trim());
    return;
  }

  // ヒヤリング中の自由記述。選択肢に収まらない答えを受け止める。
  //
  // 出口（3択）は選択肢で答えてもらう前提だが、「両方やりたい」のような
  // 答えを打つ人がいる。そのまま記録して次へ進める。
  // 選択肢を押すまで先へ行けない作りにすると、そこで詰む。
  if (phase === 'intake_outcome') {
    addMsg('user', { text });
    intakeAnswers.push({ question: t('chat.askOutcome'), answer: text });
    askPriorLevel();
    return;
  }
  if (phase === 'intake_prior') {
    submitPriorLevel(text);
    return;
  }
  if (phase === 'intake_materials') {
    // 「資料はあるが今は手元に無い」等。判断がつかないので訊き直さず、
    // 記録して資料なしで組む。資料は後からいつでも渡せる。
    addMsg('user', { text });
    intakeAnswers.push({ question: t('chat.askHasMaterials'), answer: text });
    buildWithoutMaterials();
    return;
  }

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
      text: t('chat.needMaterials'),
    });
    return;
  }

  addMsg('user', { text });
  setBusy(true);
  const thinking = addThinking(t('think.mutate'));

  try {
    const res = await fetch(`/api/curricula/${CID}/chat`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ utterance: text, lang: currentLang() }),
    });
    const data = await readBody(res);
    thinking.remove();

    if (!res.ok) {
      addMsg('agent', { text: data.detail || t('err.chat') });
      return;
    }

    const { col } = addMsg('agent', { text: data.message });
    const tags = [{
      label: data.mutated ? mutationLabel(data.mutation_type) : t('tag.noChange'),
      kind: data.mutated ? 'mutated' : 'nochange',
    }];
    if (data.mutated) {
      if (data.node_count_before !== data.node_count_after) {
        tags.push({ label: t('tag.stepChange', { a: data.node_count_before, b: data.node_count_after }) });
      }
      tags.push({ label: t('tag.changed', { n: data.changed_node_ids.length }) });
    }
    addTags(col, tags);

    // 見せ場の数秒だけ、地図の側で変化を語る
    if (data.mutated) startSpotlight(data);
  } catch (err) {
    thinking.remove();
    addMsg('agent', { text: t('err.network', {e: err}) });
  } finally {
    setBusy(false);
    input.focus();
  }
}

/* ------------------------------------------------- 語彙の橋（大きな面）
 *
 * 資料を読み終えた直後の数十秒、左は「まだ地図がない」だけの面だった。
 * その間に取り込みが走るので、実測で 50〜90 秒。ずっと空である。
 *
 * そこに、読み取った対応関係を出す。
 *
 *     あなたの言葉        教科書の言葉
 *     「押し返し」   ⇄   ミオシンの収縮
 *
 * これは埋め草ではない。**資料を分類せずに渡しただけで、自分の言い方と
 * 専門用語が結びついた**ことの証拠であり、この仕組みの核心そのもの。
 * 対応が見つからなければ何も出さない。無いものを演出しない。
 */

function showBridges(gaps) {
  if (!bridgeBox) return;
  if (!gaps || !gaps.length) { hideBridges(); return; }

  bridgeBox.innerHTML = '';

  const head = document.createElement('div');
  head.className = 'bridge-head';
  head.textContent = t('bridge.head');
  bridgeBox.appendChild(head);

  const sub = document.createElement('p');
  sub.className = 'bridge-sub';
  sub.textContent = t('bridge.sub');
  bridgeBox.appendChild(sub);

  const cols = document.createElement('div');
  cols.className = 'bridge-cols';
  const l = document.createElement('span'); l.textContent = t('bridge.yours');
  const r = document.createElement('span'); r.textContent = t('bridge.book');
  cols.append(l, r);
  bridgeBox.appendChild(cols);

  const list = document.createElement('ul');
  list.className = 'bridge-list';
  // 4件で止める。全部出すと一覧になり、1件ずつの重みが消える。
  gaps.slice(0, 4).forEach((g, i) => {
    const li = document.createElement('li');
    li.style.animationDelay = `${i * 0.5}s`;   // 順に橋が架かる

    const a = document.createElement('span');
    a.className = 'b-left';
    a.textContent = trim(g.left && g.left.quote);

    const arrow = document.createElement('span');
    arrow.className = 'b-arrow';
    arrow.textContent = '⇄';

    const b = document.createElement('span');
    b.className = 'b-right';
    b.textContent = trim(g.right && g.right.quote);

    li.append(a, arrow, b);
    list.appendChild(li);
  });
  bridgeBox.appendChild(list);

  if (gaps.length > 4) {
    const more = document.createElement('p');
    more.className = 'bridge-more';
    more.textContent = t('diff.more', { n: gaps.length - 4 });
    bridgeBox.appendChild(more);
  }

  stageEmpty.classList.add('hidden');
  bridgeBox.classList.remove('hidden');
}

function hideBridges() {
  if (bridgeBox) { bridgeBox.classList.add('hidden'); bridgeBox.innerHTML = ''; }
}

/** 引用を、橋の片側として読める一句に整える。
 *
 * 引用は原文そのままなので、そのまま出すと読めない。実測ではこうなった。
 *
 *   学習者のメモは箇条書き
 *     "judge doneness by how it pushes back / soft -> rare / springy -> medium"
 *     改行が潰れて1本に繋がり、"…pushes back soft -> …" で切れる
 *
 *   教科書側は節の見出しで、2つ並ぶこともある
 *     "3.1 Lecithin as a surfactant / 3.3 Mechanisms of emulsion breakdown…"
 *     節番号が頭に付くので、用語ではなく目次に見える
 *
 * **最初の1行が対応そのもの**なので、そこだけ取る。節番号は落とす。
 * 長い場合は語の切れ目で切る。単語の途中で切ると別の語に見える。
 */
function trim(text, max = 46) {
  // 改行は届く前に空白へ潰れている（実測）。行で切るだけでは足りないので、
  // **区切りの形**で切る。箇条書きの矢印と、2つ目の節番号がそれ。
  let v = (text || '').replace(/\s+/g, ' ').trim();

  // 先頭の節番号（1. / 2.2 / 3.10.1）を落とす。用語だけを見せたい。
  v = v.replace(/^\d+(?:\.\d+)*\.?\s+/, '');

  // 2つ目の節番号から先は別の項目。片側に2つ並ぶと、どちらの対応か分からない。
  //   'Lecithin as a surfactant 3.3 Mechanisms of emulsion…'
  //    → 'Lecithin as a surfactant'
  const nextSection = v.search(/\s\d+\.\d+(?:\.\d+)*\s/);
  if (nextSection > 8) v = v.slice(0, nextSection);

  // 箇条書きの1項目目まで。学習者のメモは対応表になっていることが多い。
  //   'judge doneness by how it pushes back soft -> rare springy -> medium'
  //    → 'judge doneness by how it pushes back soft'
  // 区切りは矢印だけではない。実データでは ' / ' で節を並べていた。
  const arrow = v.search(/\s(?:->|→|=>|\/|\|)\s/);
  if (arrow > 8) v = v.slice(0, arrow);

  v = v.replace(/\s*(?:->|→|=>|[,、:：;\/|・])\s*$/, '').trim();
  if (v.length <= max) return v;

  // 語の切れ目で切る。単語の途中で切ると別の語に見える。
  const cut = v.slice(0, max);
  const at = cut.lastIndexOf(' ');
  return (at > max * 0.6 ? cut.slice(0, at) : cut).replace(/\s*[-–—]$/, '') + '…';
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
  // 変化は地図でしか見えない。スライドを見ていたら地図へ戻す。
  if (stageMode !== 'map') setStageMode('map');
  spotlight = {
    type: data.mutation_type,
    label: mutationLabel(data.mutation_type),
    message: data.message,
    trigger: data.trigger || '',
    before: data.node_count_before,
    after: data.node_count_after,
    changed: new Set(data.changed_node_ids || []),
  };
  // 見せ場の間だけ先生役を引っ込める。視線を1点に集めるため。
  tutor.classList.add('is-muted');
  makeRoomForDiff(true);
  applySpotlight();
  clearTimeout(spotlightTimer);

  // 自分で言って変わった場合は、何が起きたか予期できている。
  // 答案や忘却から変わった場合は**予期していない**ので、読む時間が要る。
  const surprising = spotlight.trigger &&
    !spotlight.trigger.startsWith('user_') && spotlight.trigger !== 'none';
  spotlightTimer = setTimeout(endSpotlight, surprising ? 11000 : 7000);
}

/** 差分パネルの下にノードが隠れないよう、地図の収まる幅を狭める。
 *
 * 地図は preserveAspectRatio="meet" で枠に収まっている。枠を狭めれば
 * 中身は自動で縮んで左へ寄る。パネルを避けて動かすより確実で、
 * **どのノードが光っても必ず見える**。
 *
 * 収録で、変わったノード3つがそっくりパネルの裏に入った。
 * 「重ならない位置を探す」ではなく「重なる場所を作らない」で直す。
 */
function makeRoomForDiff(on) {
  const wrapEl = document.querySelector('.canvas-wrap');
  if (!wrapEl) return;

  if (on) { wrapEl.scrollLeft = 0; wrapEl.scrollTop = 0; }
  wrapEl.classList.toggle('diff-open', on);
  if (!on) svg.style.transform = '';
}

// 差分パネルの幅＋余白。CSS の .diff と揃えること。
const DIFF_W = 356;

/** 変わったノードを、パネルに覆われていない側の中央へ持ってくる。
 *
 * 縮めて全体を収める手もあるが、ステップが増えるほど小さくなり、
 * **育ったカリキュラムほど見せ場が読めなくなる**。それでは逆である。
 * 大きさは変えず、見たい場所を持ってくる。
 */
function frameChange() {
  const wrapEl = document.querySelector('.canvas-wrap');
  const spots = [...svg.querySelectorAll('.node.spot')];
  if (!wrapEl || !spots.length) return;

  // いま掛かっている移動量を差し引いて、素の位置で測る。
  const cur = svg.style.transform;
  svg.style.transition = 'none';
  svg.style.transform = '';
  const rs = spots.map(n => n.getBoundingClientRect());
  const wr = wrapEl.getBoundingClientRect();
  const sr = svg.getBoundingClientRect();

  const box = {
    left: Math.min(...rs.map(r => r.left)),
    top: Math.min(...rs.map(r => r.top)),
    right: Math.max(...rs.map(r => r.right)),
    bottom: Math.max(...rs.map(r => r.bottom)),
  };
  const openW = Math.max(160, wr.width - DIFF_W);

  let dx = (openW - (box.right - box.left)) / 2 - (box.left - wr.left);
  let dy = (wr.height - (box.bottom - box.top)) / 2 - (box.top - wr.top);

  // 動かしすぎて、地図の外の空白が出ないように止める。
  dx = Math.min(0, Math.max(dx, openW - sr.width));
  dy = Math.min(0, Math.max(dy, wr.height - sr.height));
  if (sr.width  <= openW)     dx = 0;
  if (sr.height <= wr.height) dy = 0;

  svg.style.transform = cur;              // 元に戻してから
  requestAnimationFrame(() => {           // 動きとして見せる
    svg.style.transition = '';
    svg.style.transform = `translate(${Math.round(dx)}px, ${Math.round(dy)}px)`;
  });
}

function endSpotlight() {
  spotlight = null;
  clearTimeout(spotlightTimer);
  tutor.classList.remove('is-muted');
  restMood();
  makeRoomForDiff(false);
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
  kicker.textContent = t('diff.kicker');
  diffBox.appendChild(kicker);

  // **何を根拠に変えたのか**を必ず名指しする。
  // ここが無いと「勝手に変わった」に見え、変化が不信に変わる。
  // 学習者が言っていないのに変わった場合ほど、根拠の提示が要る。
  const src = triggerSource(spotlight.trigger);
  if (src) {
    const cause = document.createElement('div');
    cause.className = 'diff-cause' + (src.evidence ? ' evidence' : '');
    cause.textContent = src.text;
    diffBox.appendChild(cause);
  }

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
    c.querySelector('.was').textContent = t('diff.steps', { n: spotlight.before });
    c.querySelector('.now').textContent = t('diff.steps', { n: spotlight.after });
    diffBox.appendChild(c);
  }

  if (titles.length) {
    const ul = document.createElement('ul');
    ul.className = 'diff-list';
    // ループ変数を t にしない。翻訳関数 t() を覆い隠してしまう。
    for (const title of titles.slice(0, 4)) {
      const li = document.createElement('li');
      li.textContent = title;
      ul.appendChild(li);
    }
    if (titles.length > 4) {
      const li = document.createElement('li');
      li.className = 'more';
      li.textContent = t('diff.more', {n: titles.length - 4});
      ul.appendChild(li);
    }
    diffBox.appendChild(ul);
  }

  const close = document.createElement('button');
  close.type = 'button';
  close.className = 'diff-close';
  close.textContent = t('diff.close');
  close.addEventListener('click', endSpotlight);
  diffBox.appendChild(close);

  diffBox.classList.remove('hidden');
  frameChange();
}

/** 変異の根拠を、学習者の言葉で言い直す。 */
function triggerSource(trigger) {
  if (!trigger || trigger === 'none') return null;
  const s = t(`trig.${trigger}`);
  if (s === `trig.${trigger}`) return null;
  // 学習者が言っていない根拠（答案・忘却・節目）は色を変えて際立たせる。
  return { text: s, evidence: !trigger.startsWith('user_') };
}

function mutationLabel(type) {
  const s = t(`mut.${type}`);
  return s === `mut.${type}` ? type : s;
}

function personaLabel(p) {
  const s = t(`persona.${p}`);
  return s === `persona.${p}` ? p : s;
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
    rm.setAttribute('aria-label', t('composer.remove', { name: f.name }));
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
  sendBtn.textContent = staged.length
    ? t('composer.sendFiles', { n: staged.length })
    : t('composer.send');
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

/* ------------------------------------------------------------ 言語の切替
 *
 * 既に生成済みのカリキュラムは、作られた時点の言語のまま残す。
 * 遡って訳し直すのは翻訳ではなく再生成であり、学習者が積み上げた状態を
 * 勝手に作り直すことになるため。切り替え後の応答から新しい言語になる。
 */

const langToggle = document.querySelector('.lang-toggle');

/** 入力欄を、いまの言語に合わせる。
 *
 *  デスクトップの IME（かな/英数）そのものは、Web ページから切り替えられない。
 *  かつて ime-mode という CSS があったが、利用者の入力手段を勝手に奪う仕様として
 *  各ブラウザが実装を取り下げており、Chromium には最初から無い。
 *  ここでできるのは「この欄には何語が入る」とブラウザへ伝えることまでで、
 *  実際にどう入力するかの主導権は利用者側に残る。
 *
 *  伝えた結果として実際に効くのは次のとおり。
 *   - スマホ: 表示されるソフトキーボードの種類が変わる
 *   - PC: スペルチェックの辞書、フォント選択、読み上げの言語
 */
function syncInputLang() {
  const ja = currentLang() === 'ja';
  input.setAttribute('lang', ja ? 'ja' : 'en');
  // 英語では綴りの誤りを拾ってほしい。日本語で有効にすると全文が波線になる。
  input.spellcheck = !ja;
  input.setAttribute('autocapitalize', ja ? 'off' : 'sentences');
  input.setAttribute('autocorrect', ja ? 'off' : 'on');
}


function syncLangToggle() {
  langToggle.querySelectorAll('button').forEach(b => {
    const active = b.dataset.lang === currentLang();
    b.classList.toggle('is-active', active);
    b.setAttribute('aria-pressed', active ? 'true' : 'false');
  });
}

langToggle.addEventListener('click', (e) => {
  const btn = e.target.closest('button[data-lang]');
  if (!btn || btn.dataset.lang === currentLang()) return;

  setLang(btn.dataset.lang);
  syncLangToggle();
  syncInputLang();
  applyStaticStrings();
  refreshChatStrings();
  syncSendLabel();
  renderStaged();
  connBadge.textContent = connBadge.classList.contains('conn-on')
    ? t('conn.subscribed') : t('conn.connecting');
  if (lastView) { firstPaint = true; render(lastView); }
  // 切替の通知だけは訳し直さない。「この時点で○○に切り替えた」という
  // 出来事の記録なので、後から書き換えると履歴が全部同じ文言になる。
  addMsg('agent', { text: t('chat.langSwitched') });
  input.focus();
});

document.getElementById('reset').addEventListener('click', async () => {
  if (!confirm(t('reset.confirm'))) return;
  setBusy(true);
  try {
    await fetch(`/api/curricula/${CID}`, { method: 'DELETE' });
    logBox.innerHTML = '';
    pendingQuestions = [];
    // ヒヤリングの回答も消す。残すと、前の学習の出口や前提水準が
    // 次のカリキュラムに混ざる。
    intakeAnswers = [];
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
  const textEl = el('text', { class: cls, x, y }, parent);
  lines.forEach((line, i) => {
    const span = document.createElementNS(SVG_NS, 'tspan');
    span.setAttribute('x', x);
    span.setAttribute('y', y + i * lineHeight);
    span.textContent = line;
    textEl.appendChild(span);
  });
  return textEl;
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
    hasNodes ? (view.title || t('stage.untitled')) : t('stage.noCurriculum');
  document.getElementById('cur-goal').textContent = hasNodes ? (view.goal || '') : '';

  const mainNodes = view.nodes.filter(n => !n.is_reference);
  const refNodes = view.nodes.filter(n => n.is_reference);
  counters.classList.toggle('hidden', !hasNodes);
  briefBtn.classList.toggle('hidden', !hasNodes);
  modeToggle.classList.toggle('hidden', !hasNodes);
  if (!hasNodes && stageMode === 'slide') setStageMode('map');
  document.getElementById('count-main').textContent = mainNodes.length;
  document.getElementById('count-ref').textContent = refNodes.length;
  document.getElementById('ref-counter').classList.toggle('hidden', refNodes.length === 0);
  document.getElementById('count-min').textContent =
    mainNodes.reduce((s, n) => s + (n.minutes || 0), 0);

  // 地図ができたら橋は役目を終える。並べて残すと、主役が二つになる。
  if (hasNodes) hideBridges();
  setEmptyVisible(!hasNodes && bridgeBox.classList.contains('hidden'));
  // 先生役は、学習が始まっていれば地図・スライド・復習のどれでも右下に立つ。
  // カリキュラムが無い間はオープニングの全身が出ているので、そちらに任せる。
  tutor.classList.toggle('hidden', !hasNodes);
  requestAnimationFrame(syncTutorClearance);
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
      .textContent = t('lane.reference');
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
      class: 'node-accent', width: 4, height: NODE_H - 26, x: 0, y: 13, rx: 2,
      fill: n.is_reference ? 'var(--text-faint)' : `var(--t-${n.type})`,
    }, g);

    // 順序バッジを先に置き、その分の幅をタイトルから差し引く
    const hasBadge = !!n.order;
    if (hasBadge) {
      const cx = NODE_W - 23, cy = 23;
      el('circle', { class: 'order-badge' + (n.order === 1 ? ' is-next' : ''), cx, cy, r: 13 }, g);
      // 変数名を t にしない。翻訳関数 t() を覆い隠してしまう。
      const badge = el('text', {
        class: 'order-num' + (n.order === 1 ? ' is-next' : ''),
        x: cx, y: cy + 4.5, 'text-anchor': 'middle',
      }, g);
      badge.textContent = n.order;
    }

    const titleW = NODE_W - PAD_X * 2 - (hasBadge ? BADGE_W : 0);
    drawLines(g, fitLines(n.title, titleW, TITLE_MAX_LINES, 'node-title'),
              'node-title', PAD_X, 30, 19);

    const hasVideo = !!(videoState[n.id] && videoState[n.id].available);
    const metaFull = [nodeTypeLabel(n.type),
                      difficultyLabel(n.difficulty),
                      n.minutes ? `${n.minutes}${t('count.minutes')}` : null]
                     .filter(Boolean).join(' · ');
    const metaW = NODE_W - PAD_X * 2 - (hasVideo ? 30 : 0);
    drawLines(g, fitLines(metaFull, metaW, 1, 'node-meta'), 'node-meta', PAD_X, NODE_H - 18, 0);

    if (hasVideo) {
      const cx = NODE_W - 24, cy = NODE_H - 24;
      const btn = el('g', { class: 'play-btn', 'data-node': n.id }, g);
      el('circle', { cx, cy, r: 12 }, btn);
      el('path', {
        class: 'play-tri',
        d: `M ${cx - 3.5} ${cy - 5} L ${cx + 5} ${cy} L ${cx - 3.5} ${cy + 5} Z`,
      }, btn);
      el('title', {}, btn).textContent = t('video.play');
      btn.style.cursor = 'pointer';
      btn.addEventListener('click', (ev) => { ev.stopPropagation(); openVideo(n); });
    }

    // クリックでスライドへ。地図は構造を見るためのもので、学ぶ中身は
    // スライド側にある。詳細（根拠・前提）は Shift+クリックで開く。
    g.style.cursor = 'pointer';
    const open = (ev) => {
      if (ev.shiftKey) { openDetail(n, byId); return; }
      const list = slideNodes();
      const i = list.findIndex(x => x.id === n.id);
      if (i >= 0) setStageMode('slide', { index: i });
      else openDetail(n, byId);
    };
    g.addEventListener('click', open);
    g.addEventListener('keydown', (ev) => {
      if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); open(ev); }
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

  // ループ変数を t にしない。翻訳関数 t() を覆い隠してしまう。
  const types = [...new Set(view.nodes.filter(n => !n.is_reference).map(n => n.type))];
  for (const ty of types) {
    const s = document.createElement('span');
    s.innerHTML = `<i class="sw"></i>`;
    s.querySelector('.sw').style.background = `var(--t-${ty})`;
    s.appendChild(document.createTextNode(nodeTypeLabel(ty)));
    legendBox.appendChild(s);
  }
  if (view.nodes.some(n => n.is_reference)) {
    const sep = document.createElement('span');
    sep.className = 'sep';
    legendBox.appendChild(sep);
    const s = document.createElement('span');
    s.innerHTML = `<i class="sw is-ref"></i>`;
    s.appendChild(document.createTextNode(t('legend.reference')));
    legendBox.appendChild(s);
  }
  const hint = document.createElement('span');
  hint.className = 'legend-hint';
  hint.textContent = t('legend.hint');
  legendBox.appendChild(hint);
}

let resizeTimer = null;
window.addEventListener('resize', () => {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => {
    if (lastView) { firstPaint = true; render(lastView); }
    syncTutorClearance();
  }, 150);
});

/* ===================================================================
   ノード詳細 / 動画
   =================================================================== */

function closeOverlays() {
  document.querySelectorAll('.overlay').forEach(dismissOverlay);
}

/** 覆いの裏で起きた変異。取れた瞬間に見せる。 */
let pendingSpotlight = null;

/** 覆いを閉じる**唯一の**出口。
 *
 * 以前は閉じ方が3通り（ボタン・背景クリック・Escape）あって、
 * どれも back.remove() を直に呼んでいた。そこへ後から処理を足すと、
 * 3箇所のうち1箇所にしか効かない。実際そうなって、採点の裏で起きた
 * 変異の見せ場が出なかった（収録で発覚）。閉じる道は1本にまとめる。
 */
function dismissOverlay(back) {
  if (!back || !back.isConnected) return;
  back.remove();

  // 採点の裏で構造が変わっていた場合、その見せ場は地図の上で起きる。
  // 覆いが載っている間に流すと、誰も見ないまま消える。
  if (pendingSpotlight) {
    const data = pendingSpotlight;
    pendingSpotlight = null;
    // 覆いが消えるのを1フレーム待ってから。同フレームだと地図が測れない。
    requestAnimationFrame(() => startSpotlight(data));
  }
}

function overlay(build) {
  closeOverlays();
  const back = document.createElement('div');
  back.className = 'overlay';
  const box = document.createElement('div');
  box.className = 'overlay-box';
  build(box, () => dismissOverlay(back));
  back.appendChild(box);
  back.addEventListener('click', (e) => { if (e.target === back) dismissOverlay(back); });
  document.addEventListener('keydown', function onKey(e) {
    if (e.key === 'Escape') { dismissOverlay(back); document.removeEventListener('keydown', onKey); }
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
      nodeTypeLabel(node.type),
      difficultyLabel(node.difficulty),
      node.minutes ? `${node.minutes}${t('count.minutes')}` : null,
      node.is_reference ? t('detail.referenceOnly') : null,
      node.order ? t('detail.order', {n: node.order}) : null,
    ].filter(Boolean).join(' · ');

    const btn = document.createElement('button');
    btn.className = 'btn-ghost';
    btn.type = 'button';
    btn.textContent = t('detail.close');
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
    h.textContent = t('detail.prereqLabel');
    body.appendChild(h);

    const ul = document.createElement('ul');
    ul.className = 'ov-prereqs';
    const prereqs = (node.prereqs || []).map(id => byId[id]).filter(Boolean);
    if (!prereqs.length) {
      const li = document.createElement('li');
      li.className = 'none';
      li.textContent = t('detail.noPrereq');
      ul.appendChild(li);
    } else {
      for (const p of prereqs) {
        const li = document.createElement('li');
        li.textContent = p.title;
        ul.appendChild(li);
      }
    }
    body.appendChild(ul);

    // 第3層（知識層）の出口。このノードが一般論ではなく
    // 「あなたの資料のここに書いてあること」だと示す。
    const evLabel = document.createElement('p');
    evLabel.className = 'ov-label';
    evLabel.textContent = t('evidence.label');
    body.appendChild(evLabel);

    const evBox = document.createElement('div');
    evBox.className = 'ov-evidence';
    evBox.innerHTML = `<p class="ov-dim"></p>`;
    evBox.querySelector('.ov-dim').textContent = t('evidence.loading');
    body.appendChild(evBox);
    loadEvidence(node.id, evBox);

    const actions = document.createElement('div');
    actions.className = 'ov-actions';

    const quizBtn = document.createElement('button');
    quizBtn.className = 'btn-primary';
    quizBtn.type = 'button';
    quizBtn.textContent = t('quiz.open');
    quizBtn.addEventListener('click', () => { close(); openQuiz(node); });
    actions.appendChild(quizBtn);

    if (videoState[node.id] && videoState[node.id].available) {
      const v = document.createElement('button');
      v.className = 'btn-ghost';
      v.type = 'button';
      v.textContent = t('detail.watchVideo');
      v.addEventListener('click', () => { close(); openVideo(node); });
      actions.appendChild(v);
    }

    body.appendChild(actions);
    box.appendChild(body);
  });
}

/** ノードの根拠を引き当てて描く。失敗しても詳細画面は壊さない。 */
async function loadEvidence(nodeId, box) {
  try {
    const res = await fetch(
      `/api/curricula/${CID}/nodes/${encodeURIComponent(nodeId)}/evidence`);
    const data = await readBody(res);
    const hits = (data.hits || []);
    box.innerHTML = '';
    if (!hits.length) {
      const p = document.createElement('p');
      p.className = 'ov-dim';
      p.textContent = t('evidence.none');
      box.appendChild(p);
      return;
    }
    for (const h of hits) {
      const item = document.createElement('div');
      item.className = 'ev-item';
      item.innerHTML = `<span class="src"></span><q></q>`;
      item.querySelector('.src').textContent = `${h.source} / ${h.locator}`;
      item.querySelector('q').textContent = h.text;
      box.appendChild(item);
    }
  } catch (_) {
    box.innerHTML = '';
    const p = document.createElement('p');
    p.className = 'ov-dim';
    p.textContent = t('evidence.none');
    box.appendChild(p);
  }
}

/* --------------------------------------------------- 理解度チェック（Gemma） */

async function openQuiz(node) {
  overlay((box, close) => {
    const head = document.createElement('div');
    head.className = 'ov-head';
    head.innerHTML = `<div><h3></h3><p class="ov-meta"></p></div>`;
    head.querySelector('h3').textContent = t('quiz.title');
    head.querySelector('.ov-meta').textContent = node.title;

    const btn = document.createElement('button');
    btn.className = 'btn-ghost';
    btn.type = 'button';
    btn.textContent = t('detail.close');
    btn.addEventListener('click', close);
    head.appendChild(btn);
    box.appendChild(head);

    const body = document.createElement('div');
    body.className = 'ov-body quiz-body';
    body.innerHTML = `<p class="ov-dim"></p>`;
    body.querySelector('.ov-dim').textContent = t('quiz.loading');
    box.appendChild(body);

    fetchQuiz(node, body);
  });
}

async function fetchQuiz(node, body) {
  let data;
  try {
    const res = await fetch(
      `/api/curricula/${CID}/nodes/${encodeURIComponent(node.id)}/quiz?lang=${currentLang()}`);
    data = await readBody(res);
    if (!res.ok) throw new Error(data.detail || 'failed');
  } catch (_) {
    body.innerHTML = '';
    const p = document.createElement('p');
    p.className = 'ov-dim';
    p.textContent = t('quiz.failed');
    body.appendChild(p);
    return;
  }

  body.innerHTML = '';
  (data.questions || []).forEach((q, i) => {
    const item = document.createElement('div');
    item.className = 'quiz-q';

    const label = document.createElement('p');
    label.className = 'quiz-qtext';
    label.textContent = `${i + 1}. ${q.text}`;
    item.appendChild(label);

    const ta = document.createElement('textarea');
    ta.rows = 3;
    ta.className = 'quiz-answer';
    ta.placeholder = t('quiz.placeholder');
    item.appendChild(ta);

    const row = document.createElement('div');
    row.className = 'quiz-row';
    const grade = document.createElement('button');
    grade.type = 'button';
    grade.className = 'btn-primary';
    grade.textContent = t('quiz.grade');
    row.appendChild(grade);
    const status = document.createElement('span');
    status.className = 'quiz-status';
    row.appendChild(status);
    item.appendChild(row);

    const result = document.createElement('div');
    result.className = 'quiz-result hidden';
    item.appendChild(result);

    grade.addEventListener('click', async () => {
      grade.disabled = true;
      ta.disabled = true;
      status.textContent = t('quiz.grading');
      try {
        const res = await fetch(
          `/api/curricula/${CID}/nodes/${encodeURIComponent(node.id)}/grade`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              question_text: q.text, question_id: q.id, answer: ta.value, lang: currentLang(),
            }),
          });
        const r = await readBody(res);
        // サーバー側の失敗を、そのまま「あと少しです」として描画してはいけない。
        // r.correct が無いだけで partial 扱いになり、採点が動いていないことが
        // 学習者から見えなくなる（実際にこれで「進めない」と報告された）。
        if (!res.ok) throw new Error(r.detail || t('quiz.failed'));
        status.textContent = '';
        renderGrade(result, r);
      } catch (err) {
        status.textContent = String(err.message || err);
      } finally {
        grade.disabled = false;
        ta.disabled = false;
      }
    });

    body.appendChild(item);
  });
}

/* ------------------------------------------------ 先生役の反応（作り置き）
 *
 * 表情は先に作ってある（scripts/make_mascot_poses.py）。学習中に生成すると
 * 待ち時間が入り、支援ではなく邪魔になる。差し替えるだけなので即時・無料。
 *
 * **根拠のない賞賛はしない。**
 *
 * 採点は点数ではなく「どの要点を押さえたか／落としたか」を返す。反応は
 * その実際の結果に結びつける。曖昧な答えを褒めれば、学習者は「これで
 * 通じた」と学んでしまう。それは理解度を下げる方向の学習である。
 *
 * だから喜ぶのは全部押さえたときだけ。半分なら頷くにとどめ、落としたときは
 * 責めずに本を開く。表情は判定そのものではなく、判定の運び手。
 */

const MOODS = ['cheer', 'nod', 'point', 'proud', 'think', 'welcome'];
const MOOD_HOLD_MS = 4200;      // 見て分かる長さ。長すぎると貼り付いて見える
let moodTimer = null;
let moodStreak = 0;             // 続けて全部押さえた回数

/** 先生役の表情を変える。しばらくしたら元へ戻る。 */
function setMood(name, { hold = MOOD_HOLD_MS } = {}) {
  if (!tutor || !MOODS.includes(name)) return;
  clearTimeout(moodTimer);

  const next = `/mascot/${name}.png`;
  // 同じ絵に差し替えても動きが出ないので、いったん外してから当てる。
  tutor.classList.remove('mood-in');
  void tutor.offsetWidth;
  tutor.src = next;
  tutor.classList.add('mood-in');

  if (hold > 0) moodTimer = setTimeout(restMood, hold);
}

/** 平常の姿へ戻す。 */
function restMood() {
  if (!tutor) return;
  clearTimeout(moodTimer);
  tutor.classList.remove('mood-in');
  tutor.src = '/mascot.png?v=1';
}

/** 採点の結果から、どの反応が妥当かを決める。
 *
 * ここで見るのは**実際に押さえた要点の数**であって、当たったかどうかの
 * 印象ではない。全部押さえたときだけ喜ぶ。
 */
function moodForGrade(r) {
  const missing = (r.missing || []).length;
  const covered = (r.covered || []).length;

  if (missing === 0 && covered > 0) {
    moodStreak += 1;
    // 続けて押さえているときだけ、少し得意げになる。
    // 毎回同じ喜び方だと、反応が結果を見ていないように見える。
    return moodStreak >= 3 ? 'proud' : 'cheer';
  }
  moodStreak = 0;
  if (covered > 0) return 'nod';     // 半分は取れている。そこは認める
  return 'point';                    // 落とした。責めずに、一緒に見る
}

function renderGrade(box, r) {
  box.innerHTML = '';
  box.classList.remove('hidden');
  box.classList.toggle('is-correct', !!r.correct);

  // 判定が出た瞬間に、先生役も同じことを言う。
  //
  // 地面に立っている先生役は覆いの裏なので見えない。反応は**視線のある所**、
  // つまり判定文のすぐ隣に出す。別の場所で反応しても気づかれない。
  const mood = moodForGrade(r);
  const face = document.createElement('img');
  face.className = 'quiz-mood mood-in';
  face.src = `/mascot/${mood}.png`;
  face.alt = '';
  box.appendChild(face);

  const verdict = document.createElement('p');
  verdict.className = 'quiz-verdict';
  verdict.textContent = r.correct ? t('quiz.correct') : t('quiz.partial');
  box.appendChild(verdict);

  if (r.feedback) {
    const fb = document.createElement('p');
    fb.className = 'quiz-feedback';
    fb.textContent = r.feedback;
    box.appendChild(fb);
  }

  for (const [key, list, cls] of [
    ['quiz.covered', r.covered || [], 'ok'],
    ['quiz.missing', r.missing || [], 'ng'],
  ]) {
    if (!list.length) continue;
    const label = document.createElement('p');
    label.className = 'quiz-plabel';
    label.textContent = t(key);
    box.appendChild(label);
    const ul = document.createElement('ul');
    ul.className = `quiz-points ${cls}`;
    for (const p of list) {
      const li = document.createElement('li');
      li.textContent = p;
      ul.appendChild(li);
    }
    box.appendChild(ul);
  }

  if (r.graded_by) {
    const by = document.createElement('p');
    by.className = 'quiz-by';
    by.textContent = t('quiz.gradedBy', { by: r.graded_by });
    box.appendChild(by);
  }

  // 答案からつまずきを検出して、カリキュラム自体が変わった場合。
  // 黙って構造だけ変えてはいけない。何がなぜ変わったかを必ず添える。
  if (r.adaptation && r.adaptation.mutated) {
    const ad = document.createElement('div');
    ad.className = 'quiz-adapt';

    const head = document.createElement('p');
    head.className = 'quiz-adapt-head';
    head.textContent = t('quiz.adapted');
    ad.appendChild(head);

    const why = document.createElement('p');
    why.className = 'quiz-adapt-why';
    why.textContent = r.adaptation.message || '';
    ad.appendChild(why);

    box.appendChild(ad);

    // 会話の履歴にも残す。あとから経緯を追えるようにするため。
    addMsg('agent', {
      text: `${t('quiz.adapted')}
${r.adaptation.message || ''}`,
    });

    // 答案からの変異こそ、この仕組みの核心である。
    // 以前はここが setStageMode('map') だけで、地図は静かに描き替わるだけだった。
    // 学習者は「自分の答案が経路を変えた」ことに気づけない。会話側に一文
    // 出るだけでは、変わったのがどのステップなのかも分からない。
    //
    // 言って変えたときと同じ見せ場を、ここでも出す。
    // むしろ**言っていないのに変わった**こちらの方が、説明を要する。
    //
    // ただし今は採点結果の覆いが載っている。採点を読んでいる最中に
    // 地図へ引き剥がすのは乱暴なので、覆いが取れてから出す。
    pendingSpotlight = r.adaptation;
  }
}

/* ===================================================================
   スライド表示（図解 SVG ＋ 挿絵 画像）

   地図はカリキュラムの「構造」と「変化」を見せるためのもので、
   学ぶ中身そのものは映していない。左エリアが記号的で分かりにくいのは
   そのため。スライドはその不足を埋める。

   図解と挿絵は役割が違う。図解は「何が起きているか」を線と矢印で示し、
   挿絵は「何の話か」を一目で掴ませる。片方だけでは足りない。
   =================================================================== */

const modeToggle = document.getElementById('stage-mode');
const slideBox = document.getElementById('slide');
const slideDiagram = document.getElementById('slide-diagram');
const slideIllust = document.getElementById('slide-illust');

let stageMode = 'map';          // map | slide | cards
let slideIndex = 0;             // 推奨着手順での位置
let visualState = {};           // node_id -> {diagram, illustration, video}
let mediaPlan = {};             // node_id -> {diagram, illustration, video, video_reason}

async function refreshVisualState() {
  try {
    const res = await fetch(`/api/curricula/${CID}/visuals`);
    if (res.ok) visualState = await res.json();
  } catch (_) { /* 無くても地図は動く */ }
}

/** どのステップにどの形が要るか、エージェントの判断を取ってくる。
 *
 * これを見ずに全部作っていた。エージェントが「このステップは図解だけで
 * よい」と決めていても、画面は挿絵を勝手に作りに行く。**払わなくてよい
 * 費用を払い**、間に合わなければ空の箱が残る（収録で映った）。
 *
 * 判断層を作りながら、使う側が見ていなければ意味がない。
 */
async function refreshMediaPlan() {
  try {
    const res = await fetch(`/api/curricula/${CID}/media_plan?lang=${currentLang()}`);
    if (res.ok) mediaPlan = (await res.json()).plans || {};
  } catch (_) { /* 取れなければ従来どおり全部出す */ }
}

/** このステップに、この形の資料が要るか。判断が無ければ要るものとみなす。 */
function wants(nodeId, kind) {
  const plan = mediaPlan[nodeId];
  if (!plan) return true;
  return !!plan[kind];
}

/** スライドで辿る順序。参照資料は含めず、推奨着手順で並べる。 */
function slideNodes() {
  if (!lastView) return [];
  return lastView.nodes
    .filter(n => !n.is_reference && n.order)
    .sort((a, b) => a.order - b.order);
}

/** 先生役が本文に重なるなら引っ込める。
 *
 *  常に余白を空けておくと、本文が短いときに無駄な空白が残る。
 *  重なる時だけ消す方が、どちらの場合も収まりが良い。
 *  実際に、スライドの要約が犬の上まで伸びて読めなくなっていた。
 */
function syncTutorClearance() {
  if (tutor.classList.contains('hidden')) return;

  // 本文の下端が犬の上端に届いているかを見る。
  const t = tutor.getBoundingClientRect();
  const blockers = stageMode === 'slide'
    ? ['.slide-side', '.slide-summary', '.slide-actions']
    : stageMode === 'cards'
      ? ['.card-face', '.cards-actions', '.cards-note']
      : [];

  const hit = blockers.some(sel => {
    const el = document.querySelector(sel);
    if (!el) return false;
    const r = el.getBoundingClientRect();
    if (r.width === 0) return false;
    return !(r.right < t.left || r.left > t.right || r.bottom < t.top || r.top > t.bottom);
  });
  tutor.classList.toggle('is-hidden', hit);
}

function setStageMode(mode, opts = {}) {
  stageMode = mode;
  modeToggle.querySelectorAll('button').forEach(b => {
    const active = b.dataset.mode === mode;
    b.classList.toggle('is-active', active);
    b.setAttribute('aria-pressed', active ? 'true' : 'false');
  });
  svg.classList.toggle('hidden', mode !== 'map');
  slideBox.classList.toggle('hidden', mode !== 'slide');
  cardsBox.classList.toggle('hidden', mode !== 'cards');
  if (mode === 'slide') renderSlide(opts.index);
  if (mode === 'cards') startReview();
  requestAnimationFrame(syncTutorClearance);
}

modeToggle.addEventListener('click', (e) => {
  const btn = e.target.closest('button[data-mode]');
  if (btn) setStageMode(btn.dataset.mode);
});

slideBox.querySelectorAll('.nav-btn').forEach(btn => {
  btn.addEventListener('click', () => {
    const list = slideNodes();
    if (!list.length) return;
    slideIndex = (slideIndex + Number(btn.dataset.step) + list.length) % list.length;
    renderSlide();
  });
});

function renderSlide(index) {
  const list = slideNodes();
  if (!list.length) return;
  if (index !== undefined) slideIndex = index;
  slideIndex = Math.max(0, Math.min(slideIndex, list.length - 1));
  const node = list[slideIndex];

  slideBox.querySelector('.slide-kicker').textContent =
    t('slide.stepOf', { n: slideIndex + 1, total: list.length });
  slideBox.querySelector('h3').textContent = node.title;
  slideBox.querySelector('.slide-meta').textContent = [
    nodeTypeLabel(node.type), difficultyLabel(node.difficulty),
    node.minutes ? `${node.minutes}${t('count.minutes')}` : null,
  ].filter(Boolean).join(' · ');
  slideBox.querySelector('.nav-pos').textContent = `${slideIndex + 1} / ${list.length}`;
  slideBox.querySelector('.slide-summary').textContent = node.summary || '';

  renderVisual(node, 'diagram', slideDiagram);

  // 挿絵が要らないと判断されたステップでは、枠ごと畳んで図解を広げる。
  // 空の箱を残すと「読み込みに失敗した」に見える。判断の結果であって、
  // 失敗ではない。
  // 枠だけ畳む。要約と操作はそのまま右の列に残るので、崩れない。
  const needIllust = wants(node.id, 'illustration');
  slideIllust.classList.toggle('hidden', !needIllust);
  if (needIllust) renderVisual(node, 'illustration', slideIllust);
  else slideIllust.innerHTML = '';
  renderSlideActions(node);
  requestAnimationFrame(syncTutorClearance);
  prefetchNextVisual();
}

/** 図解・挿絵の枠。生成済みなら表示、無ければ生成ボタンを出す。 */
/* ===================================================================
   図は黙って用意する

   文字だけの学習は続かない。図解は1枚 $0.005、挿絵は $0.02 と安く、
   押させる理由がない。ステップを開いたら勝手に作る。

   高いもの（概念動画 $0.90）だけは今までどおり明示的に押してもらう。
   単価が3桁違うものを同じ扱いにはできない。

   上限に達したときだけボタンに戻す。黙って何も出ないより、
   「今日はここまで」と分かる方がよい。
   =================================================================== */

const generating = new Set();

async function autoGenerate(node, kind, box) {
  const key = `${node.id}:${kind}`;
  if (generating.has(key)) return;
  generating.add(key);

  const wait = document.createElement('p');
  wait.className = 'gen-wait';
  wait.textContent = t('slide.generating');
  box.appendChild(wait);

  try {
    const res = await fetch(
      `/api/curricula/${CID}/nodes/${encodeURIComponent(node.id)}/${kind}`
      + `?generate=true&lang=${currentLang()}`, { headers: withUser() });

    if (res.status === 429) {
      // 上限。ここだけは押してもらう形に戻す。
      box.innerHTML = '';
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'gen-btn';
      btn.textContent = t(kind === 'diagram' ? 'slide.makeDiagram' : 'slide.makeIllust');
      btn.addEventListener('click', () => generateVisual(node, kind, box, btn));
      box.appendChild(btn);
      return;
    }
    if (!res.ok) throw new Error('failed');

    if (!visualState[node.id]) visualState[node.id] = {};
    visualState[node.id][kind] = true;
    renderVisual(node, kind, box);
  } catch (_) {
    box.innerHTML = '';
    const p = document.createElement('p');
    p.className = 'gen-wait';
    p.textContent = t('slide.failed');
    box.appendChild(p);
  } finally {
    generating.delete(key);
  }
}

/** 次のステップの図を先に作っておく。
 *
 *  読んでいる間に用意できていれば、送った瞬間に出る。
 *  安い図解だけにする。挿絵まで先回りすると、見ないぶんまで作ることになる。
 */
function prefetchNextVisual() {
  const list = slideNodes();
  const next = list[slideIndex + 1];
  if (!next) return;
  if (visualState[next.id] && visualState[next.id].diagram) return;
  const key = `${next.id}:diagram`;
  if (generating.has(key)) return;
  generating.add(key);
  fetch(`/api/curricula/${CID}/nodes/${encodeURIComponent(next.id)}/diagram`
        + `?generate=true&lang=${currentLang()}`, { headers: withUser() })
    .then(r => {
      if (r.ok) {
        if (!visualState[next.id]) visualState[next.id] = {};
        visualState[next.id].diagram = true;
      }
    })
    .catch(() => {})
    .finally(() => generating.delete(key));
}

function renderVisual(node, kind, box) {
  const have = visualState[node.id] && visualState[node.id][kind];
  box.innerHTML = '';
  box.classList.toggle('is-empty', !have);

  if (!have) {
    // 押されるまで作らない、では図が出ないまま終わる。
    // 学習者はステップを開いた時点で図を見たいのであって、
    // 「図解を作る」という作業を頼まれたいわけではない。
    autoGenerate(node, kind, box);
    return;
  }

  if (kind === 'illustration') {
    const img = document.createElement('img');
    img.src = `/api/curricula/${CID}/nodes/${encodeURIComponent(node.id)}/illustration`;
    img.alt = node.title;
    box.appendChild(img);
    return;
  }

  // 図解は SVG を差し込む。サーバー側で script・外部参照を落としてある。
  fetch(`/api/curricula/${CID}/nodes/${encodeURIComponent(node.id)}/diagram`)
    .then(r => r.ok ? r.text() : Promise.reject())
    .then(svgText => { box.innerHTML = svgText; })
    .catch(() => { box.textContent = t('slide.failed'); });
}

async function generateVisual(node, kind, box, btn) {
  const before = btn.textContent;
  btn.disabled = true;
  btn.textContent = t('slide.generating');
  try {
    const url = `/api/curricula/${CID}/nodes/${encodeURIComponent(node.id)}/`
      + `${kind}?generate=true&lang=${currentLang()}`;
    const res = await fetch(url, { headers: withUser() });
    if (await handleBudget(res)) { btn.textContent = before; btn.disabled = false; return; }
    if (!res.ok) throw new Error('failed');
    if (!visualState[node.id]) visualState[node.id] = {};
    visualState[node.id][kind] = true;
    renderVisual(node, kind, box);
  } catch (_) {
    btn.disabled = false;
    btn.textContent = t('slide.failed');
  }
}

function renderSlideActions(node) {
  const box = slideBox.querySelector('.slide-actions');
  box.innerHTML = '';

  const quiz = document.createElement('button');
  quiz.type = 'button';
  quiz.className = 'btn-primary';
  quiz.textContent = t('quiz.open');
  quiz.addEventListener('click', () => openQuiz(node));
  box.appendChild(quiz);

  if (visualState[node.id] && visualState[node.id].video) {
    const v = document.createElement('button');
    v.type = 'button';
    v.className = 'btn-ghost';
    v.textContent = t('detail.watchVideo');
    v.addEventListener('click', () => openVideo(node));
    box.appendChild(v);
  }
}

/* ------------------------------------------- 音声ブリーフィング（Cloud TTS） */

const briefBtn = document.getElementById('briefing');

briefBtn.addEventListener('click', async () => {
  const label = briefBtn.querySelector('span');
  const original = label.textContent;
  briefBtn.disabled = true;

  try {
    // 動画と同じく、既定では生成しない。キャッシュがあればそれを再生し、
    // 無ければこの明示操作でだけ生成する。押した瞬間に課金が走らないよう
    // 段階を分けている。
    let res = await fetch(`/api/curricula/${CID}/briefing?lang=${currentLang()}`);
    if (res.status === 404) {
      label.textContent = t('brief.generating');
      res = await fetch(
        `/api/curricula/${CID}/briefing?lang=${currentLang()}&generate=true`,
        { headers: withUser() });
      if (await handleBudget(res)) { label.textContent = t('brief.listen'); return; }
    }
    if (!res.ok) throw new Error('failed');

    const status = await (await fetch(
      `/api/curricula/${CID}/briefing/status?lang=${currentLang()}`)).json();
    openBriefing(status.script || '');
  } catch (_) {
    addMsg('agent', { text: t('brief.failed'), key: 'brief.failed' });
  } finally {
    label.textContent = original;
    briefBtn.disabled = false;
  }
});

function openBriefing(script) {
  overlay((box, close) => {
    const head = document.createElement('div');
    head.className = 'ov-head';
    head.innerHTML = `<div><h3></h3><p class="ov-meta"></p></div>`;
    head.querySelector('h3').textContent = t('brief.title');
    head.querySelector('.ov-meta').textContent = t('brief.caption');

    const btn = document.createElement('button');
    btn.className = 'btn-ghost';
    btn.type = 'button';
    btn.textContent = t('detail.close');
    btn.addEventListener('click', close);
    head.appendChild(btn);
    box.appendChild(head);

    const body = document.createElement('div');
    body.className = 'ov-body';

    const audio = document.createElement('audio');
    audio.src = `/api/curricula/${CID}/briefing?lang=${currentLang()}`;
    audio.controls = true;
    audio.autoplay = true;
    audio.style.width = '100%';
    body.appendChild(audio);

    if (script) {
      const p = document.createElement('p');
      p.className = 'brief-script';
      p.textContent = script;
      body.appendChild(p);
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
    btn.textContent = t('detail.close');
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
    foot.textContent = t('video.caption');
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
    connBadge.textContent = t('conn.subscribed');
    connBadge.className = 'conn conn-on';
  };
  es.onmessage = (ev) => {
    const view = JSON.parse(ev.data);
    if (view.error) { console.warn('stream error', view.error); return; }
    render(view);
  };
  es.onerror = () => {
    connBadge.textContent = t('conn.reconnecting');
    connBadge.className = 'conn conn-off';
  };
}

/* ===================================================================
   起動
   =================================================================== */

(async function boot() {
  // 文字の収まりは getComputedTextLength() で実測して決めている。
  // Web フォントが届く前に測ると、代替フォントの細い字で「収まる」と判定され、
  // 本来のフォントに切り替わった瞬間にカードからはみ出す。
  // 回線の遅い環境で実際に起きた（収録用のブラウザで再現）。
  //
  // 待ちきれなくても描画は始める。フォントが後から来た場合は下で描き直す。
  try {
    await Promise.race([
      document.fonts.ready,
      new Promise(r => setTimeout(r, 3000)),
    ]);
  } catch (_) { /* 対応していない環境では素通り */ }

  document.documentElement.setAttribute('lang', currentLang());
  applyStaticStrings();
  syncLangToggle();
  syncInputLang();
  syncSendLabel();
  await refreshVideoState();
  await refreshVisualState();
  await refreshDueBadge();
  refreshMediaPlan();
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

  // フォントが遅れて届いた場合の描き直し。上の待ちを打ち切った後に
  // 切り替わると、測り直さない限り崩れたままになる。
  if (document.fonts && document.fonts.ready) {
    document.fonts.ready.then(() => {
      if (lastView) { firstPaint = true; render(lastView); }
    });
  }
})();









/* ===================================================================
   復習（フラッシュカード）と、忘却によるノードの再浮上

   ここは単体の暗記機能ではない。忘れた回数が溜まったステップは
   学習経路へ戻る。カードは「思い出せたか」を測る計器であって、
   目的はカリキュラムを学習者の実際の状態に合わせ続けることにある。

   採点にモデルは使わない。答えを見て自分で判定するのがカードの作法で、
   モデルへ投げても待ち時間と費用が増えるだけになる。
   =================================================================== */

let reviewQueue = [];   // これから見るカード
let reviewIndex = 0;
let reviewFlipped = false;

/** 期限が来た枚数を取り、モード切替のボタンに出す。 */
async function refreshDueBadge() {
  try {
    const res = await fetch(`/api/curricula/${CID}/cards/due`);
    if (!res.ok) return;
    const d = await res.json();
    dueBadge.textContent = String(d.count);
    // 0 枚のときにバッジを出すと、常に何か溜まっているように見える
    dueBadge.classList.toggle('hidden', !d.count);
  } catch (_) { /* 無くても他は動く */ }
}

async function startReview() {
  const note = cardsBox.querySelector('.cards-note');
  note.textContent = '';
  cardsBox.querySelector('.cards-kicker').textContent = t('cards.loading');
  cardsBox.querySelector('.card-front').textContent = '';
  cardsBox.querySelector('.card-back').textContent = '';

  try {
    const res = await fetch(`/api/curricula/${CID}/cards/due`);
    const d = res.ok ? await res.json() : { cards: [], total: 0 };
    reviewQueue = d.cards || [];
    reviewIndex = 0;

    if (!reviewQueue.length) {
      // 「カードがまだ無い」と「全部やり終えた」は別の状態。
      // 同じ文言にすると、作ればいいのか休めばいいのか分からない。
      showReviewEnd(d.total ? t('cards.allDone') : t('cards.none'), !d.total);
      return;
    }
    renderCard();
  } catch (err) {
    cardsBox.querySelector('.cards-kicker').textContent = String(err);
  }
}

function renderCard() {
  const c = reviewQueue[reviewIndex];
  if (!c) { showReviewEnd(t('cards.allDone'), false); return; }

  reviewFlipped = false;
  cardsBox.querySelector('.cards-kicker').textContent = c.node_title || '';
  cardsBox.querySelector('.cards-pos').textContent =
    `${reviewIndex + 1} / ${reviewQueue.length}`;
  cardsBox.querySelector('.card-front').textContent = c.front;

  const back = cardsBox.querySelector('.card-back');
  back.textContent = c.back;
  back.classList.add('hidden');

  cardsBox.querySelector('[data-card="flip"]').classList.remove('hidden');
  cardsBox.querySelector('.rate-row').classList.add('hidden');
  cardsBox.querySelector('.cards-note').textContent = '';
}

/** 復習を終えた／始められないときの表示。 */
function showReviewEnd(message, offerGenerate) {
  cardsBox.querySelector('.cards-kicker').textContent = '';
  cardsBox.querySelector('.cards-pos').textContent = '';
  cardsBox.querySelector('.card-front').textContent = message;
  cardsBox.querySelector('.card-back').classList.add('hidden');
  cardsBox.querySelector('[data-card="flip"]').classList.add('hidden');
  cardsBox.querySelector('.rate-row').classList.add('hidden');

  const note = cardsBox.querySelector('.cards-note');
  note.textContent = '';
  if (!offerGenerate) return;

  // カードが1枚も無いなら、今見ているステップから作れるようにする。
  // 生成はここで初めて走る。モードを開いただけで課金してはいけない。
  const list = slideNodes();
  const node = list[Math.max(0, Math.min(slideIndex, list.length - 1))];
  if (!node) return;

  const btn = document.createElement('button');
  btn.type = 'button';
  btn.className = 'btn-primary';
  btn.textContent = t('cards.make', { title: node.title });
  btn.addEventListener('click', async () => {
    btn.disabled = true;
    btn.textContent = t('cards.making');
    try {
      const res = await fetch(
        `/api/curricula/${CID}/nodes/${encodeURIComponent(node.id)}/cards`
        + `?generate=true&lang=${currentLang()}`, { headers: withUser() });
      if (await handleBudget(res)) { btn.disabled = false; btn.textContent = t('cards.make', { title: node.title }); return; }
      if (!res.ok) throw new Error(await res.text());
      await refreshDueBadge();
      startReview();
    } catch (err) {
      note.textContent = String(err);
      btn.disabled = false;
    }
  });
  note.appendChild(btn);
}

cardsBox.addEventListener('click', async (e) => {
  const flip = e.target.closest('[data-card="flip"]');
  if (flip) {
    reviewFlipped = true;
    cardsBox.querySelector('.card-back').classList.remove('hidden');
    flip.classList.add('hidden');
    cardsBox.querySelector('.rate-row').classList.remove('hidden');
    return;
  }

  const rate = e.target.closest('[data-rate]');
  if (!rate || !reviewFlipped) return;

  const card = reviewQueue[reviewIndex];
  const row = cardsBox.querySelector('.rate-row');
  row.querySelectorAll('button').forEach(b => { b.disabled = true; });

  try {
    const res = await fetch(`/api/curricula/${CID}/cards/review`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        card_id: card.card_id, rating: rate.dataset.rate, lang: currentLang(),
      }),
    });
    const r = await readBody(res);

    // 復習は自己申告なので、採点ほど強く出ない。覚えていたら頷く程度。
    // 忘れたときに落胆を返すと、正直に「忘れた」と押しにくくなる。
    // 正直な申告こそがこの仕組みの入力なので、そこを痛くしてはいけない。
    setMood(rate.dataset.rate === 'knew' ? 'nod' : 'point', { hold: 2600 });

    if (r.adaptation && r.adaptation.mutated) {
      // 忘却を根拠にステップが学習経路へ戻った。
      // 黙って順番を変えると不信になるので、必ず理由を見せる。
      addMsg('agent', {
        text: `${t('cards.resurfaced')}
${r.adaptation.message || ''}`,
      });
      await refreshDueBadge();
      // 忘れたことは自覚しにくい。だからこそ、戻したステップを名指しで見せる。
      startSpotlight(r.adaptation);
      return;
    }
  } catch (err) {
    cardsBox.querySelector('.cards-note').textContent = String(err);
  } finally {
    row.querySelectorAll('button').forEach(b => { b.disabled = false; });
  }

  reviewIndex += 1;
  await refreshDueBadge();
  renderCard();
});
