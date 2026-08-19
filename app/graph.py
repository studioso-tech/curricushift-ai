"""DAG としての健全性を保証するユーティリティ。

カリキュラムを「状態を持つ有向非巡回グラフ」として扱う以上、
閉路が入り込んだ時点で「次に何を学ぶか」が決定不能になり、製品として破綻する。

エージェントが生成する構造を無検証で Firestore に書くと、
LLM が善意で作った循環参照（A の前提が B、B の前提が A）がそのまま永続化される。
書き込み前に必ずここを通す。

Phase 3（初期グラフ生成）と Phase 4（ミューテーション）の両方から使う。
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass


@dataclass(frozen=True)
class GraphIssue:
    """グラフの不整合。"""

    kind: str  # "cycle" | "dangling_prerequisite" | "duplicate_id"
    detail: str
    node_ids: tuple[str, ...]


def _adjacency(nodes) -> dict[str, list[str]]:
    """prerequisite_ids から「前提 → それを必要とするノード」の隣接表を作る。"""
    adj: dict[str, list[str]] = {n.node_id: [] for n in nodes}
    for node in nodes:
        for prereq in node.prerequisite_ids:
            adj.setdefault(prereq, []).append(node.node_id)
    return adj


def find_issues(nodes) -> list[GraphIssue]:
    """グラフの不整合をすべて洗い出す。

    Args:
        nodes: node_id と prerequisite_ids を持つオブジェクトの列
               （CurriculumNode / NodeDraft のどちらでも通る）。

    Returns:
        検出した問題の一覧。空なら健全。
    """
    issues: list[GraphIssue] = []

    nodes = list(nodes)

    # 0. 空のグラフ
    # 空集合は数学的には非巡回だが、カリキュラムとしては明らかに不正。
    # ここを見逃すと「ノード0件のカリキュラム」が検証を素通りして永続化される
    # （実際に、モデルが nodes フィールドを省略した際にこれが起きた）。
    if not nodes:
        return [GraphIssue("empty_graph", "ノードが1つもありません", ())]

    # 1. ID の重複
    seen: set[str] = set()
    dupes: set[str] = set()
    for node in nodes:
        if node.node_id in seen:
            dupes.add(node.node_id)
        seen.add(node.node_id)
    for dup in sorted(dupes):
        issues.append(GraphIssue("duplicate_id", f"node_id が重複: {dup}", (dup,)))

    # 2. 存在しないノードを前提にしている
    for node in nodes:
        for prereq in node.prerequisite_ids:
            if prereq not in seen:
                issues.append(
                    GraphIssue(
                        "dangling_prerequisite",
                        f"{node.node_id} の前提 {prereq} が存在しません",
                        (node.node_id, prereq),
                    )
                )

    # 3. 閉路
    cycle = find_cycle(nodes)
    if cycle:
        issues.append(
            GraphIssue("cycle", "閉路: " + " -> ".join(cycle), tuple(cycle))
        )

    return issues


def find_cycle(nodes) -> list[str] | None:
    """閉路があれば、その経路を返す。無ければ None。

    深さ優先で探索し、再帰スタック上のノードへ戻る辺を見つけた時点で
    その区間を切り出す。
    """
    prereqs = {n.node_id: list(n.prerequisite_ids) for n in nodes}
    known = set(prereqs)

    WHITE, GRAY, BLACK = 0, 1, 2
    color = {nid: WHITE for nid in prereqs}
    stack: list[str] = []

    def visit(nid: str) -> list[str] | None:
        color[nid] = GRAY
        stack.append(nid)
        for prereq in prereqs.get(nid, []):
            if prereq not in known:
                continue  # dangling は別途 find_issues で報告
            if color[prereq] == GRAY:
                start = stack.index(prereq)
                return stack[start:] + [prereq]
            if color[prereq] == WHITE:
                found = visit(prereq)
                if found:
                    return found
        stack.pop()
        color[nid] = BLACK
        return None

    for nid in prereqs:
        if color[nid] == WHITE:
            found = visit(nid)
            if found:
                return found
    return None


def is_acyclic(nodes) -> bool:
    """閉路が無ければ True。"""
    return find_cycle(nodes) is None


def topological_order(nodes) -> list[str]:
    """学習順序を返す（前提を満たすノードから順に）。

    同じ深さのノードは priority の小さい順、次に node_id 順で安定させる。
    順序が実行のたびに変わると UI のノード配置が揺れるため、決定的にする必要がある。

    Raises:
        ValueError: 閉路がある場合。
    """
    cycle = find_cycle(nodes)
    if cycle:
        raise ValueError("閉路があるため順序を決定できません: " + " -> ".join(cycle))

    by_id = {n.node_id: n for n in nodes}
    indegree = {n.node_id: 0 for n in nodes}
    for node in nodes:
        for prereq in node.prerequisite_ids:
            if prereq in by_id:
                indegree[node.node_id] += 1

    adj = _adjacency(nodes)

    def sort_key(nid: str) -> tuple[int, str]:
        node = by_id[nid]
        return (getattr(node, "priority", 100), nid)

    ready = sorted([nid for nid, d in indegree.items() if d == 0], key=sort_key)
    queue = deque(ready)
    order: list[str] = []

    while queue:
        # 毎回 priority 順を保つため、取り出す前に整列し直す
        pending = sorted(queue, key=sort_key)
        queue = deque(pending)
        nid = queue.popleft()
        order.append(nid)
        for nxt in adj.get(nid, []):
            if nxt not in indegree:
                continue
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                queue.append(nxt)

    return order


__all__ = [
    "GraphIssue",
    "find_issues",
    "find_cycle",
    "is_acyclic",
    "topological_order",
]
