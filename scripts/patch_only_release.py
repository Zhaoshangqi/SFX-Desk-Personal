"""Offline preparation for the existing Windows distribution v1 protocol. Never signs or uploads."""
import argparse
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import struct
import sys

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa


RELEASES = "https://github.com/Zhaoshangqi/SFX-Desk-Personal/releases"
FIRST_INSTALL = "https://github.com/Zhaoshangqi/SFX-Desk-Personal/blob/main/docs/FIRST_INSTALL.md"
FEED = "sfx-distribution-v1.json"
SUMS = "SHA256SUMS.txt"
PUBLIC_BLOB_SHA = "b052c84c955bd8376c08b53ce77fbeb1d71e0b4a0bf31a56e18202328baefab7"
LAYOUTS = ("registered", "bound")
MAX_FEED = 128 * 1024
HASH = re.compile(r"[0-9a-f]{64}")
BASE_VERSION = "0.1.47"
BASE_FEED_SHA = "3f091aadc1996cc58478eea64beadd0e9afff571e09ac77c2289d82130c2e6fe"
BASE_PROGRAMS = {"registered": "973110c6d67ffdd2286bbd877753d7e15769720bbdb5597816213c540c3639af",
                 "bound": "05e76f7e5fcb79767ac64450fac90bfe10ec14b4bca8308cdff56486f4e861fd"}
APP = "SFX Desk Personal.exe"
PATCHABLE = {APP, "START-HERE.md", "resources/worker/sfx-worker.exe", "resources/worker/sfx-worker.pkg",
             "resources/worker/_internal/base_library.zip"}


def need(ok, message):
    if not ok:
        raise ValueError(message)


def unique(pairs):
    out = {}
    for k, v in pairs:
        need(k not in out, f"duplicate JSON key: {k}")
        out[k] = v
    return out


def parse(data):
    return json.loads(data, object_pairs_hook=unique)


def read_json(path):
    return parse(path.read_bytes())


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def version(value):
    need(isinstance(value, str) and re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", value),
         f"invalid stable version: {value}")
    parts = tuple(map(int, value.split(".")))
    need(max(parts) < 2**64, "version exceeds client limit")
    return parts


def keys(obj, names):
    need(isinstance(obj, dict) and obj.keys() == set(names.split()), f"expected fields: {names}")


def asset(item, name):
    keys(item, "name bytes sha256")
    need(item["name"] == name and type(item["bytes"]) is int and 0 < item["bytes"] < 2**31
         and HASH.fullmatch(item["sha256"]), f"invalid asset: {name}")


def validate_feed(feed):
    keys(feed, "schema version notes install update")
    target = feed["version"]
    v = version(target)
    need(type(feed["schema"]) is int and feed["schema"] == 1 and isinstance(feed["notes"], str)
         and 0 < len(feed["notes"].encode()) <= 16 * 1024, "invalid schema or release notes")
    parts, updates = feed["install"], feed["update"]
    need(isinstance(parts, list) and len(parts) <= 8, "at most eight installation files")
    need(isinstance(updates, list) and 0 < len(updates) <= 64, "need 1..64 direct routes")
    for index, item in enumerate(parts):
        suffix = ".exe" if index == 0 else f"-{index}.bin"
        asset(item, f"SFX-Desk-Personal-{target}-win-x64-Setup{suffix}")
    seen = set()
    for row in updates:
        keys(row, "from layout program_sha256 asset")
        source, layout = row["from"], row["layout"]
        need(version(source) < v and layout in LAYOUTS and HASH.fullmatch(row["program_sha256"]),
             f"invalid source identity: {source}/{layout}")
        need((source, layout) not in seen, f"duplicate route: {source}/{layout}")
        seen.add((source, layout))
        suffix = "-bound" if layout == "bound" else ""
        asset(row["asset"], f"SFX-Desk-Personal-{source}-to-{target}-Update{suffix}-win-x64.exe")


def public_key(path):
    blob = bytes.fromhex(path.read_text(encoding="utf-8-sig").strip())
    need(hashlib.sha256(blob).hexdigest() == PUBLIC_BLOB_SHA, "not the pinned stable public key")
    _, _, exponent_len, _, _, _ = struct.unpack("<6I", blob[:24])
    return rsa.RSAPublicNumbers(int.from_bytes(blob[24:24 + exponent_len], "big"),
                                int.from_bytes(blob[24 + exponent_len:], "big")).public_key()


