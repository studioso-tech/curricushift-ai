"""進路の見直し ―― 個々のつまずきではなく、どこへ向かっているかを見る層。

これまで足りなかったこと:
    自己変異はすべて**事後の手当て**だった。

        要点を落とした    → そのステップを分割する
        カードを忘れた    → そのステップを前に戻す
        「難しい」と言われた → 分割する

    どれも「つまずいた箇所を直す」であって、**どこへ向かっているか**を
    見ていない。修理工ではあるが、案内人ではなかった。

    見ていなかったこと:
        - 順調すぎる場合に、深さを上げたり先へ飛ばしたりしない
        - 期日から逆算して、範囲を削る判断をしない
        - 積み上がった全体の傾向を、一度も俯瞰しない

    ここはその層である。個別の答案ではなく、**溜まったものをまとめて**見る。

いつ見直すか:
    毎回やってはいけない。学習者の足元でカリキュラムが揺れ続ける。
    根拠が溜まったときだけ動く。

        1. 節目      — 前回の見直しから学習の記録が一定数たまった
        2. 速すぎる  — 複数のステップを取りこぼしなく通過している
        3. 間に合わない — 残りの所要時間が、期日までに収まらない

    2 と 3 は、待たずに即座に見る。どちらも放置すると損が大きい。
    速すぎる人を退屈なまま進ませるのも、間に合わない人を全部やらせるのも、
    目的から遠ざかる。

何を返すか:
    既存の変異機構をそのまま使う。新しい書き換え方は要らない。
    足りなかったのは「いつ、何を根拠に問い直すか」だけだった。

        深さを上げる／先へ飛ばす → DEMOTE_TO_REFERENCE
        範囲を削る               → DEMOTE_TO_REFERENCE / PREREQ_REWIRE
        順序を変える             → PROMOTE_PRIORITY / PREREQ_REWIRE
        このままで良い           → NO_CHANGE

    「このままで良い」を返せることが重要。変える理由が無いのに変えるのは、
    見直しではなく引っかき回しである。
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

from app import i18n
from app.firestore_client import curriculum_ref, list_nodes
from app.schemas import MutationResult, MutationTrigger, NodeStatus

logger = logging.getLogger("curricushift.direction")

# 前回の見直しから、これだけ学習の記録が溜まったら節目とみなす。
# 小さくすると揺れ、大きくすると気づくのが遅れる。
EVENTS_PER_REVIEW = 6

# 取りこぼしなく通過したステップがこれだけ続いたら「速すぎる」とみなす。
# 2 では偶然が混じる。3 なら傾向と言ってよい。
CLEAN_STEPS_FOR_AHEAD = 3

# 残り時間に対して所要がこの倍数を超えたら「間に合わない」とみなす。
# 1.0 ちょうどで鳴らすと、少しの遅れで毎回動いてしまう。
OVERRUN_RATIO = 1.3

# 同じ理由で続けて見直さないための間隔（学習の記録の件数）。
#
# 「間に合わない」は削っても解消しないことがある。削った直後もまだ
# 足りなければ、次の採点でまた削り、カリキュラムが痩せ細るまで止まらない
# （実測で起きた）。一度手を打ったら、学習が進むまで同じ理由では動かない。
COOLDOWN_EVENTS = 4


@dataclass
class Snapshot:
    """見直しの材料。個々の出来事ではなく、溜まったもの。"""

    total_steps: int = 0
    done_steps: int = 0
    remaining_minutes: int = 0
    quizzed_steps: int = 0
    clean_steps: int = 0          # 一度も取りこぼさずに通ったステップ
    struggled_steps: int = 0      # 要点を落としたステップ
    lapsed_cards: int = 0         # 忘れたカードの枚数
    events: int = 0               # 学習の記録の総数
    goal: str = ""
    outcome: str = ""
    time_budget: str = ""
    deadline: str = ""
    weekly_minutes: int | None = None
    days_left: int | None = None
    step_titles: list[str] = field(default_factory=list)


def _ref(curriculum_id: str):
    return curriculum_ref(curriculum_id).collection("state").document("direction")


def _load_state(curriculum_id: str) -> dict:
    snap = _ref(curriculum_id).get()
    return snap.to_dict() if snap.exists else {}


def _save_state(curriculum_id: str, data: dict) -> None:
    _ref(curriculum_id).set(data)


# 英語の綴り数字。"ten hours a week" が読めないと、英語の学習者では
# 期日の判断が丸ごと効かなくなる（実測で読めていなかった）。
_WORD_NUMBERS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
    "fifteen": 15, "twenty": 20, "thirty": 30, "half": 0.5, "a": 1, "an": 1,
}


def _number_before(low: str, unit_pattern: str) -> float | None:
    """単位の直前の数を取る。数字でも綴りでも拾う。"""
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:" + unit_pattern + r")", low)
    if m:
        return float(m.group(1))
    # 長い綴りから先に試す。"one" を先に並べると "twenty-one" の
    # 一部に当たってしまう。
    words = "|".join(sorted(_WORD_NUMBERS, key=len, reverse=True))
    m = re.search(r"\b(" + words + r")\s+(?:" + unit_pattern + r")", low)
    if m:
        return float(_WORD_NUMBERS[m.group(1)])
    return None


def _weekly_minutes(text: str) -> int | None:
    """「週に11時間くらい」「about ten hours a week」から分を取る。

    取れなければ None。読めない書き方を無理に解釈すると、
    実際より多い／少ない前提で範囲を削ることになる。
    """
    if not text:
        return None
    low = text.lower()
    hours = _number_before(low, r"hours?|hrs?|時間")
    if hours is not None:
        return int(hours * 60)
    mins = _number_before(low, r"minutes?|mins?|分")
    if mins is not None:
        return int(mins)
    return None


def _days_left(text: str) -> int | None:
    """期日までの日数。**相対表現だけ**拾う。

    「11月の統一試験」のような絶対日付は解釈しない。
    以前は「11」を拾って 330 日と読んでいた。誤った残り時間を根拠に
    範囲を削れば、学習計画を壊す。読めないなら期日を根拠にしない方がよい。
    """
    if not text:
        return None
    low = text.lower()

    # 「〜後」「in 〜」のように、今からの長さを表しているものだけ。
    relative = re.search(r"(in|within|あと|残り|後)", low) or re.search(
        r"(\d+|(?:" + "|".join(_WORD_NUMBERS) + r"))\s*"
        r"(weeks?|months?|days?|週間|ヶ月|か月|日後)", low)
    if not relative:
        return None

    for unit, mult in ((r"weeks?|週間?", 7), (r"months?|ヶ月|か月", 30), (r"days?|日", 1)):
        n = _number_before(low, unit)
        if n is not None:
            return int(n * mult)
    return None


def gather(curriculum_id: str) -> Snapshot:
    """溜まったものを集める。"""
    from app import knowledge
    from app.tools import adapt, cards

    nodes = [n for n in list_nodes(curriculum_id) if n.status != NodeStatus.REFERENCE_ONLY]
    done = [n for n in nodes if n.status == NodeStatus.DONE]

    history = adapt.load_history(curriculum_id)
    by_node: dict[str, list] = {}
    for rec in history.records:
        by_node.setdefault(rec.node_id, []).append(rec)

    clean = sum(1 for recs in by_node.values() if all(r.missing == 0 for r in recs))
    struggled = sum(1 for recs in by_node.values() if any(r.missing > 0 for r in recs))

    deck = cards.load_deck(curriculum_id)
    lapsed = sum(1 for c in deck.cards if c.lapses > 0)

    slots = knowledge.load_slots(curriculum_id)
    return Snapshot(
        total_steps=len(nodes),
        done_steps=len(done),
        remaining_minutes=sum(n.estimated_minutes or 0 for n in nodes if n not in done),
        quizzed_steps=len(by_node),
        clean_steps=clean,
        struggled_steps=struggled,
        lapsed_cards=lapsed,
        events=len(history.records) + sum(c.reps + c.lapses for c in deck.cards),
        goal=slots.goal or "",
        outcome=slots.outcome or "",
        time_budget=slots.time_budget or "",
        deadline=slots.deadline or "",
        weekly_minutes=_weekly_minutes(slots.time_budget or ""),
        days_left=_days_left(slots.deadline or ""),
        step_titles=[n.title for n in nodes],
    )


def why_review(snap: Snapshot, state: dict) -> str | None:
    """見直す理由。無ければ None。

    理由の文字列をそのまま判断へ渡す。「なぜ今なのか」を持たない
    見直しは、ただの引っかき回しになる。

    直前に手を打ったばかりなら動かない。特に「間に合わない」は、
    削っても解消しないことがある。そのまま繰り返すと、学習者が何も
    していないのにカリキュラムが削られ続ける。
    """
    since = snap.events - int(state.get("events_at_last_review", 0))
    if state and since < COOLDOWN_EVENTS:
        return None
    # --- 速すぎる ---------------------------------------------------------
    if snap.clean_steps >= CLEAN_STEPS_FOR_AHEAD and snap.struggled_steps == 0:
        return (f"{snap.clean_steps} 個のステップを一度も取りこぼさずに通っています。"
                "見立てた水準より学習者が強い可能性があります。")

    # --- 間に合わない -----------------------------------------------------
    if snap.weekly_minutes and snap.days_left:
        available = snap.weekly_minutes * (snap.days_left / 7)
        if available > 0 and snap.remaining_minutes > available * OVERRUN_RATIO:
            return (f"残りの所要が {snap.remaining_minutes} 分に対し、期日までに"
                    f"確保できるのは約 {int(available)} 分です。全部はこなせません。")

    # --- 節目 -------------------------------------------------------------
    if since >= EVENTS_PER_REVIEW:
        return (f"前回の見直しから学習の記録が {since} 件たまりました。"
                "ここまでの傾向を踏まえて、進路が妥当かを見ます。")

    return None


def evidence_block(snap: Snapshot, reason: str, lang: str) -> str:
    """見直しの根拠。発話ではないので、別の節として渡す。"""
    pace = "不明"
    if snap.weekly_minutes and snap.days_left:
        available = int(snap.weekly_minutes * (snap.days_left / 7))
        pace = f"期日まで約 {snap.days_left} 日、確保できるのは約 {available} 分"

    if i18n.normalize(lang) == "en":
        pace_en = "unknown"
        if snap.weekly_minutes and snap.days_left:
            available = int(snap.weekly_minutes * (snap.days_left / 7))
            pace_en = f"about {snap.days_left} days left, roughly {available} minutes available"
        return f"""

