"""Opt-in native workspace QA and offline harness checks; never opens original indexes.

--self-test runs pure validators and the actual JavaScript permission policy in Node.
--source-geometry renders source components/CSS in a headless browser without an API.
Neither mode launches the packaged app, creates audio, or opens a profile database.
Native facet evidence accumulates session/durable/revision calls and validates each
against its observed executed snapshot. Tagged QA reads may only hydrate that same
snapshot (at most three records); they never grant a root search or mutation.
"""

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time
import unittest
import uuid


PROJECT = Path(__file__).resolve().parents[1]
HISTORY_ACTIONS = {"restore", "refresh", "rename", "column", "delete"}


WORKSPACE_GUARD = r"""({enabled = false, libraryId, prefix}) => {
  const owned = new Map(), baseline = new Map();
  let ready = false, seeded = false, pending = null, creationCount = 0;
  const fail = message => { throw new Error(`Workspace QA guard: ${message}`); };
  const signature = group => JSON.stringify([group.id, group.name, [...group.libraryIds].sort()]);
  const parse = result => {
    if (!result || !Array.isArray(result.workspaces) || !Object.hasOwn(result, 'activeId')) fail('invalid state');
    const groups = new Map();
    for (const group of result.workspaces) {
      if (!group || typeof group.id !== 'string' || !group.id || typeof group.name !== 'string' || !group.name
        || !Array.isArray(group.libraryIds) || group.libraryIds.some(id => typeof id !== 'string' || !id)
        || new Set(group.libraryIds).size !== group.libraryIds.length || groups.has(group.id)) fail('invalid group');
      groups.set(group.id, group);
    }
    if (result.activeId !== null && !groups.has(result.activeId)) fail('unknown active ID');
    return groups;
  };
  const safeName = name => typeof prefix === 'string' && /^UI-QA-workspaces-[a-f0-9]{32}$/.test(prefix)
    && [prefix + '-fixture', prefix + '-renamed', prefix + '-empty'].includes(name);
  const safeMembers = ids => Array.isArray(ids) && (ids.length === 0 || ids.length === 1 && ids[0] === libraryId);
  const verifyBaseline = groups => {
    for (const [id, saved] of baseline) if (!groups.has(id) || signature(groups.get(id)) !== saved) fail('existing group changed');
  };
  return {
    authorize() { ready = true; },
    seed(result) {
      if (!ready || seeded || pending || owned.size) fail('unsafe initial state');
      const groups = parse(result);
      if (result.activeId !== null) fail('fixture must initially select all libraries');
      for (const [id, group] of groups) {
        if (group.name.startsWith(prefix)) fail('QA prefix collision');
        baseline.set(id, signature(group));
      }
      seeded = true;
    },
    before(method, params) {
      if (['inspect_soundseeker_index', 'import_index', 'import_soundseeker_index', 'scan_library', 'control_job', 'delete_library'].includes(method)) fail('unsafe original/library action');
      if (method === 'search_result_facets') {
        const keys = Object.keys(params);
        if (keys.length !== 1 || !['session_id', 'tree_node_id'].includes(keys[0])
          || typeof params[keys[0]] !== 'string' || !params[keys[0]]) fail('facets require exactly one snapshot');
      }
      if (method === 'start_scan' && !ready) fail('health not verified');
      if (!['save_workspace', 'select_workspace', 'delete_workspace'].includes(method)) return;
      if (!enabled || !ready || !seeded || pending) fail('workspace writes not authorized');
      if (method === 'save_workspace') {
        if (Object.keys(params).some(key => !['id', 'name', 'library_ids'].includes(key))
          || !safeName(params.name) || !safeMembers(params.library_ids)) fail('unapproved name or libraries');
        if (Object.hasOwn(params, 'id')) {
          if (!owned.has(params.id)) fail('cannot edit existing group');
        } else {
          if (creationCount >= 2 || [...owned.values()].some(group => group.name === params.name)) fail('creation budget or duplicate');
          creationCount++;
        }
      } else {
        if (Object.keys(params).length !== 1 || !Object.hasOwn(params, 'workspace_id')) fail('unexpected workspace parameters');
        if (!(method === 'select_workspace' && params.workspace_id === null) && !owned.has(params.workspace_id)) fail('cannot select/delete unowned group');
      }
      pending = {method, params: structuredClone(params)};
    },
    after(method, params, result) {
      if (!['save_workspace', 'select_workspace', 'delete_workspace'].includes(method)) return;
      if (!pending || pending.method !== method || JSON.stringify(params) !== JSON.stringify(pending.params)) fail('unmatched completion');
      const groups = parse(result);
      verifyBaseline(groups);
      let affected = params.id ?? params.workspace_id;
      if (method === 'save_workspace' && !Object.hasOwn(params, 'id')) {
        const created = [...groups.values()].filter(group => !baseline.has(group.id) && !owned.has(group.id));
        if (created.length !== 1) fail('ambiguous created group');
        affected = created[0].id;
      }
      for (const [id, group] of owned) {
        if (id !== affected && (!groups.has(id) || signature(groups.get(id)) !== signature(group))) fail('other QA group changed');
      }
      if (method === 'save_workspace') {
        const group = groups.get(affected);
        if (!group || group.name !== params.name || JSON.stringify(group.libraryIds) !== JSON.stringify(params.library_ids)) fail('saved group mismatch');
        owned.set(affected, structuredClone(group));
      } else if (method === 'delete_workspace') {
        if (groups.has(affected)) fail('group was not deleted');
        owned.delete(affected);
      } else if (result.activeId !== params.workspace_id) fail('selection mismatch');
      if (groups.size !== baseline.size + owned.size) fail('unexpected extra group');
      if (result.activeId !== null && !owned.has(result.activeId)) fail('selected an existing group');
      pending = null;
    },
    failed(method) { if (pending?.method === method) pending = null; },
    ownedIds() { return [...owned.keys()]; }
  };
}"""


def check_selects(selects):
    assert selects, "Missing readable refinement selects"
    for control in selects:
        assert control["visible"] and control["unclipped"], "Select hidden or clipped"
        assert abs(control["height"] - 28) <= 1, "Select must remain 28px tall"
        assert all(abs(control[key] - 3) <= .1 for key in ("paddingTop", "paddingBottom")), "Select needs 3px vertical padding"
        available = control["height"] - sum(control[key] for key in ("paddingTop", "paddingBottom", "borderTop", "borderBottom"))
        assert control["fontSize"] >= 11 and control["lineHeight"] <= available + .5, "Select text has no readable line box"


def check_history_actions(history):
    assert history["operationDisclosures"] == 0, "History still has an 操作 disclosure"
    rows = {row["id"]: row for row in history["rows"]}
    assert len(rows) == len(history["rows"]) == len(history["actions"]), "Missing/duplicate history row or action rail"
    assert set(rows) == {group["id"] for group in history["actions"]}, "History actions belong to the wrong row"
    for group in history["actions"]:
        row = rows[group["id"]]
        assert not group["disclosure"], "History actions hidden behind disclosure"
        assert HISTORY_ACTIONS == {button["action"] for button in group["buttons"]} and len(group["buttons"]) == len(HISTORY_ACTIONS), "Missing/duplicate history action"
        assert abs(row["height"] - 28) <= 1, "History main row is not 28px"
        if row["persistence"] == "saved" and not row["exceptional"]:
            assert abs(row["itemHeight"] - 28) <= 1, "Normal saved history has a permanent extra line"
        for name in ("mode", "title", "count"):
            bounds = row[name]
            assert bounds["visible"] and bounds["width"] > 0, f"History {name} hidden"
            assert bounds["x"] >= row["x"] - 1 and bounds["x"] + bounds["width"] <= row["x"] + row["width"] + 1, f"History {name} overflows"
        assert row["mode"]["x"] + row["mode"]["width"] <= row["title"]["x"] + 1, "Mode badge must precede the title"
        assert row["title"]["x"] + row["title"]["width"] <= row["count"]["x"] + 1, "Count overlaps title"
        assert abs(row["count"]["x"] + row["count"]["width"] - row["x"] - row["width"]) <= 3, "Count is not right-aligned"
        expected = row["toolsHovered"] or row["actionHovered"] or row["actionFocusWithin"] or row["editing"]
        assert group["revealExpected"] == expected and group["visible"] == expected, "History action visibility does not follow hover/focus/editing"
        assert group["x"] >= row["mode"]["x"] + row["mode"]["width"] - 1, "Actions cover mode badge"
        assert group["x"] + group["width"] <= row["count"]["x"] + 1, "Actions cover result count"
        if row["persistence"] != "saved":
            assert row["statusVisible"], "Pending/failed history status hidden"
        if row["persistence"] in {"failed", "retryable"}:
            assert row["retry"] and row["retry"]["visible"], "History save retry hidden"
        if row.get("error"):
            assert row["error"]["visible"], "History error hidden"
        for button in group["buttons"]:
            assert button["ariaLabel"] and button["textFits"], "History action is unnamed or icon is clipped"
            assert button.get("tabIndex", 0) >= 0, "History action removed from keyboard order"
            assert button["visible"] == expected, "History action hidden when its rail is exposed"
            assert button["y"] >= row["y"] - 1 and button["y"] + button["height"] <= row["y"] + row["height"] + 1, "History action wrapped onto another line"
            if button["focused"] or expected and group["scrollWidth"] <= group["clientWidth"] + 1 and group["fullyInScroll"]:
                assert button["unclipped"], f"Visible/focused history action clipped: {json.dumps({'row': row, 'rail': group, 'button': button}, ensure_ascii=False)}"
                assert button["x"] >= history["x"] - 1 and button["x"] + button["width"] <= history["x"] + history["width"] + 1, "Focused history action overflows horizontally"


