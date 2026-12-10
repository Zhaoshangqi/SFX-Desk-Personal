"""Read-only, optional projection of a completed internal audio search."""

import math
import ntpath
import os
import re
import sys
import threading
from collections import OrderedDict, defaultdict
from dataclasses import dataclass

import numpy as np

from .catalog_search_revision import trusted_search_revision
from .request_context import checkpoint
from .search_tree import catalog_read, validate_members


_SEP = r"[ _.-]+"
_DISTANCE = r"(?:close|near|mid|medium|far|distant)"
_EDIT = r"(?:short|long|full|clean|edited|trimmed)"
_SUFFIX = re.compile(
    rf"{_SEP}(?:(?P<distance>mic{_SEP}{_DISTANCE}|{_DISTANCE}{_SEP}mic|near|far|distant)|"
    rf"(?P<edit>{_EDIT}{_SEP}edit|edit{_SEP}(?:short|long|full|clean|[0-9]+))|"
    r"(?P<conditional>medium|mid)|(?P<intensity>hard|soft|heavy|light|loud|quiet))\Z",
    re.IGNORECASE | re.ASCII,
)


def _family_evidence(library_id, path, vendor, collection):
    directory, name = ntpath.split(os.fspath(path).replace("/", "\\"))
    stem, extension = ntpath.splitext(name)
    if not library_id or not directory or not extension:
        return None, None
    marker = _SUFFIX.search(stem)
    if not marker:
        return None, None
    role = marker.lastgroup
    stem = stem[:marker.start()]
    # Only peel stacked explicit labels (e.g. "Near Short Edit"). Intensity
    # words inside the remaining source name are distinctive and stay intact.
    while role in ("distance", "edit") and (marker := _SUFFIX.search(stem)) and marker.lastgroup in ("distance", "edit"):
        if marker.lastgroup == "distance":
            role = "distance"
        stem = stem[:marker.start()]
    if not any(ch.isalnum() for ch in stem):
        return None, None
    return (library_id, directory, vendor or "", collection or "", extension.lower(), stem), role


def variant_key(library_id, path, *, vendor="", collection=""):
    """Single-file key for explicit evidence. A bare Medium/Mid needs variant_families."""
    key, role = _family_evidence(library_id, path, vendor, collection)
    return key if role in ("distance", "edit") else None


def variant_families(records):
    """Map confirmed family keys to IDs (unranked); input: (id, library_id, path, vendor, collection)."""
    families, pending = defaultdict(list), defaultdict(list)
    distance, intensity = set(), set()
    for identifier, library_id, path, vendor, collection in records:
        key, role = _family_evidence(library_id, path, vendor, collection)
        if role in ("distance", "edit"):
            families[key].append(identifier)
            if role == "distance":
                distance.add(key)
        elif role == "conditional":
            pending[key].append(identifier)
        elif role == "intensity":
            intensity.add(key)
    for key, identifiers in pending.items():
        if key in distance and key not in intensity:
            families[key].extend(identifiers)
    return {key: ids for key, ids in families.items() if len(ids) > 1}


@dataclass(frozen=True)
class _Projection:
    representatives: np.ndarray
    children: dict

    def cache_charge(self):
        # Positions are bounded by the snapshot's two-million-row limit.
        return (256 + self.representatives.nbytes + sys.getsizeof(self.children)
                + sum(sys.getsizeof(key) + sys.getsizeof(items) + len(items) * sys.getsizeof(0)
                      for key, items in self.children.items()))

    def positions(self, rows, group_id):
        if group_id is None:
            return self.representatives
        if group_id in self.children:
            return self.children[group_id]
        # Singletons have no children; an arbitrary or hidden ID is not a group.
        match = np.flatnonzero(rows["id"] == group_id)
        if match.size:
            at = self.representatives.searchsorted(match[0])
            if at < self.representatives.size and self.representatives[at] == match[0]:
                return ()
        raise ValueError("Unknown similarity variant group")