## A checkpoint review (not something the learner said)

This is not a reaction to one wrong answer. It is a look at everything so far.

- Goal: {snap.goal or "(not stated)"}
- Outcome they are aiming for: {snap.outcome or "(not stated)"}
- Progress: {snap.done_steps} of {snap.total_steps} steps done, {snap.remaining_minutes} minutes of work left
- Pace: {pace_en}
- Comprehension: {snap.clean_steps} steps passed cleanly, {snap.struggled_steps} steps where points were missed
- Retention: {snap.lapsed_cards} cards forgotten

Why now: {reason}

Decide whether this path still serves the goal.

- If the learner is stronger than the plan assumed, take work off the path
  (DEMOTE_TO_REFERENCE) rather than making them grind through what they
  already demonstrate.
- If the remaining work cannot fit the time available, cut toward the goal.
  Keep what the outcome requires; move the rest to reference.
- If the order no longer serves the goal, rewire it.
- **If nothing needs to change, return NO_CHANGE.** Changing the map without
  a reason is not guidance, it is interference.

In the rationale, say where they are heading and why you did or did not change
the route. Address the learner, not yourself.
"""

    return f"""

## 節目の見直し（学習者の発話ではありません）

これは1問の誤りへの反応ではなく、ここまで全体を見た判断です。