def check_fixture(files, selected_id):
    if len(files) != 3 or len({record["id"] for record in files}) != 3 or any(record["library_id"] != selected_id for record in files):
        raise ValueError("--library-workspaces requires exactly three existing audio records, all in the selected fixture library")


def check_source_fixture(files, hashes):
    suffixes = {".wav", ".bwf", ".flac", ".aif", ".aiff", ".mp3", ".ogg", ".m4a", ".wma", ".aac", ".opus"}
    actual = {Path(path).resolve() for path in hashes if Path(path).suffix.lower() in suffixes}
    assert actual == {Path(record["path"]).resolve() for record in files}, "Unindexed audio would expand the three-fixture scan"


def check_result_facets(facets, parent):
    assert parent.get("totalIsExact") is True and parent["total"] == len(parent["results"]), "Need an actual complete exact parent snapshot"
    assert type(facets.get("total")) is int and facets["total"] == parent["total"], "Stale or page-only facet total"
    assert type(facets.get("uncategorized")) is int and facets["uncategorized"] >= 0, "Invalid uncategorized count"
    observed = {}
    for item in facets["categories"]:
        assert isinstance(item.get("category"), str) and item["category"] and item["category"] not in observed, "Invalid/duplicate category"
        assert isinstance(item.get("categoryZh"), str), "Missing native translated category field"
        assert type(item.get("count")) is int and item["count"] > 0, "Invalid category count"
        observed[item["category"]] = item["count"]
    expected = Counter(record.get("ucsCategory") or "" for record in parent["results"])
    assert facets["uncategorized"] == expected.pop("", 0) and observed == dict(expected), "Facet membership differs from complete snapshot"
    assert sum(observed.values()) + facets["uncategorized"] == facets["total"], "Facet counts do not sum to actual total"


def check_snapshot_facet_calls(calls, marker, parent, refreshed=None):
    assert type(marker) is int and 0 <= marker <= len(calls)
    selected = []
    for index, call in enumerate(calls[marker:], marker):
        if call["method"] != "search_result_facets" or call.get("qaRead"):
            continue
        assert call["settled"] and not call.get("error"), "Unsettled or failed result facet request"
        source_index = call.get("snapshotSearchIndex")
        assert type(source_index) is int and 0 <= source_index < index, "Facet has no observed executed snapshot"
        source = calls[source_index]
        assert source["method"] == "search" and not source.get("qaRead") and source["settled"] and not source.get("error")
        assert source["finishedAt"] <= call["at"], "Facets preceded snapshot execution"
        completed = [(position, entry) for position, entry in enumerate(calls[:index])
                     if entry["method"] == "search" and not entry.get("qaRead") and entry["settled"] and not entry.get("error")
                     and entry["finishedAt"] <= call["at"]
                     and not any(later["method"] == "search" and not later.get("qaRead") and later["at"] <= entry["finishedAt"]
                                 for later in calls[position + 1:index])]
        assert completed and completed[-1][0] == source_index, "Facet belongs to a previous or superseded snapshot"
        snapshot = source["result"]
        references = verified_snapshot_references(calls, source_index, call["at"])
        assert call["params"] in references, "Facet scope is not this executed session or its verified durable node"
        current = (refreshed or {}).get(source_index, snapshot)
        check_snapshot_identity(snapshot, current)
        check_result_facets(call["result"], current)
        selected.append(call)
    assert selected, "Missing genuine frontend result facet request"
    check_snapshot_identity(calls[selected[-1]["snapshotSearchIndex"]]["result"], parent)
    assert calls[selected[-1]["snapshotSearchIndex"]]["result"]["sessionId"] == parent["sessionId"], "Latest facets are not for the requested current snapshot"
    return selected


def check_snapshot_identity(original, current):
    assert original.get("totalIsExact") is True and current.get("totalIsExact") is True
    assert original["total"] == current["total"] == len(original["results"]) == len(current["results"]), "Snapshot is not complete"
    assert len({record["id"] for record in current["results"]}) == current["total"], "Duplicate snapshot members"
    for expected, actual in zip(original["results"], current["results"]):
        for field in ("id", "libraryId", "path", "fileName", "score", "keywordScore", "semanticScore"):
            assert field in expected and field in actual and actual[field] == expected[field], f"Snapshot identity/ranking changed: {field}"


def verified_snapshot_references(calls, source_index, before):
    source = calls[source_index]
    snapshot = source["result"]
    references = [{"session_id": snapshot["sessionId"]}]
    if source["params"].get("tree_node_id"):
        references.append({"tree_node_id": source["params"]["tree_node_id"]})
    for receipt in calls:
        if receipt["method"] != "save_search_node" or not receipt["settled"] or receipt.get("error") or receipt["finishedAt"] > before:
            continue
        if receipt["params"].get("session_id") != snapshot["sessionId"]:
            continue
        node_id = receipt["params"].get("node_id")
        saved = receipt.get("result", {})
        assert isinstance(node_id, str) and node_id and saved.get("id") == node_id and saved.get("total") == snapshot["total"], "Durable save receipt identity mismatch"
        for field in ("query", "mode", "filters", "sort"):
            if field in source["params"]:
                assert saved.get("options", {}).get(field) == source["params"][field], "Durable receipt changed executed conditions"
        reference = {"tree_node_id": node_id}
        if reference not in references:
            references.append(reference)
    assert len([reference for reference in references if "tree_node_id" in reference]) <= 1, "Ambiguous durable snapshot binding"
    return references


def wait_snapshot_facets(page, marker, parent, deadline, refreshed=None):
    from verify_library_progress_ui import remaining_ms

    page.wait_for_function("""marker => {
      const state = window.__libraryProgressQA;
      const calls = state.calls.slice(marker).filter(call => call.method === 'search_result_facets' && !call.qaRead);
      const tree = state.calls.filter(call => ['save_search_node', 'update_search_node'].includes(call.method));
      return calls.length > 0 && calls.every(call => call.settled) && tree.every(call => call.settled)
        && performance.now() - Math.max(...[...calls, ...tree].map(call => call.finishedAt ?? call.at)) >= 250
        && [...document.querySelectorAll('.result-categories')].some(element => element.getAttribute('aria-busy') === 'false');
    }""", arg=marker, timeout=remaining_ms(deadline))
    calls = page.evaluate("window.__libraryProgressQA.calls")
    selected = check_snapshot_facet_calls(calls, marker, parent, refreshed)
    references = verified_snapshot_references(calls, selected[-1]["snapshotSearchIndex"], float("inf"))
    durable = next((reference for reference in references if "tree_node_id" in reference), None)
    if durable:
        assert selected[-1]["params"] == durable, "Settled category bar did not prefer its verified durable snapshot"
    return selected