def open_signed(data, key):
    need(len(data) <= MAX_FEED, "signed feed exceeds 128 KiB")
    env = parse(data.decode("utf8"))
    keys(env, "body signature")
    need(re.fullmatch(r"[0-9A-Fa-f]{768}", env["signature"]), "invalid RSA signature encoding")
    try:
        key.verify(bytes.fromhex(env["signature"]), env["body"].encode(), padding.PKCS1v15(), hashes.SHA256())
    except InvalidSignature as exc:
        raise ValueError("invalid stable feed signature") from exc
    body = parse(env["body"])
    validate_feed(body)
    return body


def check_public(feed, data, receipt, *, draft=False, sums=None):
    tag = "v" + feed["version"]
    need(receipt["tagName"] == tag and receipt["url"] == f"{RELEASES}/tag/{tag}" and
         receipt["isDraft"] is draft, f"wrong release state/tag in {tag} receipt")
    expected = [*feed["install"], *(e["asset"] for e in feed["update"]),
                {"name": FEED, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}]
    if sums is not None:
        expected.append({"name": SUMS, "bytes": len(sums), "sha256": hashlib.sha256(sums).hexdigest()})
    by_name = {}
    for row in receipt["assets"]:
        name = row["name"]
        need(name not in by_name and row["state"] == "uploaded" and
             row["url"] == f"{RELEASES}/download/{tag}/{name}", f"bad public asset: {name}")
        by_name[name] = row
    for a in expected:
        name = a["name"]
        row = by_name.get(name, {})
        need(row.get("size") == a["bytes"] and row.get("digest") == "sha256:" + a["sha256"],
             f"signed asset not matched by public receipt: {name}")
    if sums is not None:
        need(len(expected) == len(by_name), "unexpected assets in patch-only release receipt")
    return by_name


def qa_programs(root, entries):
    expected = {(e["from"], e["layout"]): e["asset"]["sha256"] for e in entries}
    programs = {layout: digest(root / "native" / exe)
                for layout, exe in zip(LAYOUTS, ("portable.exe", "bound.exe"))}
    need(len(set(programs.values())) == 2, "registered and bound target builds are not distinct")
    seen = set()
    for layout in LAYOUTS:
        for row in read_json(root / f"verified-{layout}.json"):
            route = row["from"], layout
            need(route not in seen and route in expected and row["layout"] == layout and
                 row["patchSha256"] == expected[route] and row["programSha256"] == programs[layout] and
                 row["syntheticDataUnchanged"] is True and type(row["restartedPid"]) is int and
                 row["restartedPid"] > 0, f"native QA receipt mismatch: {route}")
            seen.add(route)
    need(seen == expected.keys(), "native QA receipts do not cover all routes")
    return programs


@dataclass
class Snapshot:
    feed: dict
    programs: dict
    feed_hash: str


def snapshot(root, key):
    data = (root / "public-feed" / FEED).read_bytes()
    feed = open_signed(data, key)
    by_name = check_public(feed, data, read_json(root / "public-receipt.json"))
    report = read_json(root / "verified-public-feed.json")
    checksum = hashlib.sha256(data).hexdigest()
    need(report["signatureVerified"] is True and report["publicLatest"] == feed["version"] and
         report["feedSha256"] == checksum, "public latest verification receipt mismatch")
    sums = root / "release" / SUMS
    check_file(sums, {"name": SUMS, "bytes": by_name[SUMS]["size"],
                      "sha256": by_name[SUMS]["digest"].removeprefix("sha256:")})
    expected = sorted(r["digest"].removeprefix("sha256:") + "  " + n for n, r in by_name.items() if n != SUMS)
    need(sorted(sums.read_text(encoding="ascii").splitlines()) == expected, "public checksums differ")
    programs = qa_programs(root, feed["update"])
    if feed["install"]:
        fresh = read_json(root / "verified-fresh.json")
        need(all(fresh.get(k) is True for k in ("sameAsPatchedProgram", "cleanProfile", "testRegistrationRemoved")),
             "base fresh-install acceptance missing")
        manifest = read_json(root / "payload" / "package-manifest.json")
        app = [r["sha256"] for r in manifest["files"] if r["path"] == "SFX Desk Personal.exe"]
        need(app == [programs["registered"]] and manifest["profileIncluded"] is False and
             manifest["installerVersion"] == feed["version"], "base payload/program mismatch")
    return Snapshot(feed, programs, checksum)