- 目的: {snap.goal or "（未設定）"}
- 目指す出口: {snap.outcome or "（未設定）"}
- 進捗: {snap.total_steps} ステップ中 {snap.done_steps} 完了、残り {snap.remaining_minutes} 分
- 時間: {pace}
- 理解: 取りこぼし無く通ったステップ {snap.clean_steps} 個、要点を落としたステップ {snap.struggled_steps} 個
- 定着: 忘れたカード {snap.lapsed_cards} 枚

なぜ今か: {reason}

この道のままで目的に届くかを判断してください。

- 見立てより学習者が強いなら、既にできることを延々とやらせず、
  経路から外してください（DEMOTE_TO_REFERENCE）。
- 残りが時間に収まらないなら、目的に向けて削ってください。
  出口に要るものを残し、それ以外を参照資料へ落とします。
- 順序が目的に向いていないなら、つなぎ替えてください。
- **変える必要が無ければ NO_CHANGE を返してください。**
  理由なく地図を変えるのは案内ではなく、引っかき回しです。

rationale には、いまどこへ向かっているのか、なぜ変えた（変えなかった）のかを
学習者に向けて書いてください。
"""


def review(curriculum_id: str, lang: str = i18n.DEFAULT,
           force: bool = False) -> MutationResult | None:
    """節目の見直し。動かす理由が無ければ何もしない。

    Returns:
        書き換えた場合は MutationResult。見送った場合は None。
        None は失敗ではなく「いま動く時ではない」を意味する。
    """
    from app.tools.mutate import mutate_graph

    snap = gather(curriculum_id)
    if snap.total_steps == 0:
        return None

    state = _load_state(curriculum_id)
    reason = "手動での見直し要求です。" if force else why_review(snap, state)
    if not reason:
        return None

    # 先に印を付ける。書き換えの途中で落ちても、同じ節目で回り続けない。
    _save_state(curriculum_id, {
        "events_at_last_review": snap.events,
        "reviewed_at": datetime.now(timezone.utc).isoformat(),
        "reason": reason,
    })

    try:
        result = mutate_graph(
            curriculum_id,
            user_utterance="",
            lang=lang,
            evidence=evidence_block(snap, reason, lang),
            forced_trigger=MutationTrigger.DIRECTION_REVIEW,
        )
    except Exception as exc:
        # 見直しの失敗で学習を止めない。次の節目でまた見る。
        logger.warning("進路の見直しに失敗: %s", exc)
        return None

    return result if result.mutated else None


__all__ = ["Snapshot", "gather", "why_review", "review", "EVENTS_PER_REVIEW"]