def verify_refreshed_snapshot_facets(page, marker, parent, deadline):
    from verify_library_progress_ui import remaining_ms

    calls = page.evaluate("window.__libraryProgressQA.calls")
    source_index = page.evaluate("window.__libraryProgressQA.currentSearchIndex")
    check_snapshot_identity(calls[source_index]["result"], parent)
    references = verified_snapshot_references(calls, source_index, float("inf"))
    reference = next((candidate for candidate in references if "tree_node_id" in candidate), references[0])
    hydrated = native_request(page, "search", {**reference, "limit": 3, "offset": 0}, deadline)
    check_snapshot_identity(parent, hydrated)
    refreshed = {source_index: hydrated}
    facets = wait_snapshot_facets(page, marker, parent, deadline, refreshed)
    page.wait_for_function("() => window.__libraryProgressQA.calls.filter(call => call.method === 'search_result_facets').every(call => call.settled)", timeout=remaining_ms(deadline))
    calls = page.evaluate("window.__libraryProgressQA.calls")
    facets = check_snapshot_facet_calls(calls, marker, parent, refreshed)
    return {"snapshotReference": reference, "rehydratedSnapshot": hydrated, "frontendCalls": facets, "requestCount": len(facets)}


def check_refinement(call, parent, category, parent_tree_id=None):
    params, result = call["params"], call["result"]
    assert call["settled"] and not call.get("error"), "Category search failed"
    parent_keys = set(params) & {"within_session", "within_tree_node_id"}
    assert len(parent_keys) == 1 and not (set(params) & {"session_id", "tree_node_id"}), "Chip did not refine a complete parent"
    if "within_session" in params:
        assert params["within_session"] == parent["sessionId"], "Wrong parent session"
    else:
        assert parent_tree_id and params["within_tree_node_id"] == parent_tree_id, "Wrong durable parent"
    assert params.get("mode") == "keyword" and params.get("query") == "" and params.get("sort") == "relevance", "Chip requested model reranking"
    assert not any(params.get(key) for key in ("reference_id", "external_reference", "retrieval_policy")), "Chip added AI retrieval"
    assert params["filters"].get("ucsCategory") == category and params.get("offset", 0) == 0
    assert result.get("withinResults") is True and result.get("scopeTotal") == parent["total"], "Refinement scope is not complete"
    refinement = result.get("refinement", {})
    assert refinement.get("policy") == "keyword-refinement-v1" and refinement.get("orderPolicy") == "parent", "No native parent-order refinement evidence"
    raw_category = "" if category == "__uncategorized__" else category
    expected = [record for record in parent["results"] if (record.get("ucsCategory") or "") == raw_category]
    assert result["total"] == len(expected) and result.get("totalIsExact") is True
    assert [record["id"] for record in result["results"]] == [record["id"] for record in expected], "Chip filtered a page or changed order"
    for actual, original in zip(result["results"], expected):
        for field in ("score", "keywordScore", "semanticScore"):
            assert field in actual and actual[field] == original.get(field), f"Refinement replaced parent {field}"


def native_request(page, method, params, deadline):
    from verify_library_progress_ui import remaining_ms

    if method in {"search", "search_result_facets"}:
        observed = page.evaluate("() => ({calls:window.__libraryProgressQA.calls, source:window.__libraryProgressQA.currentSearchIndex})")
        assert type(observed["source"]) is int, "QA read has no observed current snapshot"
        references = verified_snapshot_references(observed["calls"], observed["source"], float("inf"))
        assert {key: value for key, value in params.items() if key in {"session_id", "tree_node_id"}} in references, "QA read escaped the verified current snapshot"
    return page.evaluate("""async ({method, params, timeout}) => {
      const state = window.__libraryProgressQA;
      const snapshotRead = ['search', 'search_result_facets'].includes(method);
      const ticket = {method, params, claimed: false};
      if (snapshotRead) {
        if (state.qaReadTicket) throw new Error('Concurrent QA snapshot read');
        state.checkSnapshotRead(method, params);
        state.qaReadTicket = ticket;
      }
      let timer;
      try { return await Promise.race([
        window.__TAURI_INTERNALS__.invoke('worker_request', {method, params}),
        new Promise((_, reject) => { timer = setTimeout(() => reject(new Error('Workspace QA RPC deadline')), timeout); })
      ]); } finally {
        clearTimeout(timer);
        if (snapshotRead) { state.qaReadTicket = null; if (!ticket.claimed) throw new Error('QA read was not observed by the genuine IPC observer'); }
      }
    }""", {"method": method, "params": params, "timeout": remaining_ms(deadline)})


def settled_call(page, method, marker, deadline):
    from verify_library_progress_ui import remaining_ms

    assert method != "search_result_facets", "Use snapshot-bound accumulated facet checks, not single-call matching"

    page.wait_for_function("""({method, marker}) => window.__libraryProgressQA.calls.slice(marker)
      .some(call => call.method === method && call.settled)""", arg={"method": method, "marker": marker}, timeout=remaining_ms(deadline))
    calls = page.evaluate("({method, marker}) => window.__libraryProgressQA.calls.slice(marker).filter(call => call.method === method)", {"method": method, "marker": marker})
    assert len(calls) == 1 and calls[0]["settled"] and not calls[0].get("error"), f"Unexpected {method} request(s): {calls}"
    return calls[0]