def _catalog_positions(connection, rows):
    for start in range(0, len(rows), 500):
        checkpoint()
        ids = rows["id"][start:start + 500].tolist()
        records = connection.execute(
            "SELECT a.id,a.library_id,a.path,d.vendor,d.collection FROM main.audio_files a "
            "LEFT JOIN main.audio_details d ON d.file_id=a.id WHERE a.id IN ("
            + ",".join("?" for _ in ids) + ")", ids)
        positions = {file_id: pos for pos, file_id in enumerate(ids, start)}
        for file_id, library_id, path, vendor, collection in records:
            yield positions[file_id], library_id, path, vendor, collection


def _build_projection(connection, rows):
    families = variant_families(_catalog_positions(connection, rows))
    visible = np.ones(len(rows), dtype=bool)
    children = {}
    # SQL order is unspecified. Member display follows immutable raw order;
    # the best semantic score (then smallest file ID) wins in every sort.
    def rank(pos):
        row = rows[pos]
        score = row["semantic"]
        return (-score if math.isfinite(score) else math.inf, row["id"])

    for index, positions in enumerate(families.values()):
        if index % 500 == 0:
            checkpoint()
        best = min(positions, key=rank)
        members = sorted(pos for pos in positions if pos != best)
        visible[members] = False
        children[int(rows[best]["id"])] = members
    checkpoint()
    return _Projection(np.flatnonzero(visible), children)


class VariantProjectionCache:
    """Small per-service LRU. Oversized results and untrusted revisions bypass it."""

    def __init__(self, max_entries=4, max_rows=2_000_000, max_bytes=32 * 1024 * 1024):
        self.max_entries = max_entries
        self.max_rows = max_rows
        self.max_bytes = max_bytes
        self.entries = OrderedDict()
        self.lock = threading.Lock()

    def project(self, connection, snapshot):
        revision = trusted_search_revision(connection) if len(snapshot.rows) <= self.max_rows else None
        if revision is None:
            return _build_projection(connection, snapshot.rows)
        key = (snapshot.binding, revision)
        with self.lock:
            if key in self.entries:
                self.entries.move_to_end(key)
                return self.entries[key][0]
        projection = _build_projection(connection, snapshot.rows)
        charge = projection.cache_charge()
        if charge > self.max_bytes:
            return projection
        with self.lock:
            self.entries[key] = (projection, charge)
            self.entries.move_to_end(key)
            while (len(self.entries) > self.max_entries
                   or sum(size for _, size in self.entries.values()) > self.max_bytes):
                self.entries.popitem(last=False)
        return projection


def similarity_variants(service, session_id=None, tree_node_id=None, offset=0, limit=200, group_id=None):
    if (session_id is None) == (tree_node_id is None):
        raise ValueError("Specify exactly one session_id or tree_node_id")
    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 200:
        raise ValueError("Expected a nonnegative offset and a page size of 1 to 200")
    if group_id is not None and (type(group_id) is not int or not 0 < group_id < 2**63):
        raise ValueError("Expected a representative file ID")
    snapshot = (service.search_sessions.get(session_id) if session_id is not None
                else service.search_tree.load(tree_node_id, service.search_sessions))
    options = snapshot.executed_options or {}
    if (options.get("mode") != "audio" or options.get("query") or type(options.get("referenceId")) is not int
            or options["referenceId"] <= 0 or "externalReference" in options):
        raise ValueError("Variants require an internal audio reference similarity result")
    with catalog_read(service.database) as connection:
        validate_members(connection, snapshot, identity_cache=service.identity_cache)
        projection = service.variant_projection_cache.project(connection, snapshot)
        positions = projection.positions(snapshot.rows, group_id)
        page = snapshot.rows[list(positions[offset:offset + limit])]
        files = service._scored_records(connection, page)
        results = [{"file": file, "variantCount": 1 + len(projection.children.get(file["id"], ()))} for file in files]
    return {"total": len(positions), "sourceTotal": len(snapshot.rows), "offset": offset, "results": results}