def required(base, previous, target):
    need(base.feed["install"], "first-install base has no installer")
    need(version(base.feed["version"]) <= version(previous.feed["version"]) < version(target),
         "expected base <= previous < target")
    routes = {}
    for snap in (base, previous):
        entries = [(r["from"], r["layout"], r["program_sha256"]) for r in snap.feed["update"]]
        entries.extend((snap.feed["version"], layout, sha) for layout, sha in snap.programs.items())
        for v, layout, sha in entries:
            need(routes.setdefault((v, layout), sha) == sha, f"conflicting source hashes: {v}/{layout}")
    for v, _ in routes:
        need(all((v, layout) in routes for layout in LAYOUTS) and
             routes[v, "registered"] != routes[v, "bound"], f"incomplete or ambiguous layouts for {v}")
    need(len(routes) <= 64, "support matrix exceeds v1 limit; review base/support policy")
    return routes


def production_base(base):
    need(base.feed["version"] == BASE_VERSION and base.feed_hash == BASE_FEED_SHA and base.programs == BASE_PROGRAMS,
         "production requires the pinned public 0.1.47 base and layout identities")


def match_routes(entries, expected):
    actual = {(r["from"], r["layout"]): r["program_sha256"] for r in entries}
    need(len(actual) == len(entries) and actual == expected, "patches do not match supported versions/layout hashes")


def check_file(path, a):
    need(path.name == a["name"] and path.is_file() and path.stat().st_size == a["bytes"] and
         digest(path) == a["sha256"], f"local bytes do not match: {path}")


def inventory(path, v):
    doc = read_json(path)
    need(doc["profileIncluded"] is False and doc["installerVersion"] == v, f"unexpected payload: {path}")
    rows, seen = {}, set()
    for row in doc["files"]:
        name = row["path"]
        p = PurePosixPath(name)
        need(p.parts and not p.is_absolute() and p.as_posix() == name and ".." not in p.parts and
             ":" not in name and "\\" not in name and p.parts[0].lower() not in ("data", "cache") and
             name.casefold() not in seen and type(row["bytes"]) is int and row["bytes"] >= 0 and
             HASH.fullmatch(row["sha256"]), f"invalid payload entry in {path}: {name}")
        rows[name] = (row["bytes"], row["sha256"])
        seen.add(name.casefold())
    need(PATCHABLE <= rows.keys(), f"incomplete program manifest: {path}")
    return rows


def compatible(old, new):
    changes = (old.keys() ^ new.keys()) | {n for n in (old.keys() & new.keys()) - PATCHABLE if old[n] != new[n]}
    need(not changes, f"requires a full base, not a routine patch: {sorted(changes)[:5]}")


def audit_payloads(build, routes, target, manifests):
    versions = {v for v, _ in routes}
    need(versions == manifests.keys(), "provide one archived package manifest per supported version")
    target_path = build / "payload" / "package-manifest.json"
    new = inventory(target_path, target)
    new_hash = digest(target_path)
    need(new[APP][1] == digest(build / "native/portable.exe"), "target manifest does not match native build")
    for v in versions:
        path = manifests[v]
        old = inventory(path, v)
        need(old[APP][1] == routes[v, "registered"], f"wrong registered source manifest for {v}")
        compatible(old, new)
        # Bind the two audited manifests to the check emitted by the real registered patch builder.
        lines = (build / f"{v}-registered" / "entries.iss").read_text(encoding="utf-8-sig").splitlines()
        guard = f"  AddCheck('package-manifest.json', '{digest(path)}', '{new_hash}');"
        need(guard in lines, f"compiled-route inputs do not reference audited manifests for {v}")