def verify_library_workspaces(page, inputs, qa, deadline, evidence):
    from playwright.sync_api import expect
    from verify_library_progress_ui import GEOMETRY, VIEWPORTS, check_geometry, remaining_ms

    prefix = inputs["workspacePrefix"]
    baseline = native_request(page, "list_workspaces", {}, deadline)
    page.evaluate("value => window.__libraryProgressQA.workspaceGuard.seed(value)", baseline)
    evidence.update(baseline=baseline, prefix=prefix, nativeVerified=False, importPanel="Not opened; original-index inspection/import forbidden")
    selector = page.get_by_label("搜索工作区", exact=True)
    expect(selector).to_have_value("")
    original_viewport = page.viewport_size or page.evaluate("() => ({width: innerWidth, height: innerHeight})")
    marker = lambda: page.evaluate("window.__libraryProgressQA.calls.length")
    navigation = page.get_by_role("navigation", name="功能导航", exact=True)
    home = navigation.get_by_role("button", name="搜索工作台", exact=True)
    manager = page.get_by_role("region", name="工作区管理", exact=True)
    editor = manager.get_by_role("form", name="工作区编辑器", exact=True)

    def select(workspace_id, total):
        before = marker()
        selector.select_option(workspace_id or "")
        selection = settled_call(page, "select_workspace", before, deadline)
        search = settled_call(page, "search", before, deadline)
        assert selection["result"]["activeId"] == workspace_id
        assert search["result"]["total"] == total and len(search["result"]["results"]) == total
        assert search["result"].get("totalIsExact") is True
        filters = search["params"]["filters"]
        assert not (set(search["params"]) & {"within_session", "within_tree_node_id", "session_id", "tree_node_id"})
        expected_ids = [] if total == 0 else [inputs["library"]["id"]]
        if workspace_id is None:
            assert "libraryIds" not in filters, "All libraries retained workspace scope"
        else:
            assert filters.get("libraryIds") == expected_ids, "Workspace did not apply its explicit member set"
        assert {record["id"] for record in search["result"]["results"]} == ({record["id"] for record in inputs["files"]} if total else set())
        expect(page.locator("button.result-row")).to_have_count(total, timeout=remaining_ms(deadline))
        facets = wait_snapshot_facets(page, before, search["result"], deadline)
        current_bar = page.get_by_role("region", name="结果分类标签", exact=True)
        expect(current_bar).to_have_attribute("aria-busy", "false")
        expect(current_bar.locator(":scope > span").first).to_have_text(f"{total:,} 条 · 分类")
        evidence.setdefault("selections", []).append({"selection": selection, "search": search, "facets": facets})
        return search["result"]

    try:
        before = marker()
        page.get_by_role("button", name="全部资源", exact=True).click()
        initial_search = settled_call(page, "search", before, deadline)
        assert initial_search["result"]["total"] == 3 and "libraryIds" not in initial_search["params"]["filters"]
        assert {record["id"] for record in initial_search["result"]["results"]} == {record["id"] for record in inputs["files"]}
        evidence["initialAllLibraries"] = initial_search
        page.get_by_role("button", name="管理工作区", exact=True).click()
        expect(manager).to_be_visible()
        expect(page.locator(".migration-card, .library-import-page")).to_have_count(0)
        actual_libraries = page.evaluate("() => window.__TAURI_INTERNALS__.invoke('list_libraries')")
        assert {library["id"] for library in actual_libraries} == {library["id"] for library in inputs["libraries"]}
        for actual in actual_libraries:
            original = next(library for library in inputs["libraries"] if library["id"] == actual["id"])
            assert actual["name"] == original["name"] and Path(actual["rootPath"]).resolve() == Path(original["root_path"]).resolve(), "Fixture library identity drifted"
        names = editor.locator(".library-workspaces__choices label span").all_text_contents()
        assert Counter(names) == Counter(library["name"] for library in actual_libraries), "Editor shows filtered rather than all actual libraries"
        evidence["editorLibraries"] = actual_libraries
        for suffix, members in (("fixture", [inputs["library"]["id"]]), ("empty", [])):
            manager.get_by_role("button", name="新建工作区", exact=True).click()
            editor.get_by_label("工作区名称", exact=True).fill(prefix + "-" + suffix)
            choices = editor.locator('.library-workspaces__choices input[type="checkbox"]')
            assert choices.count() == len(actual_libraries)
            for index, library in enumerate(actual_libraries):
                assert names[index] == library["name"], "Library checkbox ordering is ambiguous"
                choices.nth(index).set_checked(library["id"] in members)
            before = marker()
            editor.get_by_role("button", name="创建工作区", exact=True).click()
            response = settled_call(page, "save_workspace", before, deadline)
            group = next(group for group in response["result"]["workspaces"] if group["name"] == prefix + "-" + suffix)
            evidence[suffix] = group
        home.click()
        parent = select(evidence["fixture"]["id"], 3)
        facet_calls = wait_snapshot_facets(page, marker_from_session(page, parent["sessionId"]), parent, deadline)
        facet_call = facet_calls[-1]
        facets = facet_call["result"]
        check_result_facets(facets, parent)
        bar = page.get_by_role("region", name="结果分类标签", exact=True)
        expect(bar).to_have_attribute("aria-busy", "false")
        expected_chips = [(item["category"], item["categoryZh"] or item["category"], item["count"]) for item in facets["categories"]]
        if facets["uncategorized"]:
            expected_chips.append(("__uncategorized__", "未分类", facets["uncategorized"]))
        assert bar.locator("button").count() == len(expected_chips)
        for category, label, count in expected_chips:
            chip = bar.get_by_role("button", name=f"筛选{label} {count}条", exact=True)
            expect(chip).to_be_visible()
            assert " ".join(chip.inner_text().split()) == f"{label} {count:,}", "Visible category count differs from native snapshot"
        evidence["layouts"] = []
        for width, height in VIEWPORTS:
            page.set_viewport_size({"width": width, "height": height})
            layout = page.evaluate(GEOMETRY)
            check_geometry(layout)
            page.screenshot(path=str(qa / f"11-workspaces-{width}x{height}.png"), timeout=remaining_ms(deadline))
            evidence["layouts"].append(layout)
        page.set_viewport_size(original_viewport)
        pages = [native_request(page, "search", {"session_id": parent["sessionId"], "limit": 1, "offset": offset}, deadline) for offset in range(3)]
        assert [record["id"] for response in pages for record in response["results"]] == [record["id"] for record in parent["results"]]
        assert all(response["total"] == 3 and len(response["results"]) == 1 for response in pages)
        after_paging = native_request(page, "search_result_facets", {"session_id": parent["sessionId"]}, deadline)
        check_result_facets(after_paging, parent)
        assert after_paging == facets, "Paging changed full snapshot category counts"
        category, label, count = next(chip for chip in expected_chips if any((record.get("ucsCategory") or "__uncategorized__") == chip[0] for record in parent["results"][1:]))
        page.wait_for_function("() => window.__libraryProgressQA.calls.filter(call => ['save_search_node', 'update_search_node'].includes(call.method)).every(call => call.settled)", timeout=remaining_ms(deadline))
        tree = native_request(page, "list_search_nodes", {}, deadline)
        saved_parents = page.evaluate("session => window.__libraryProgressQA.calls.filter(call => call.method === 'save_search_node' && call.params.session_id === session && call.settled && !call.error).map(call => call.params.node_id)", parent["sessionId"])
        assert len(set(saved_parents)) == 1, "No unambiguous saved parent receipt for this native session"
        parent_tree_id = saved_parents[0]
        active_parent = next((node for node in tree["nodes"] if node["id"] == parent_tree_id), None)
        assert active_parent and active_parent["total"] == parent["total"] and active_parent["options"]["filters"].get("libraryIds") == [inputs["library"]["id"]], "Durable parent not bound to fixture workspace"
        before = marker()
        bar.get_by_role("button", name=f"筛选{label} {count}条", exact=True).click()
        refinement = settled_call(page, "search", before, deadline)
        check_refinement(refinement, parent, category, parent_tree_id)
        child_facets = wait_snapshot_facets(page, before, refinement["result"], deadline)
        assert any(record["id"] not in {item["id"] for item in pages[0]["results"]} for record in refinement["result"]["results"]), "Missing beyond-first-page member"
        evidence["facets"] = {"frontendCall": facet_call, "frontendCalls": facet_calls, "parent": parent, "oneRecordPages": pages, "afterPaging": after_paging,
                              "chipRefinement": refinement, "childFacetCall": child_facets, "coverage": "Real native one-record pages plus UI chip; three fixtures are not a large-list UI pagination test"}
        select(evidence["empty"]["id"], 0)
        select(None, 3)
        page.get_by_role("button", name="管理工作区", exact=True).click()
        manager.get_by_role("button", name="选择工作区 " + prefix + "-fixture", exact=True).click()
        expect(editor.get_by_label("工作区名称", exact=True)).to_have_value(prefix + "-fixture")
        expect(editor.get_by_role("button", name="保存工作区", exact=True)).to_be_enabled()
        editor.get_by_label("工作区名称", exact=True).fill(prefix + "-renamed")
        before = marker()
        editor.get_by_role("button", name="保存工作区", exact=True).click()
        evidence["rename"] = settled_call(page, "save_workspace", before, deadline)
        before = marker()
        expect(editor.get_by_role("button", name="删除工作区", exact=True)).to_be_enabled()
        editor.get_by_role("button", name="删除工作区", exact=True).click()
        evidence["delete"] = settled_call(page, "delete_workspace", before, deadline)
        expect(selector).to_have_value("")
        manager.get_by_role("button", name="选择工作区 " + prefix + "-empty", exact=True).click()
        expect(editor.get_by_role("button", name="删除工作区", exact=True)).to_be_enabled()
        before = marker()
        editor.get_by_role("button", name="删除工作区", exact=True).click()
        settled_call(page, "delete_workspace", before, deadline)
        home.click()
        expect(selector).to_have_value("")
        expect(page.locator("button.result-row")).to_have_count(3)
        evidence["nativeVerified"] = True
    finally:
        page.set_viewport_size(original_viewport)
        page.wait_for_function("() => window.__libraryProgressQA.calls.filter(call => ['save_workspace','select_workspace','delete_workspace'].includes(call.method)).every(call => call.settled)", timeout=remaining_ms(deadline))
        health = native_request(page, "health", {}, deadline)
        from verify_library_progress_ui import check_health
        check_health(health, inputs["profile"], inputs["models"])
        native_request(page, "select_workspace", {"workspace_id": None}, deadline)
        for identifier in page.evaluate("window.__libraryProgressQA.workspaceGuard.ownedIds()"):
            native_request(page, "delete_workspace", {"workspace_id": identifier}, deadline)
        final = native_request(page, "list_workspaces", {}, deadline)
        assert final == baseline, "Workspace cleanup did not restore initial all-libraries state"
        evidence["restoredState"] = final


def marker_from_session(page, session_id):
    marker = page.evaluate("session => window.__libraryProgressQA.calls.findIndex(call => call.method === 'search' && call.result?.sessionId === session)", session_id)
    assert marker >= 0, "Displayed parent has no genuine observed search request"
    return marker


