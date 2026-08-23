/* Wayfinder — 画面の言語切替
 *
 * UI の文言だけでなく、エージェントが生成する内容（逆質問、ノード名、変更理由）も
 * 選択言語で出す必要がある。lang は各APIへ送られ、サーバー側のプロンプトに
 * 出力言語の指示として乗る（app/i18n.py）。
 *
 * 既に生成済みのカリキュラムは、作られた時点の言語のまま残る。
 * 切り替えても遡って翻訳はしない（翻訳ではなく再生成になるため、
 * 学習者が積み上げた状態を勝手に作り直すことになる）。
 */

const STRINGS = {
  ja: {
    'lang.other': 'EN',
    'lang.switchTitle': 'Switch to English',

    'top.reset': '最初から',
    'conn.connecting': '接続中…',
    'conn.subscribed': 'Firestore 購読中',
    'conn.reconnecting': '再接続中…',

    'stage.noCurriculum': 'まだカリキュラムはありません',
    'stage.emptyBig': '右の会話から始めてください',
    'stage.emptyDim': '手元の資料を渡すと、ここに学習の地図ができます。',
    'stage.untitled': '（無題）',

    'count.steps': 'ステップ',
    'count.refs': '参照資料',
    'count.minutes': '分',

    'legend.reference': '参照資料',
    'legend.hint': 'ステップをクリックすると詳細が見られます',
    'lane.reference': '参照資料（必須経路から外れたもの）',

    'composer.placeholder': 'メッセージを入力、または資料を添付',
    'composer.attach': '資料を添付',
    'composer.send': '送信',
    'composer.sendFiles': '{n} 件を渡す',
    'composer.remove': '{name} を外す',

    'drop.main': 'ここに資料を落としてください',
    'drop.sub': 'PDF / 画像 / 音声 / テキスト、混ざっていて構いません',

    'chat.askTopic':
      'こんにちは。学習カリキュラムを一緒に作るパートナーです。\n\n'
      + 'まず、**何を学びたいか**を教えてください。\n'
      + 'ざっくりで構いません。「〜が分かるようになりたい」「〜を人に説明できるようになりたい」'
      + 'のような言い方で大丈夫です。',
    'chat.topicExample1': '自分の勘を人に説明できるようにしたい',
    'chat.topicExample2': '仕事で使える形まで理解を深めたい',
    'chat.askMaterials':
      '「{topic}」ですね。\n\n'
      + 'では、手元にある資料をまとめて渡してください。'
      + '講義PDF、走り書きのメモ、撮っただけの板書写真、聞き返していない音声メモ。'
      + '整理されていなくて構いません。散らかったままの方が、むしろ手がかりが多く残っています。',
    // ヒヤリング（資料より先に学習者を知る）。
    // 入口で訊くのは goal / outcome / prior_level の3つだけ。
    // 残りは学習が進む中でエージェントが埋める。訊きすぎると離脱する。
    'chat.askOutcome':
      'その学びの**出口**はどこですか。\n'
      + '同じ題材でも、自分でやるのか人に教えるのかで、組み方が変わります。',
    'chat.outcomePractice': '自分で実践できるようになりたい',
    'chat.outcomeTeach': '人に教える・説明できるようになりたい',
    'chat.outcomeExam': '資格・試験に合格したい',
    'chat.outcomeUndecided': 'まだ決まっていない',
    'chat.askPriorLevel':
      'いま、この分野はどのくらいご存じですか。\n'
      + 'ざっくりで構いません。**正確でなくて大丈夫です**——'
      + '実際の理解度は、この先の理解度チェックで分かります。',
    'chat.priorNone': 'まったくの初学者',
    'chat.priorSome': '基本は知っているが、体系立っていない',
    'chat.priorPractice': '実務でやっているが、理屈は説明できない',
    // 資料の有無を訊く。ここで初めて資料の話になる。
    'chat.askHasMaterials':
      'ありがとうございます。ここまでで、道を引く準備ができました。\n\n'
      + '最後に——**手元に資料はありますか。**\n'
      + '講義PDF、走り書きのメモ、撮っただけの板書写真、聞き返していない音声メモ。'
      + '整理されていなくて構いません。渡していただけると、'
      + '**あなた自身の言い方**に合わせて組めます。',
    'chat.hasMaterials': '資料があります',
    'chat.noMaterials': '手元に資料はありません',
    // 資料なしで始めるときの案内。後から渡せることを必ず伝える。
    'chat.buildingWithoutMaterials':
      'わかりました。伺った内容だけで、まず道を引きます。\n'
      + '資料が見つかったら、**いつでもクリップから渡してください**。',
    'chat.recap':
      '「{title}」の続きですね。\n'
      + '学習中に感じたことを何でも書いてください。'
      + '難しすぎる、もう知っている、締切ができた——そう伝えてもらえれば、'
      + '左の地図そのものを組み替えます。',
    'chat.afterBuild': '進めながら、感じたことをそのまま書いてください。地図の方を作り変えます。',
    'chat.builtAs': '「{title}」として組みました。左の地図をご覧ください。\n\n{rationale}',
    'chat.myMaterials': 'これが手元にある資料です。',
    'chat.readCount': '{n} 件の資料を読みました。',
    'chat.findingHead': '語彙が違うので検索では結びつかない箇所が見つかりました。',
    'chat.needMaterials': 'まだカリキュラムがありません。先に資料を渡してください（クリップから添付できます）。',
    'chat.langSwitched': '表示言語を日本語に切り替えました。ここから先の応答は日本語で行います。',

    'chat.dropInviteMain': '資料をここに落とす、またはクリックして選ぶ',
    'chat.dropInviteSub': 'PDF / 画像 / 音声 / テキスト、混ざっていて構いません',

    'think.ingest': '資料を横断して読んでいます。要約ではなく、資料どうしの関係を探しています…',
    'think.build': 'あなたの答えに合わせて、学習の順序を組み立てています…',
    'think.mutate': '地図を組み替えるべきか考えています…',

    'err.ingest': '資料の読み込みに失敗しました。もう一度試してください。',
    'err.build': 'カリキュラムの生成に失敗しました。',
    'err.chat': '処理に失敗しました。',
    'err.network': '通信に失敗しました: {e}',

    'tag.steps': '{n} ステップ',
    'tag.persona': '傾向: {p}',
    'tag.stepChange': '{a} → {b} ステップ',
    'tag.changed': '{n} 箇所を更新',
    'tag.noChange': '構造は変えていません',

    'quick.tooHard': 'この章は難しすぎる',
    'quick.known': 'ここはもう知っている',
    'quick.deadline': '締切ができた',
    'quick.goalShift': '目的が変わった',
    'quick.tooHard.say': '今の理論のところ、分量が重くて心が折れそうです。もっと噛み砕いてほしい。',
    'quick.known.say': 'その分野は仕事で毎日扱っているので、説明は不要です。',
    'quick.deadline.say': '来週までに間に合わせないといけなくなりました。',
    'quick.goalShift.say': '理論の深掘りはいいので、人に説明する練習を早めにやりたいです。',

    'diff.kicker': 'STRUCTURE CHANGED',
    'bridge.head': 'VOCABULARY MATCHED',
    'bridge.sub': 'あなたの言い方と、教科書の用語が、同じものを指していました。',
    'bridge.yours': 'あなたの言葉',
    'bridge.book': '教科書の言葉',

    // 何を根拠に変えたのか。学習者が言っていない根拠ほど、名指しが要る。
    'trig.user_frustration_signal': 'あなたが「難しい」と言ったので',
    'trig.user_goal_shift': '目的が変わったので',
    'trig.user_pace_request': '進み方の希望から',
    'trig.deadline_constraint': '期日から逆算して',
    'trig.existing_expertise': 'すでに知っていると分かったので',
    'trig.source_updated': '資料が更新されたので',
    'trig.quiz_failure_signal': 'あなたの答案から ―― 言葉にする前に',
    'trig.retention_decay_signal': '忘れかけているカードから',
    'trig.direction_review': 'ここまでを見渡した結果',
    'diff.close': '閉じる',
    'diff.more': 'ほか {n} 件',
    'diff.steps': '{n} ステップ',

    'budget.reached': '本日の生成上限に達しました。明日またお試しください。',
    'mode.cards': '復習',
    'cards.flip': '答えを見る',
    'cards.forgot': '忘れた',
    'cards.hard': 'あやふや',
    'cards.knew': '覚えていた',
    'cards.loading': '読み込み中…',
    'cards.allDone': '今日の復習は終わりです。また間隔をあけてお会いしましょう。',
    'cards.none': 'まだカードがありません。',
    'cards.make': '「{title}」のカードを作る',
    'cards.making': '作成中…',
    'cards.resurfaced': '忘れているステップを学習経路に戻しました',
    'mode.map': '地図',
    'mode.slide': 'スライド',
    'slide.stepOf': 'STEP {n} / {total}',
    'slide.makeDiagram': '図解を作る',
    'slide.makeIllust': '挿絵を作る',
    'slide.generating': '作成中…',
    'slide.failed': '作成できませんでした',

    'detail.prereqLabel': 'これを始める前に終えておくステップ',
    'detail.noPrereq': 'なし（いつでも始められます）',
    'detail.watchVideo': '概念解説動画を見る',
    'detail.close': '閉じる',

    'evidence.label': 'あなたの資料の、この箇所に関係します',
    'evidence.loading': '探しています…',
    'evidence.none': '該当する箇所は見つかりませんでした',

    'quiz.open': '理解度を確認する',
    'quiz.title': '理解度チェック',
    'quiz.loading': '設問を作っています…',
    'quiz.placeholder': '自分の言葉で説明してください',
    'quiz.grade': '採点する',
    'quiz.grading': '採点しています…',
    'quiz.correct': '理解できています',
    'quiz.partial': 'あと少しです',
    'quiz.covered': '押さえられていた点',
    'quiz.missing': '触れられていなかった点',
    'quiz.gradedBy': '採点: {by}',
    'quiz.adapted': 'あなたの答案から、カリキュラムを組み替えました',
    'quiz.failed': '設問を作れませんでした。',

    'brief.listen': '今日の分を聴く',
    'brief.generating': '音声を作っています…',
    'brief.title': '今日の音声ブリーフィング',
    'brief.caption': 'Gemini が原稿を書き、読み上げています',
    'brief.failed': '音声を作れませんでした。',
    'detail.referenceOnly': '参照資料（必須経路外）',
    'detail.order': '推奨着手順 {n} 番目',
    'video.caption': 'Veo が生成した概念解説アニメーション',
    'video.play': '概念解説動画を再生',

    'reset.confirm': 'カリキュラムと会話を消して、最初からやり直しますか？',

    'type.concept': '直感的理解',
    'type.theory': '理論',
    'type.hands_on': '実践',
    'type.project': '統合課題',
    'type.application': '応用',
    'type.quiz': '確認',

    'diff.easy': 'やさしい',
    'diff.medium': 'ふつう',
    'diff.hard': '手ごわい',

    'mut.NODE_SPLIT': 'ステップを分割しました',
    'mut.PREREQ_REWIRE': '順序をつなぎ替えました',
    'mut.DEMOTE_TO_REFERENCE': '必須経路から外しました',
    'mut.PROMOTE_PRIORITY': '優先順位を繰り上げました',
    'mut.NO_CHANGE': '構造は変えていません',

    'persona.practice_first': '手を動かしてから理解する',
    'persona.theory_first': '原理を押さえてから進む',
    'persona.visual': '図解で理解する',
    'persona.teaching_oriented': '人に説明することを前提に学ぶ',
    'persona.unknown': '未判定',
  },

  en: {
    'lang.other': '日本語',
    'lang.switchTitle': '日本語に切り替える',

    'top.reset': 'Start over',
    'conn.connecting': 'Connecting…',
    'conn.subscribed': 'Firestore live',
    'conn.reconnecting': 'Reconnecting…',

    'stage.noCurriculum': 'No curriculum yet',
    'stage.emptyBig': 'Start from the conversation on the right',
    'stage.emptyDim': 'Hand over your materials and your learning map appears here.',
    'stage.untitled': '(untitled)',

    'count.steps': 'steps',
    'count.refs': 'reference',
    'count.minutes': 'min',

    'legend.reference': 'reference',
    'legend.hint': 'Click a step to see its detail',
    'lane.reference': 'Reference material (off the required path)',

    'composer.placeholder': 'Type a message, or attach your materials',
    'composer.attach': 'Attach materials',
    'composer.send': 'Send',
    'composer.sendFiles': 'Hand over {n}',
    'composer.remove': 'Remove {name}',

    'drop.main': 'Drop your materials here',
    'drop.sub': 'PDF / images / audio / text — mixed formats are fine',

    'chat.askTopic':
      "Hello. I'm your partner for building a learning curriculum.\n\n"
      + 'First, tell me **what you want to learn**.\n'
      + 'Rough is fine — something like "I want to understand X" or '
      + '"I want to be able to explain X to other people".',
    'chat.topicExample1': 'I want to explain my instincts to other people',
    'chat.topicExample2': 'I want to understand this well enough to use it at work',
    'chat.askMaterials':
      'Got it — "{topic}".\n\n'
      + 'Now hand me whatever material you have: lecture PDFs, scribbled notes, '
      + 'photos of a whiteboard you never revisited, voice memos you never played back. '
      + "It doesn't need to be organized. Messy material leaves more clues, not fewer.",
    // Intake (know the learner before asking for materials).
    // Only goal / outcome / prior_level are asked at the door.
    // The rest fills in as learning proceeds. Asking more loses people.
    'chat.askOutcome':
      'Where does this learning **come out**?\n'
      + 'The same subject is built differently depending on whether you will '
      + 'do it yourself or teach it to someone else.',
    'chat.outcomePractice': 'I want to be able to do it myself',
    'chat.outcomeTeach': 'I want to teach or explain it to others',
    'chat.outcomeExam': 'I want to pass an exam or certification',
    "chat.outcomeUndecided": "I have not decided yet",
    'chat.askPriorLevel':
      'How much of this do you already know?\n'
      + 'Rough is fine. **It does not need to be accurate** — your real level '
      + 'will show up in the comprehension checks later.',
    'chat.priorNone': 'Complete beginner',
    'chat.priorSome': 'I know the basics, but not in any order',
    'chat.priorPractice': 'I do it at work, but cannot explain why it works',
    // Now, and only now, ask about materials.
    'chat.askHasMaterials':
      'Thank you. That is enough to draw a route.\n\n'
      + 'One last thing — **do you have any material on hand?**\n'
      + 'Lecture PDFs, scribbled notes, photos of a whiteboard you never '
      + 'revisited, voice memos you never played back. It does not need to be '
      + 'organized. If you hand them over, I can build this in **your own words**.',
    'chat.hasMaterials': 'I have some material',
    'chat.noMaterials': 'I have nothing on hand',
    // Starting without materials. Always say they can add them later.
    'chat.buildingWithoutMaterials':
      'Understood. I will draw the route from what you told me.\n'
      + 'If you find material later, **hand it over any time using the clip**.',
    'chat.recap':
      'Picking up "{title}".\n'
      + 'Tell me anything you notice while you study. Too hard, already know this, '
      + 'a deadline just landed — say so, and I will rebuild the map on the left.',
    'chat.afterBuild': 'As you go, just say what you notice. I will reshape the map.',
    'chat.builtAs': 'Built it as "{title}". Take a look at the map on the left.\n\n{rationale}',
    'chat.myMaterials': 'Here is what I have.',
    'chat.readCount': 'I read {n} materials.',
    'chat.findingHead': 'I found places that search would never connect, because the vocabulary differs.',
    'chat.needMaterials': 'There is no curriculum yet. Hand me your materials first (use the clip button).',
    'chat.langSwitched': 'Switched to English. I will respond in English from here.',

    'chat.dropInviteMain': 'Drop materials here, or click to choose',
    'chat.dropInviteSub': 'PDF / images / audio / text — mixed formats are fine',

    'think.ingest': 'Reading across your materials. Not summarizing them — looking for how they relate…',
    'think.build': 'Shaping the learning order around your answer…',
    'think.mutate': 'Deciding whether the map should change…',

    'err.ingest': 'Could not read the materials. Please try again.',
    'err.build': 'Could not build the curriculum.',
    'err.chat': 'Something went wrong.',
    'err.network': 'Network error: {e}',

    'tag.steps': '{n} steps',
    'tag.persona': 'style: {p}',
    'tag.stepChange': '{a} → {b} steps',
    'tag.changed': '{n} updated',
    'tag.noChange': 'structure unchanged',

    'quick.tooHard': 'This part is too hard',
    'quick.known': 'I already know this',
    'quick.deadline': 'A deadline came up',
    'quick.goalShift': 'My goal changed',
    'quick.tooHard.say': 'This theory section is too heavy and I am about to give up. Please break it down.',
    'quick.known.say': 'I work with this every day, so I do not need it explained.',
    'quick.deadline.say': 'I now have to be ready by next week.',
    'quick.goalShift.say': 'Skip the deep theory — I want to practice explaining this to other people sooner.',

    'diff.kicker': 'STRUCTURE CHANGED',
    'bridge.head': 'VOCABULARY MATCHED',
    'bridge.sub': 'Your words and the book’s words were describing the same thing.',
    'bridge.yours': 'YOUR WORDS',
    'bridge.book': 'THE BOOK’S WORDS',

    // Name what the change was based on. The less the learner said it,
    // the more the reason has to be shown.
    'trig.user_frustration_signal': 'because you said it was too hard',
    'trig.user_goal_shift': 'because your goal changed',
    'trig.user_pace_request': 'from how you want to move',
    'trig.deadline_constraint': 'working back from your deadline',
    'trig.existing_expertise': 'because you already know this',
    'trig.source_updated': 'because the material changed',
    'trig.quiz_failure_signal': 'from your answers — before you said a word',
    'trig.retention_decay_signal': 'from the cards you are forgetting',
    'trig.direction_review': 'from looking at the whole path so far',
    'diff.close': 'Dismiss',
    'diff.more': '{n} more',
    'diff.steps': '{n} steps',


    'budget.reached': "You've reached today's generation limit. Please try again tomorrow.",
    'mode.cards': 'Review',
    'cards.flip': 'Show the answer',
    'cards.forgot': 'Forgot',
    'cards.hard': 'Shaky',
    'cards.knew': 'Knew it',
    'cards.loading': 'Loading…',
    'cards.allDone': "That is today's review. See you after the next interval.",
    'cards.none': 'No cards yet.',
    'cards.make': 'Create cards for "{title}"',
    'cards.making': 'Creating…',
    'cards.resurfaced': 'A step you were forgetting is back on the path',
    'mode.map': 'Map',
    'mode.slide': 'Slides',
    'slide.stepOf': 'STEP {n} / {total}',
    'slide.makeDiagram': 'Create the diagram',
    'slide.makeIllust': 'Create the illustration',
    'slide.generating': 'Creating…',
    'slide.failed': 'Could not create it',

    'detail.prereqLabel': 'Finish these before starting this step',
    'detail.noPrereq': 'None — you can start anytime',
    'detail.watchVideo': 'Watch the concept animation',
    'detail.close': 'Close',

    'evidence.label': 'This connects to these passages in your own materials',
    'evidence.loading': 'Searching…',
    'evidence.none': 'No matching passage found',

    'quiz.open': 'Check your understanding',
    'quiz.title': 'Understanding check',
    'quiz.loading': 'Writing the questions…',
    'quiz.placeholder': 'Explain it in your own words',
    'quiz.grade': 'Grade this',
    'quiz.grading': 'Grading…',
    'quiz.correct': "You've got it",
    'quiz.partial': 'Almost there',
    'quiz.covered': 'Points you covered',
    'quiz.missing': 'Points you missed',
    'quiz.gradedBy': 'graded by {by}',
    'quiz.adapted': 'Your answers changed the curriculum',
    'quiz.failed': 'Could not write the questions.',

    'brief.listen': "Listen to today's steps",
    'brief.generating': 'Generating the audio…',
    'brief.title': "Today's audio briefing",
    'brief.caption': 'Script written by Gemini, read aloud',
    'brief.failed': 'Could not generate the audio.',
    'detail.referenceOnly': 'reference only (off the required path)',
    'detail.order': 'recommended order: {n}',
    'video.caption': 'Concept animation generated by Veo',
    'video.play': 'Play the concept animation',

    'reset.confirm': 'Delete the curriculum and this conversation, and start over?',

    'type.concept': 'intuition',
    'type.theory': 'theory',
    'type.hands_on': 'hands-on',
    'type.project': 'project',
    'type.application': 'application',
    'type.quiz': 'check',

    'diff.easy': 'easy',
    'diff.medium': 'medium',
    'diff.hard': 'hard',

    'mut.NODE_SPLIT': 'Split into smaller steps',
    'mut.PREREQ_REWIRE': 'Rewired the order',
    'mut.DEMOTE_TO_REFERENCE': 'Moved off the required path',
    'mut.PROMOTE_PRIORITY': 'Moved up in priority',
    'mut.NO_CHANGE': 'Structure unchanged',

    'persona.practice_first': 'does first, understands after',
    'persona.theory_first': 'grounds in principles first',
    'persona.visual': 'learns through diagrams',
    'persona.teaching_oriented': 'learns in order to teach',
    'persona.unknown': 'not yet determined',
  },
};

