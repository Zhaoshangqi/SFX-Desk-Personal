import hashlib
import json


def verify_complete_result_pages(worker, first, page_size=200):
    if not isinstance(page_size, int) or isinstance(page_size, bool) or not 1 <= page_size <= 200:
        raise AssertionError("Invalid result proof page size")
    total = first["total"]
    token = first["sessionId"]
    if not isinstance(total, int) or isinstance(total, bool) or total < 0 or not isinstance(token, str) or not token:
        raise AssertionError("Invalid result proof snapshot")
    rows_digest = hashlib.sha256()
    ids_digest = hashlib.sha256()
    seen = set()
    pages = 0
    for offset in range(0, total + page_size, page_size):
        page = worker.request("search", {"session_id": token, "offset": offset, "limit": page_size}, timeout=60)
        expected_count = min(page_size, max(0, total - offset))
        if page["sessionId"] != token or type(page["total"]) is not int or page["total"] != total or page.get("totalIsExact") is not True:
            raise AssertionError("Result proof changed snapshot identity or exact total")
        if len(page["results"]) != expected_count or page["hasMore"] is not (offset + expected_count < total):
            raise AssertionError("Result proof returned an incomplete or inconsistent page")
        for row in page["results"]:
            file_id = row["id"]
            if not isinstance(file_id, int) or isinstance(file_id, bool) or file_id in seen:
                raise AssertionError("Result proof contains an invalid or repeated file ID")
            seen.add(file_id)
            rows_digest.update(json.dumps(row, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8") + b"\n")
            ids_digest.update(str(file_id).encode("ascii") + b"\n")
        pages += 1
    if len(seen) != total:
        raise AssertionError("Result proof lost complete membership")
    return {"total": total, "pagesIncludingEmptyEnd": pages, "completeRowsSha256": rows_digest.hexdigest(),
            "orderedIdsSha256": ids_digest.hexdigest()}