def verify_history_actions(page, deadline):
    from verify_library_progress_ui import GEOMETRY, remaining_ms

    scroll = page.locator(".search-history__scroll")
    position = scroll.evaluate("element => element.scrollTop")
    evidence = []
    try:
        groups = page.locator(".search-history .search-tree-actions")
        assert groups.count(), "Search history contains no action groups"
        for group in groups.all():
            row = group.locator("xpath=ancestor::div[contains(@class, 'persistent-search-tree__row')][1]")
            row.scroll_into_view_if_needed(timeout=remaining_ms(deadline))
            scroll.focus()
            page.mouse.move(0, 0)
            idle = page.evaluate(GEOMETRY)["history"]
            check_history_actions(idle)
            node_id = group.evaluate("element => element.closest('li').dataset.nodeId")
            idle_row = next(entry for entry in idle["rows"] if entry["id"] == node_id)
            title = row.locator(".search-tree-title")
            title.hover(timeout=remaining_ms(deadline))
            assert title.evaluate("element => { const rect = element.getBoundingClientRect(); return element.contains(document.elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2)); }"), "Hovering the title exposes an action over the click target"
            row.locator(".search-tree-tools").hover(timeout=remaining_ms(deadline))
            hovered = page.evaluate(GEOMETRY)["history"]
            check_history_actions(hovered)
            assert next(entry for entry in hovered["actions"] if entry["id"] == node_id)["visible"], "Hover did not reveal history actions"
            action_bounds = group.bounding_box()
            assert action_bounds
            page.mouse.move(action_bounds["x"] + action_bounds["width"] / 2, action_bounds["y"] + action_bounds["height"] / 2, steps=20)
            assert group.evaluate("element => getComputedStyle(element).opacity === '1'"), "Moving from the tools entry to its actions hid them"
            page.mouse.move(0, 0)
            row.locator(".search-tree-title").focus()
            title_focus = page.evaluate(GEOMETRY)["history"]
            check_history_actions(title_focus)
            assert not next(entry for entry in title_focus["actions"] if entry["id"] == node_id)["visible"], "Title focus leaves actions covering the name"
            focused_actions = []
            for button in group.locator("button").all():
                if button.is_disabled():
                    continue
                page.keyboard.press("Tab")
                assert button.evaluate("element => document.activeElement === element"), "History keyboard order skipped an action"
                focused = page.evaluate(GEOMETRY)["history"]
                check_history_actions(focused)
                focused_row = next(entry for entry in focused["rows"] if entry["id"] == node_id)
                assert abs(focused_row["height"] - idle_row["height"]) <= 1, "Focusing history actions expanded the row"
                assert [entry["id"] for entry in focused["rows"] if entry["selected"]] == [entry["id"] for entry in idle["rows"] if entry["selected"]], "Focus switched the active search"
                focused_actions.append(button.get_attribute("aria-label"))
            evidence.append({"id": node_id, "idle": idle_row, "keyboardActions": focused_actions})
        return evidence
    finally:
        page.mouse.move(0, 0)
        scroll.focus()
        scroll.evaluate("(element, value) => { element.scrollTop = value; }", position)


SOURCE_RENDER = r"""
const path = require('node:path');
const {pathToFileURL} = require('node:url');
(async () => {
  const project = process.cwd(), desktop = path.join(project, 'desktop');
  const {rolldown} = await import(pathToFileURL(path.join(desktop, 'node_modules/rolldown/dist/index.mjs')));
  const entry = path.join(desktop, 'qa-source-geometry.tsx');
  const source = `
    import React from 'react';
    import {renderToString} from 'react-dom/server';
    import History from './src/SearchHistoryDrawer';
    import Manager from './src/WorkspaceManager';
    const noop = () => { throw new Error('Source geometry has no API or handlers'); };
    const node = {id:'geometry', total:3, title:'金属撞击', parentId:null,
      options:{query:'metal',mode:'keyword',filters:{},sort:'relevance'}, persistence:'saved'};
    const nodes = [node,
      {...node,id:'audio',title:'风声音频',options:{...node.options,mode:'audio'}},
      {...node,id:'semantic',title:'语义搜索',options:{...node.options,mode:'semantic'}},
      {...node,id:'hybrid',title:'混合搜索',options:{...node.options,mode:'hybrid'}},
      {...node,id:'saving',title:'保存中',persistence:'saving'},
      {...node,id:'failed',title:'保存失败',persistence:'failed',persistenceError:'合成保存错误：可重试'},
      {...node,id:'retryable',title:'等待重试',persistence:'retryable'},
      {...node,id:'temporary',title:'临时搜索',persistence:'temporary'},
      ...Array.from({length:12},(_,index)=>({...node,id:'deep-'+index,parentId:index?'deep-'+(index-1):null,
        title:'长标题搜索记录不会推挤模式与计数-'+index,total:123456789}))];
    const history = <History state={{nodes,status:'supported',error:null}} activeId='geometry' searching={false}
      onRestore={noop} onActivate={noop} onRefresh={noop} onUpdate={noop} onRetry={noop} onReload={noop} onDelete={noop} onOpenColumn={noop}/>;
    const manager = <Manager state={{workspaces:[],activeId:null}} libraries={[{id:'geometry',name:'Source geometry library A'},{id:'geometry2',name:'Source geometry library B'}]}
      busy={false} error={null} onSave={noop} onDelete={noop} onSelect={noop} onRetry={noop}/>;
    module.exports = {history:renderToString(history), manager:renderToString(manager)};
  `;
  const bundle = await rolldown({cwd:desktop,input:entry,platform:'node',plugins:[{
    name:'qa-source-only',
    resolveId(id) { if (id === entry) return entry; if (id.endsWith('.css')) return {id,external:true}; },
    load(id) { if (id === entry) return source; }
  }]});
  let markup;
  try {
    const {output} = await bundle.generate({format:'cjs'});
    const Module = require('node:module');
    const rendered = new Module(entry, module);
    rendered.paths = Module._nodeModulePaths(desktop);
    const originalRequire = rendered.require.bind(rendered);
    rendered.require = id => id.endsWith('.css') ? {} : originalRequire(id);
    rendered._compile(output.find(item => item.type === 'chunk').code, entry);
    markup = rendered.exports;
  } finally { await bundle.close(); }
  const clientSource = source.replace("import {renderToString} from 'react-dom/server';", "import {hydrateRoot} from 'react-dom/client';")
    .replace('module.exports = {history:renderToString(history), manager:renderToString(manager)};',
      "hydrateRoot(document.getElementById('source-history'), history); window.__historyHydrationRequested = true;");
  const clientBundle = await rolldown({cwd:desktop,input:entry,platform:'browser',define:{'process.env.NODE_ENV':'"production"'},plugins:[{
    name:'qa-history-hydration',
    resolveId(id) { if (id === entry) return entry; if (id.endsWith('.css')) return 'source-empty-style'; },
    load(id) { if (id === entry) return clientSource; if (id === 'source-empty-style') return 'export {};'; }
  }]});
  try {
    const {output} = await clientBundle.generate({format:'iife'});
    process.stdout.write(JSON.stringify({...markup, client:output.find(item => item.type === 'chunk').code}));
  } finally { await clientBundle.close(); }
})().catch(error => { console.error(error); process.exitCode=1; });
"""