function detectLang() {
  const saved = localStorage.getItem('curricushift.lang');
  if (saved && STRINGS[saved]) return saved;
  return (navigator.language || 'en').toLowerCase().startsWith('ja') ? 'ja' : 'en';
}

let LANG = detectLang();

function currentLang() { return LANG; }

function setLang(next) {
  if (!STRINGS[next]) return;
  LANG = next;
  localStorage.setItem('curricushift.lang', next);
  document.documentElement.setAttribute('lang', next);
}

/** {name} 形式の差し込みに対応した文言取得。 */
function t(key, vars) {
  let s = STRINGS[LANG][key];
  if (s === undefined) s = STRINGS.ja[key];
  if (s === undefined) return key;
  if (vars) {
    for (const [k, v] of Object.entries(vars)) s = s.split(`{${k}}`).join(v);
  }
  return s;
}

/** data-i18n / data-i18n-attr が付いた静的要素を貼り替える。 */
function applyStaticStrings(root = document) {
  root.querySelectorAll('[data-i18n]').forEach(el => {
    el.textContent = t(el.getAttribute('data-i18n'));
  });
  root.querySelectorAll('[data-i18n-attr]').forEach(el => {
    // "placeholder:composer.placeholder,title:composer.attach" の形式
    for (const pair of el.getAttribute('data-i18n-attr').split(',')) {
      const [attr, key] = pair.split(':');
      if (attr && key) el.setAttribute(attr.trim(), t(key.trim()));
    }
  });
}

