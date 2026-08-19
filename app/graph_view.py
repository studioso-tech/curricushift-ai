"""グラフを UI が描ける形（レイヤー付き）へ変換する。

レイアウトの方針:
    - 学習の依存関係が縦方向の層になるよう、各ノードの深さを
      「前提ノードの最大深さ + 1」で決める。
    - 参照資料に落ちたノード（reference_only）は本線から外し、
      別レーンにまとめる。DEMOTE_TO_REFERENCE が起きたときに
      「必須経路から外れた」ことが一目で分かるようにするため。
    - 層内の並びは priority 順で決定的にする。実行のたびに順序が変わると
      再描画のたびにノードが跳ねて、変異のアニメーションが読めなくなる。
"""

from __future__ import annotations

from app.schemas import CurriculumNode, NodeStatus

# 参照資料レーンの層番号。本線より必ず下に来るよう十分大きな値を使う。
REFERENCE_LANE = 9999


def _depths(main: list[CurriculumNode]) -> dict[str, int]:
    """本線ノードの深さを求める（前提の最大深さ + 1）。"""
    by_id = {n.node_id: n for n in main}
    depth: dict[str, int] = {}

    def resolve(nid: str, seen: frozenset[str]) -> int:
        if nid in depth:
            return depth[nid]
        node = by_id.get(nid)
        if node is None or nid in seen:
            # 参照資料へ落ちたノードや、万一の循環はここで打ち切る。
            # 循環自体は書き込み前に mutate 側で弾いているが、
            # 表示層が落ちると画面が真っ白になるため保険を置く。
            return 0
        prereqs = [p for p in node.prerequisite_ids if p in by_id]
        value = 0 if not prereqs else 1 + max(resolve(p, seen | {nid}) for p in prereqs)
        depth[nid] = value
        return value

    for node in main:
        resolve(node.node_id, frozenset())
    return depth


def build_view(nodes: list[CurriculumNode], *, title: str = "") -> dict:
    """UI へ渡すグラフ表現を組み立てる。"""
    main = [n for n in nodes if n.status is not NodeStatus.REFERENCE_ONLY]
    refs = [n for n in nodes if n.status is NodeStatus.REFERENCE_ONLY]

    depth = _depths(main)
    main_ids = {n.node_id for n in main}

    # 層ごとにまとめ、層内は priority → node_id で安定させる
    layers: dict[int, list[CurriculumNode]] = {}
    for node in main:
        layers.setdefault(depth.get(node.node_id, 0), []).append(node)
    for bucket in layers.values():
        bucket.sort(key=lambda n: (n.priority, n.node_id))

    refs.sort(key=lambda n: (n.priority, n.node_id))

    # 推奨着手順。層（依存関係）とは別の軸で、priority が小さい順に採番する。
    #
    # PROMOTE_PRIORITY は priority を書き換えるが、前提条件を持つノードは
    # 層構造の上では動けない。そのため層だけを描いていると
    # 「最優先に繰り上げました」と言われたのに画面が一切変わらない、という
    # 事実と表示の乖離が起きる（実際に発生した）。
    # 依存関係は縦の層で、推奨順はこの番号で、それぞれ別に見せる。
    recommended = sorted(main, key=lambda n: (n.priority, n.node_id))
    order_of = {n.node_id: i + 1 for i, n in enumerate(recommended)}

    out_nodes = []
    for layer in sorted(layers):
        for i, node in enumerate(layers[layer]):
            out_nodes.append(_node_dict(node, layer, i, order_of.get(node.node_id)))
    for i, node in enumerate(refs):
        out_nodes.append(_node_dict(node, REFERENCE_LANE, i, None))

    # 辺は本線ノード間のみ描く。参照資料へ落ちたノードへの辺は
    # mutate 側で前提から除去済みだが、表示側でも取りこぼさないようにする。
    edges = [
        {"from": prereq, "to": node.node_id}
        for node in main
        for prereq in node.prerequisite_ids
        if prereq in main_ids
    ]

    return {
        "title": title,
        "nodes": out_nodes,
        "edges": edges,
        "lane_count": len(layers),
        "reference_lane": REFERENCE_LANE,
    }


def _node_dict(node: CurriculumNode, layer: int, index: int, order: int | None) -> dict:
    return {
        "id": node.node_id,
        "title": node.title,
        "type": node.type.value,
        "status": node.status.value,
        "difficulty": node.difficulty.value,
        "minutes": node.estimated_minutes,
        "summary": node.summary,
        "prereqs": list(node.prerequisite_ids),
        "layer": layer,
        "index": index,
        "order": order,  # 推奨着手順（1始まり）。参照資料は None。
        "is_reference": layer == REFERENCE_LANE,
    }


__all__ = ["build_view", "REFERENCE_LANE"]