def source_geometry():
    from playwright.sync_api import sync_playwright
    from verify_library_progress_ui import GEOMETRY, VIEWPORTS, owned_path

    root = PROJECT / ".cache" / ("workspace-source-geometry-" + uuid.uuid4().hex)
    root.mkdir()
    root = owned_path(root, PROJECT / ".cache")
    source_paths = [PROJECT / "desktop/src" / name for name in ("SearchHistoryDrawer.tsx", "SearchTree.tsx", "WorkspaceManager.tsx")]
    styles = [PROJECT / "desktop/src/styles" / (name + ".css") for name in ("search-history", "library-workspaces", "tokens", "app", "workbench", "visible-workbench", "blue-gray", "workspace-integration")]
    before = {str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in source_paths + styles}
    rendering = subprocess.run(["node", "-e", SOURCE_RENDER], cwd=PROJECT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, check=True, creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
    markup = json.loads(rendering.stdout)
    css = "\n".join(path.read_text(encoding="utf-8") for path in styles)
    html = '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><style>' + css + '</style><body class="workbench-frame">'
    html += '<h1 style="font-size:16px;margin:0 0 12px">Source geometry only — no native app / profile / RPC</h1><div id="source-layout" style="display:grid;grid-template-columns:210px minmax(0,1fr);gap:24px">'
    html += '<div id="source-history" style="height:200px" class="resource-history">' + markup["history"] + '</div><div>'
    html += '<section class="refinement-panel"><div class="filter-toolbar"><select aria-label="格式筛选"><option>全部格式</option></select><select aria-label="UCS 分类筛选"><option>金属碰撞</option></select></div></section>'
    html += markup["manager"] + '</div></div></body></html>'
    report = {"kind": "source-component-and-css-geometry", "nativeVerified": False, "rpcCalls": 0,
              "scope": "Actual hydrated SearchHistoryDrawer/SearchTree, static WorkspaceManager and production CSS. No App mounting, import panel, API or category-count simulation; callbacks throw if invoked.",
              "sources": before, "layouts": []}
    with sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(str(root / "browser-profile"), headless=True,
            args=["--mute-audio", "--disable-background-networking"], env={**os.environ, "TEMP": str(root), "TMP": str(root)})
        try:
            context.route("**/*", lambda route: route.abort())
            page = context.pages[0]
            page_errors = []
            page.on("pageerror", lambda error: page_errors.append(str(error)))
            page.set_content(html)
            page.add_script_tag(content=markup["client"])
            page.wait_for_function("window.__historyHydrationRequested === true")
            for width, height in VIEWPORTS:
                page.set_viewport_size({"width": width, "height": height})
                for sidebar_width in (180, 210):
                    page.locator("#source-layout").evaluate("(element, width) => { element.style.gridTemplateColumns = width + 'px minmax(0,1fr)'; }", sidebar_width)
                    history_actions = verify_history_actions(page, time.monotonic() + 90)
                    layout = page.evaluate(GEOMETRY)
                    page.screenshot(path=str(root / f"source-{width}x{height}-{sidebar_width}.png"))
                    check_selects(layout["selects"])
                    check_history_actions(layout["history"])
                    assert len(layout["history"]["actions"]) == 20
                    assert not any(group["visible"] for group in layout["history"]["actions"]), "Idle screenshot has title-covering actions"
                    assert not page_errors, page_errors
                    assert layout["scrollWidth"] <= width and layout["scrollHeight"] <= height, {key: layout[key] for key in ("viewport", "scrollWidth", "scrollHeight")}
                    assert page.locator('.library-workspaces__choices input[type="checkbox"]').count() == 2
                    report["layouts"].append({"viewport": layout["viewport"], "sidebarWidth": sidebar_width, "history": layout["history"], "selects": layout["selects"], "historyActions": history_actions})
        except Exception as error:
            report["error"] = str(error)
            report["failureGeometry"] = page.evaluate(GEOMETRY)
            page.screenshot(path=str(root / "failure.png"))
            (root / "failure.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
            print(str(root / "failure.json"))
            raise
        finally:
            context.close()
    assert before == {str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in source_paths + styles}, "Source changed while geometry evidence was captured"
    report["passed"] = True
    (root / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"passed": True, "nativeVerified": False, "report": str(root / "report.json")}, ensure_ascii=False))
    return 0


