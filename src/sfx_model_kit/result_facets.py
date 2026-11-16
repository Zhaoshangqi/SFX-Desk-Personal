from collections import defaultdict

from .request_context import checkpoint
from .search_tree import catalog_read, validate_members
from .ucs_labels import translated_categories


BATCH_SIZE = 500


def search_result_facets(service, session_id=None, tree_node_id=None):
    if (session_id is None) == (tree_node_id is None):
        raise ValueError("结果分类统计必须且只能指定一个搜索快照或树节点；未扩大范围")
    snapshot = (service.search_tree.load(tree_node_id, service.search_sessions) if tree_node_id is not None
                else service.search_sessions.get(session_id))
    grouped = defaultdict(int)
    with catalog_read(service.database) as connection:
        validate_members(connection, snapshot, identity_cache=service.identity_cache)
        for start in range(0, len(snapshot.rows), BATCH_SIZE):
            checkpoint()
            selected = snapshot.rows["id"][start:start + BATCH_SIZE].tolist()
            rows = connection.execute(
                "SELECT coalesce(details.ucs_category,'') AS category,coalesce(details.ucs_catid,'') AS catid,count(*) AS count "
                "FROM main.audio_files files LEFT JOIN main.audio_details details ON details.file_id=files.id "
                "WHERE files.id IN (" + ",".join("?" for _ in selected) + ") GROUP BY category,catid", selected,
            )
            for row in rows:
                grouped[(row["category"], row["catid"])] += row["count"]
    categories = {}
    uncategorized = 0
    entries = [{"category": category, "catid": catid, "count": count} for (category, catid), count in sorted(grouped.items())]
    for row in translated_categories(entries, service.model_root):
        if not row["category"]:
            uncategorized += row["count"]
            continue
        entry = categories.setdefault(row["category"], {"category": row["category"], "categoryZh": "", "count": 0})
        entry["count"] += row["count"]
        if not entry["categoryZh"]:
            entry["categoryZh"] = row["categoryZh"]
    if sum(entry["count"] for entry in categories.values()) + uncategorized != len(snapshot.rows):
        raise ValueError("结果分类统计与快照成员不一致；未扩大范围")
    checkpoint()
    ordered = sorted(categories.values(), key=lambda entry: (-entry["count"], entry["category"]))
    return {"total": len(snapshot.rows), "categories": ordered, "uncategorized": uncategorized}