def prepare(build, routes, target, notes, manifests):
    audit_payloads(build, routes, target, manifests)
    entries, paths = [], []
    for v, layout in sorted(routes, key=lambda k: (version(k[0]), k[1])):
        folder = build / f"{v}-{layout}" / "output"
        row = read_json(folder / "update-entry.json")
        need((row["from"], row["layout"]) == (v, layout), f"wrong entry in {folder}")
        entries.append(row)
    body = {"schema": 1, "version": target, "notes": notes, "install": [], "update": entries}
    validate_feed(body)
    match_routes(entries, routes)
    for row in entries:
        folder = build / f"{row['from']}-{row['layout']}" / "output"
        path = folder / row["asset"]["name"]
        check_file(path, row["asset"])
        paths.append(path)
    programs = qa_programs(build, entries)
    need(all(r["program_sha256"] != programs[r["layout"]] for r in entries), "source equals target program")
    # The signer embeds the literal body as a string alongside a 3072-bit RSA signature.
    estimated = json.dumps({"body": body_text(body), "signature": "0" * 768}, ensure_ascii=False)
    need(len(estimated.encode()) <= MAX_FEED, "proposed envelope exceeds v1 size limit")
    return body, paths


def body_text(obj):
    return json.dumps(obj, indent=2, ensure_ascii=False) + "\n"


def landing(base):
    v = base.feed["version"]
    lines = [f"## Windows 首次安装：基础版本 {v}", ""]
    if v == BASE_VERSION:
        lines += [f"[首次安装固定入口]({FIRST_INSTALL})", ""]
    lines += [f"从[基础版本发布页]({RELEASES}/tag/v{v})或下方链接下载全部文件，保留原名，放在同一个文件夹。",
              "运行 Setup EXE，选择本地非 C 盘的新目录。安装后打开「关于和更新」→「检查更新」，有补丁时选择「安装并重启」。",
              "已安装的用户直接在软件内更新，不要用基础包覆盖安装。仅补丁版本不再提供旧在线安装器的快捷下载入口。", ""]
    for a in base.feed["install"]:
        name = a["name"]
        lines.append(f"- [{name}]({RELEASES}/download/v{v}/{name})（{a['bytes']} 字节，SHA-256：`{a['sha256']}`）")
    return "\n".join(lines) + "\n"


def signed_inventory(key, path, body):
    need(path.name == FEED and path.stat().st_size <= MAX_FEED, "wrong signed catalog file")
    data = path.read_bytes()
    need(open_signed(data, key) == body and not body["install"], "signed feed differs from proposed patch-only body")
    listing = [(e["asset"]["name"], e["asset"]["sha256"]) for e in body["update"]]
    listing.append((FEED, hashlib.sha256(data).hexdigest()))
    return data, "".join(f"{sha}  {name}\n" for name, sha in sorted(listing))


def write_new(folder, files, inputs):
    # Never follow a redirected output path or overwrite any rehearsal/release input.
    folder = folder.absolute()
    need(folder.parent.is_dir() and not folder.exists(), "use a new output folder under an existing directory")
    for parent in folder.parents:
        info = parent.lstat()
        need(not parent.is_symlink() and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT,
             f"redirected output parent: {parent}")
    folder = folder.resolve()
    if os.name == "nt":
        need(re.fullmatch("[D-Z]:", folder.drive.upper()), "use a local non-C output directory")
    need(not any(folder.is_relative_to(root.resolve()) for root in inputs), "output inside read-only release inputs")
    folder.mkdir()
    for name, content in files.items():
        with (folder / name).open("x", encoding="utf8", newline="\n") as f:
            f.write(content)