class WorkspaceQATests(unittest.TestCase):
    def facet_trace(self):
        parent = {"sessionId": "session", "total": 1, "totalIsExact": True,
                  "results": [{"id": 1, "path": "E:/owned/one.wav", "fileName": "one.wav", "libraryId": "fixture", "ucsCategory": "Metal", "score": .5, "keywordScore": .5, "semanticScore": None}]}
        result = {"total": 1, "categories": [{"category": "Metal", "categoryZh": "金属", "count": 1}], "uncategorized": 0}
        search = {"method": "search", "params": {"query": "", "mode": "keyword", "sort": "name", "filters": {"libraryIds": ["fixture"]}}, "at": 0, "finishedAt": 1, "settled": True, "result": parent}
        session = {"method": "search_result_facets", "params": {"session_id": "session"}, "snapshotSearchIndex": 0, "at": 2, "finishedAt": 3, "settled": True, "result": result}
        save = {"method": "save_search_node", "params": {"session_id": "session", "node_id": "durable"}, "at": 4, "finishedAt": 5, "settled": True, "result": {"id": "durable", "total": 1, "options": search["params"]}}
        durable = {**session, "params": {"tree_node_id": "durable"}, "at": 6, "finishedAt": 7}
        return parent, [search, session, save, durable]

    def test_facets_accept_session_to_verified_durable_and_recomputations(self):
        parent, calls = self.facet_trace()
        calls.append({**calls[-1], "at": 8, "finishedAt": 9})
        self.assertEqual(len(check_snapshot_facet_calls(calls, 1, parent)), 3)

    def test_facets_accept_durable_without_initial_session_call(self):
        parent, calls = self.facet_trace()
        self.assertEqual(check_snapshot_facet_calls(calls, 3, parent), [calls[3]])

    def test_facets_reject_wrong_scope_receipt_and_cumulative_errors(self):
        parent, calls = self.facet_trace()
        for params in ({"session_id": "other"}, {"tree_node_id": "other"}, {"tree_node_id": "durable", "session_id": "session"}, {"tree_node_id": "durable", "limit": 1}):
            with self.subTest(params=params), self.assertRaises(AssertionError):
                check_snapshot_facet_calls([*calls[:-1], {**calls[-1], "params": params}], 1, parent)
        for patch in ({"settled": False}, {"error": "failed"}, {"finishedAt": 8},
                      {"params": {"session_id": "different", "node_id": "durable"}},
                      {"result": {"id": "different", "total": 1}},
                      {"result": {**calls[2]["result"], "total": 2}},
                      {"result": {**calls[2]["result"], "options": {**calls[0]["params"], "filters": {"libraryIds": ["other"]}}}}):
            with self.subTest(patch=patch), self.assertRaises(AssertionError):
                check_snapshot_facet_calls([calls[0], calls[1], {**calls[2], **patch}, calls[3]], 1, parent)
        for patch in ({"settled": False}, {"error": "expired"}, {"result": {**calls[1]["result"], "total": 0}}, {"snapshotSearchIndex": None}):
            with self.subTest(patch=patch), self.assertRaises(AssertionError):
                check_snapshot_facet_calls([calls[0], {**calls[1], **patch}, *calls[2:]], 1, parent)

    def test_facets_reject_old_current_snapshot_even_with_same_members(self):
        parent, calls = self.facet_trace()
        other = {**parent, "sessionId": "other"}
        newer = {**calls[0], "at": 8, "finishedAt": 9, "result": other}
        with self.assertRaisesRegex(AssertionError, "previous or superseded"):
            check_snapshot_facet_calls([*calls, newer, {**calls[3], "at": 10, "finishedAt": 11}], 5, other)

    def test_revision_rehydration_changes_categories_not_identity_or_ranking(self):
        parent, calls = self.facet_trace()
        hydrated = {**parent, "sessionId": "rehydrated", "results": [{**parent["results"][0], "ucsCategory": "Wood"}]}
        recomputed = {**calls[-1], "at": 8, "finishedAt": 9, "result": {"total": 1, "categories": [{"category": "Wood", "categoryZh": "木", "count": 1}], "uncategorized": 0}}
        trace = [*calls, recomputed]
        with self.assertRaises(AssertionError):
            check_snapshot_facet_calls(trace, 4, parent)
        self.assertEqual(check_snapshot_facet_calls(trace, 4, parent, {0: hydrated}), [recomputed])
        for field, value in (("id", 2), ("libraryId", "other"), ("path", "D:/not-owned.wav"), ("score", .9), ("fileName", "other.wav")):
            altered = {**hydrated, "results": [{**hydrated["results"][0], field: value}]}
            with self.subTest(field=field), self.assertRaises(AssertionError):
                check_snapshot_facet_calls(trace, 4, parent, {0: altered})

    def test_real_snapshot_page_probe_does_not_replace_displayed_snapshot(self):
        parent, calls = self.facet_trace()
        probe = {**calls[0], "qaRead": True, "params": {"session_id": "session", "limit": 1, "offset": 0}, "at": 8, "finishedAt": 9}
        last = {**calls[3], "at": 10, "finishedAt": 11}
        self.assertEqual(check_snapshot_facet_calls([*calls, probe, last], 5, parent), [last])

    def test_superseded_search_completion_cannot_claim_current_facets(self):
        parent, calls = self.facet_trace()
        superseded = {**calls[0], "at": 4, "finishedAt": 7, "result": {**parent, "sessionId": "superseded"}}
        latest = {**calls[0], "at": 5, "finishedAt": 8, "result": {**parent, "sessionId": "latest"}}
        facet = {**calls[1], "at": 9, "finishedAt": 10, "snapshotSearchIndex": 2, "params": {"session_id": "latest"}}
        self.assertEqual(check_snapshot_facet_calls([calls[0], superseded, latest, facet], 3, latest["result"]), [facet])
        with self.assertRaises(AssertionError):
            check_snapshot_facet_calls([calls[0], superseded, latest, {**facet, "snapshotSearchIndex": 1, "params": {"session_id": "superseded"}}], 3, superseded["result"])

    def test_durable_restore_is_bound_by_successful_native_snapshot_read(self):
        parent, calls = self.facet_trace()
        restored = {**calls[0], "params": {"tree_node_id": "durable", "limit": 3, "offset": 0}}
        self.assertEqual(check_snapshot_facet_calls([restored, calls[3]], 1, parent), [calls[3]])

    def test_javascript_observer_compiles_and_blocks_before_transport(self):
        from verify_library_progress_ui import GEOMETRY, INSTRUMENT, RESULT_GEOMETRY

        script = "const instrument = (" + INSTRUMENT + ");\nconst geometry = (" + GEOMETRY + ");\nconst resultGeometry = (" + RESULT_GEOMETRY + ");\n" + r"""
          const assert = require('node:assert/strict');
          let forwarded = 0;
          global.window = {fetch:async () => { forwarded++; throw new Error('Unit test forbids native transport'); }};
          global.document = {addEventListener(){}};
          instrument({root:'E:/owned/cache/fixture',budget:1000,libraryWorkspaces:true,libraryId:'fixture',workspacePrefix:'UI-QA-workspaces-'+'a'.repeat(32)});
          (async () => {
            const state = window.__libraryProgressQA;
            state.checkSnapshotRead('search',{tree_node_id:'durable',limit:3,offset:0});
            state.checkSnapshotRead('search_result_facets',{tree_node_id:'durable'});
            for (const params of [{query:'rerun'}, {tree_node_id:'durable',limit:200,offset:0}, {tree_node_id:'durable',session_id:'session',limit:3,offset:0}]) assert.throws(() => state.checkSnapshotRead('search',params));
            assert.throws(() => state.checkSnapshotRead('save_workspace',{tree_node_id:'durable'}));
            for (const [command,args] of [
              ['inspect_soundseeker_index',{}], ['worker_request',{method:'import_index',params:{}}],
              ['worker_request',{method:'save_workspace',params:{name:'UI-QA-workspaces-'+'a'.repeat(32)+'-fixture',library_ids:['fixture']}}],
              ['worker_request',{method:'start_scan',params:{root:'E:/owned/cache/fixture'}}],
              ['worker_request',{method:'search_result_facets',params:{}}]
            ]) await assert.rejects(window.fetch('http://ipc.localhost/'+command,{body:JSON.stringify(args)}));
            assert.equal(forwarded,0);
            assert.equal(window.__libraryProgressQA.violations.length,5);
            assert.equal(window.__libraryProgressQA.starts,0);
          })().catch(error => {console.error(error);process.exitCode=1;});
        """
        result = subprocess.run(["node", "-e", script], cwd=PROJECT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15, creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_source_fixture_rejects_unindexed_audio(self):
        files = [{"path": str(PROJECT / ".cache/fixture" / f"{index}.wav")} for index in range(3)]
        hashes = {record["path"]: {} for record in files}
        check_source_fixture(files, hashes)
        with self.assertRaises(AssertionError):
            check_source_fixture(files, {**hashes, str(PROJECT / ".cache/fixture/extra.mp3"): {}})

    def test_history_actions_cannot_be_missing_or_hidden(self):
        history = self.compact_history(True)
        group = history["actions"][0]
        buttons = group["buttons"]
        check_history_actions(history)
        for patch in ({"disclosure": True}, {"buttons": buttons[:1]}, {"buttons": [{**buttons[0], "textFits": False}, *buttons[1:]]}):
            with self.subTest(patch=patch), self.assertRaises(AssertionError):
                check_history_actions({**history, "actions": [{**group, **patch}]})

    def compact_history(self, revealed=False):
        rectangle = {"x": 0, "y": 0, "width": 200, "height": 28, "visible": True, "unclipped": True}
        row = {**rectangle, "id": "fixture", "selected": True, "hovered": revealed, "toolsHovered": revealed, "actionHovered": False, "focusWithin": False, "actionFocusWithin": False, "editing": False,
               "persistence": "saved", "exceptional": False, "itemHeight": 28,
               "mode": {**rectangle, "x": 14, "width": 24}, "title": {**rectangle, "x": 40, "width": 110},
               "count": {**rectangle, "x": 152, "width": 48}, "statusVisible": True}
        buttons = [{**rectangle, "x": 40 + index * 20, "width": 20, "height": 20, "y": 2, "visible": revealed,
                    "action": action, "ariaLabel": action + " fixture", "text": "↻", "textFits": True, "focused": False,
                    "disabled": False} for index, action in enumerate(["restore", "refresh", "rename", "column", "delete"])]
        group = {**rectangle, "x": 40, "width": 110, "id": "fixture", "disclosure": False, "fullyInScroll": True,
                 "revealExpected": revealed, "visible": revealed, "buttons": buttons, "scrollWidth": 110, "clientWidth": 110}
        return {"x": 0, "width": 200, "operationDisclosures": 0, "rows": [row], "actions": [group]}

    def test_compact_history_accepts_idle_accessible_actions_and_revealed_icons(self):
        check_history_actions(self.compact_history(False))
        check_history_actions(self.compact_history(True))

    def test_compact_history_title_focus_does_not_conceal_selected_name(self):
        history = self.compact_history(False)
        history["rows"][0]["focusWithin"] = True
        check_history_actions(history)
        history["actions"][0]["visible"] = True
        with self.assertRaises(AssertionError):
            check_history_actions(history)

    def test_hovering_history_title_must_not_reveal_covering_actions(self):
        history = self.compact_history(False)
        history["rows"][0]["hovered"] = True
        check_history_actions(history)
        history["actions"][0].update(visible=True, revealExpected=True)
        with self.assertRaises(AssertionError):
            check_history_actions(history)

    def test_compact_history_preserves_attention_and_keyboard_safety(self):
        for failure in ("status", "retry", "name", "tab-order", "duplicate"):
            history = self.compact_history(True)
            row, group = history["rows"][0], history["actions"][0]
            row.update(persistence="failed", exceptional=True, retry={"visible": True})
            if failure == "status":
                row["statusVisible"] = False
            elif failure == "retry":
                row["retry"]["visible"] = False
            elif failure == "name":
                group["buttons"][0]["ariaLabel"] = ""
            elif failure == "tab-order":
                group["buttons"][0]["tabIndex"] = -1
            else:
                group["buttons"].append(group["buttons"][0])
            with self.subTest(failure=failure), self.assertRaises(AssertionError):
                check_history_actions(history)

    def test_compact_history_rejects_lost_actions_hidden_focus_and_expanded_saved_rows(self):
        for failure in ("missing", "hidden", "focus-clipped", "expanded", "mode-hidden", "count-covered", "line-wrap"):
            history = self.compact_history(True)
            group, row = history["actions"][0], history["rows"][0]
            if failure == "missing":
                group["buttons"].pop()
            elif failure == "hidden":
                group["visible"] = False
            elif failure == "focus-clipped":
                group["buttons"][0].update(focused=True, unclipped=False)
            elif failure == "expanded":
                row["itemHeight"] = 56
            elif failure == "mode-hidden":
                row["mode"]["visible"] = False
            elif failure == "count-covered":
                group["width"] = 190
            else:
                group["buttons"][0]["y"] = 30
            with self.subTest(failure=failure), self.assertRaises(AssertionError):
                check_history_actions(history)

    def test_javascript_permission_policy(self):
        script = "const factory = (" + WORKSPACE_GUARD + ");\n" + r"""
          const assert = require('node:assert/strict');
          const prefix = 'UI-QA-workspaces-' + 'a'.repeat(32), libraryId = 'fixture';
          const state = {workspaces:[{id:'existing',name:'Untouched',libraryIds:['other']}],activeId:null};
          const params = {name:prefix+'-fixture',library_ids:[libraryId]};
          const disabled = factory({libraryId,prefix});
          disabled.authorize(); disabled.seed(state);
          disabled.before('facets',{filters:{libraryIds:['fixture']}});
          disabled.before('facets',{filters:{libraryIds:[]}});
          for (const method of ['save_workspace','delete_workspace','select_workspace']) assert.throws(() => disabled.before(method, params));
          const guard = factory({enabled:true,libraryId,prefix});
          assert.throws(() => guard.before('save_workspace',params));
          assert.throws(() => guard.before('start_scan',{}));
          guard.authorize();
          assert.throws(() => guard.before('save_workspace',params));
          guard.seed(state);
          for (const bad of [{...params,name:'Other'}, {...params,library_ids:['other']}, {...params,library_ids:['fixture','fixture']},
            {...params,id:'existing'}, {...params,id:null}, {...params,extra:true}]) assert.throws(() => guard.before('save_workspace',bad));
          for (const method of ['delete_workspace','select_workspace']) assert.throws(() => guard.before(method,{workspace_id:'existing'}));
          for (const method of ['inspect_soundseeker_index','import_soundseeker_index','import_index','scan_library','delete_library','control_job']) assert.throws(() => guard.before(method,{}));
          for (const params of [{},{session_id:''},{session_id:'parent',tree_node_id:'tree'},{session_id:'parent',limit:1}]) assert.throws(() => guard.before('search_result_facets',params));
          guard.before('search_result_facets',{session_id:'parent'});
          guard.before('search_result_facets',{tree_node_id:'tree'});
          guard.before('facets',{filters:{libraryIds:['fixture']}});
          guard.before('save_workspace',params);
          assert.throws(() => guard.before('select_workspace',{workspace_id:null}));
          const group = {id:'owned',name:params.name,libraryIds:params.library_ids};
          const created = {workspaces:[...state.workspaces,group],activeId:null};
          guard.after('save_workspace',params,created);
          assert.deepEqual(guard.ownedIds(),['owned']);
          const renamed = {...params,id:'owned',name:prefix+'-renamed'};
          guard.before('save_workspace',renamed);
          guard.after('save_workspace',renamed,{...created,workspaces:[state.workspaces[0],{...group,name:renamed.name}]});
          guard.before('select_workspace',{workspace_id:'owned'});
          guard.after('select_workspace',{workspace_id:'owned'},{workspaces:[state.workspaces[0],{...group,name:renamed.name}],activeId:'owned'});
          guard.before('delete_workspace',{workspace_id:'owned'});
          guard.after('delete_workspace',{workspace_id:'owned'},state);
          assert.deepEqual(guard.ownedIds(),[]);
          guard.before('save_workspace',params);
          assert.throws(() => guard.after('save_workspace',params,{workspaces:[{...state.workspaces[0],name:'Changed'},group],activeId:null}));
          guard.failed('save_workspace');
          guard.before('select_workspace',{workspace_id:null});
          guard.after('select_workspace',{workspace_id:null},state);
          assert.throws(() => guard.before('save_workspace',{name:prefix+'-renamed',library_ids:[]}));
          assert.throws(() => guard.before('delete_workspace',{workspace_id:'existing'}));
          const emptyParams={name:prefix+'-empty',library_ids:[]};
          const budgetGuard = factory({enabled:true,libraryId,prefix});
          budgetGuard.authorize(); budgetGuard.seed(state);
          budgetGuard.before('save_workspace',emptyParams);
          budgetGuard.after('save_workspace',emptyParams,{workspaces:[...state.workspaces,{id:'empty',name:emptyParams.name,libraryIds:[]}],activeId:null});
          budgetGuard.before('save_workspace',params);
          budgetGuard.after('save_workspace',params,{workspaces:[...state.workspaces,{id:'empty',name:emptyParams.name,libraryIds:[]},group],activeId:null});
          assert.throws(() => budgetGuard.before('save_workspace',{name:prefix+'-renamed',library_ids:[]}));
          process.stdout.write('permission policy passed; no RPC transport');
        """
        result = subprocess.run(["node", "-e", script], cwd=PROJECT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15, creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_chip_rejects_wrong_parent_page_membership_and_new_scores(self):
        records = [{"id": index, "ucsCategory": "Metal", "score": .4, "keywordScore": .2, "semanticScore": None} for index in (1, 2, 3)]
        parent = {"sessionId": "parent", "total": 3, "results": records}
        params = {"within_session": "parent", "mode": "keyword", "query": "", "sort": "relevance", "filters": {"ucsCategory": "Metal"}}
        result = {"total": 3, "totalIsExact": True, "withinResults": True, "scopeTotal": 3, "results": records,
                  "refinement": {"policy": "keyword-refinement-v1", "orderPolicy": "parent"}}
        call = {"params": params, "result": result, "settled": True}
        check_refinement(call, parent, "Metal")
        for patch in ({"within_session": "wrong"}, {"mode": "semantic"}, {"session_id": "parent"}, {"reference_id": 3}):
            with self.subTest(patch=patch), self.assertRaises(AssertionError):
                check_refinement({**call, "params": {**params, **patch}}, parent, "Metal")
        for patch in ({"results": records[:1]}, {"scopeTotal": 1}, {"results": list(reversed(records))},
                      {"results": [{**records[0], "score": .9}, *records[1:]]}):
            with self.subTest(patch=patch), self.assertRaises(AssertionError):
                check_refinement({**call, "result": {**result, **patch}}, parent, "Metal")
    def test_select_linebox_and_padding(self):
        select = dict(visible=True, unclipped=True, height=28, paddingTop=3, paddingBottom=3, borderTop=1, borderBottom=1, lineHeight=18, fontSize=11)
        check_selects([select])
        for patch in ({"height": 24}, {"paddingTop": 7}, {"lineHeight": 24}, {"fontSize": 8}, {"unclipped": False}):
            with self.subTest(patch=patch), self.assertRaises(AssertionError):
                check_selects([{**select, **patch}])

    def test_only_three_selected_fixture_records(self):
        files = [{"id": index, "library_id": "fixture"} for index in range(3)]
        check_fixture(files, "fixture")
        for records in (files[:2], files + files[:1], files[:2] + [{"id": 3, "library_id": "other"}]):
            with self.assertRaises(ValueError):
                check_fixture(records, "fixture")

    def test_exact_facets_reject_page_total_duplicate_and_wrong_members(self):
        parent = {"total": 3, "totalIsExact": True, "results": [{"ucsCategory": "Metal"}, {"ucsCategory": "Metal"}, {"ucsCategory": ""}]}
        facets = {"total": 3, "categories": [{"category": "Metal", "categoryZh": "金属", "count": 2}], "uncategorized": 1}
        check_result_facets(facets, parent)
        for patch in ({"total": 1}, {"uncategorized": True}, {"uncategorized": 0}, {"categories": facets["categories"] * 2},
                      {"categories": [{"category": "Wood", "categoryZh": "木", "count": 2}]}):
            with self.subTest(patch=patch), self.assertRaises(AssertionError):
                check_result_facets({**facets, **patch}, parent)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--source-geometry", action="store_true", help="Headless source-component/CSS geometry only; no native app, profile or RPC")
    arguments = parser.parse_args()
    if arguments.source_geometry:
        return source_geometry()
    if not arguments.self_test:
        parser.error("Use --self-test; native checks are invoked only by verify_library_progress_ui.py --library-workspaces")
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(WorkspaceQATests))
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