def cli():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for action in ("plan", "prepare", "check-signed", "rehearse"):
        p = sub.add_parser(action)
        p.add_argument("--base", type=Path, required=True, help="public full release archive")
        if action == "rehearse":
            p.add_argument("--base-version", required=True, help="historical first-install version")
        else:
            p.set_defaults(base_version=BASE_VERSION)
        p.add_argument("--previous", type=Path, required=True, help="previous public latest archive")
        p.add_argument("--previous-version", required=True)
        p.add_argument("--target", required=True)
        p.add_argument("--public-key", type=Path, required=True, help="stable PUBLIC blob, never a private key")
        p.add_argument("--out", type=Path, required=True, help="new metadata-only directory")
        if action != "plan":
            p.add_argument("--build-root", type=Path, required=True, help="route outputs, native builds and QA receipts")
            p.add_argument("--manifests", type=Path, required=True, help="JSON map: source version -> package manifest path")
        if action in ("prepare", "check-signed"):
            p.add_argument("--notes", type=Path, required=True, help="plain UTF-8 update notes")
        if action == "check-signed":
            p.add_argument("--signed-feed", type=Path, required=True)
            group = p.add_mutually_exclusive_group()
            group.add_argument("--draft-receipt", type=Path)
            group.add_argument("--public-receipt", type=Path)
    args = parser.parse_args()
    key = public_key(args.public_key)
    base = snapshot(args.base, key)
    if args.action != "rehearse":
        production_base(base)
    previous = base if args.previous.resolve() == args.base.resolve() else snapshot(args.previous, key)
    need((base.feed["version"], previous.feed["version"]) == (args.base_version, args.previous_version),
         "base or predecessor version does not match requested policy")
    routes = required(base, previous, args.target)
    report = {"action": args.action, "target": args.target, "base": args.base_version,
              "baseFeedSha256": base.feed_hash, "previous": args.previous_version,
              "previousFeedSha256": previous.feed_hash, "baseParts": base.feed["install"],
              "requiredRoutes": [{"from": v, "layout": layout, "program_sha256": sha}
                                 for (v, layout), sha in sorted(routes.items(), key=lambda x: (version(x[0][0]), x[0][1]))],
              "networkUsed": False}
    files = {"FIRST-INSTALL.md": landing(base)}
    inputs = [args.base, args.previous]
    if args.action != "plan":
        build = args.build_root.resolve()
        inputs.append(build)
        recorded = snapshot(build, key) if args.action == "rehearse" else None
        notes = recorded.feed["notes"] if recorded else args.notes.read_text(encoding="utf-8-sig").strip()
        manifests = {v: args.manifests.resolve().parent / p for v, p in read_json(args.manifests).items()}
        body, paths = prepare(build, routes, args.target, notes, manifests)
        files["distribution-body.json"] = body_text(body)
        files["release-notes.md"] = notes + "\n\n" + landing(base)
        patches = [e["asset"] for e in body["update"]]
        report.update(verifiedPatchBytes=sum(a["bytes"] for a in patches), nativeQA="recorded receipts",
                      auditedSourceManifests={v: digest(p) for v, p in manifests.items()},
                      patches=[dict(a, path=str(p)) for a, p in zip(patches, paths)], candidateSignatureVerified=False)
        if recorded:
            need(recorded.feed["version"] == args.target and
                 sorted(recorded.feed["update"], key=lambda e: e["asset"]["name"]) ==
                 sorted(body["update"], key=lambda e: e["asset"]["name"]),
                 "prepared route inventory differs from genuine signed target release")
            report.update(recordedTargetFeedSha256=recorded.feed_hash,
                          recordedSignedTargetMatched=True, historicalReplayOnly=True)
        if args.action == "check-signed":
            path = args.signed_feed.resolve()
            data, files[SUMS] = signed_inventory(key, path, body)
            receipt = args.draft_receipt or args.public_receipt
            if receipt:
                check_public(body, data, read_json(receipt), draft=bool(args.draft_receipt), sums=files[SUMS].encode())
                report["matchedReceipt"] = str(receipt.resolve())
            files["upload-files.json"] = body_text([str(p) for p in (*paths, path, args.out.resolve() / SUMS)])
            report.update(candidateSignatureVerified=True, signedFeedSha256=hashlib.sha256(data).hexdigest())
    files["preflight.json"] = body_text(report)
    write_new(args.out, files, inputs)
    print(f"{args.action}: {len(routes)} direct routes; {len(base.feed['install'])} pinned base parts; "
          f"metadata: {args.out.resolve()}")


if __name__ == "__main__":
    try:
        cli()
    except (ValueError, OSError, KeyError, TypeError) as error:
        sys.exit(f"release preflight failed: {error}")
