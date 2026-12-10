"""Offline release gates. Set SFX_RELEASE_ARCHIVES to opt in to the public archive replay."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import patch_only_release as release


def asset(name, digest="a" * 64):
    return {"name": name, "bytes": 1, "sha256": digest}


def fixture():
    return {
        "schema": 1, "version": "0.1.47", "notes": "Release notes",
        "install": [asset("SFX-Desk-Personal-0.1.47-win-x64-Setup.exe"),
                    asset("SFX-Desk-Personal-0.1.47-win-x64-Setup-1.bin")],
        "update": [{"from": "0.1.46", "layout": layout, "program_sha256": char * 64,
                    "asset": asset("SFX-Desk-Personal-0.1.46-to-0.1.47-Update" + suffix + "-win-x64.exe")}
                   for layout, char, suffix in (("registered", "1", ""), ("bound", "2", "-bound"))],
    }


class ReleaseGates(unittest.TestCase):
    def test_runtime_change_addition_removal_not_patchable(self):
        for before, after in (({"runtime": (1, "a")}, {"runtime": (1, "b")}),
                              ({}, {"model": (1, "a")}), ({"model": (1, "a")}, {})):
            with self.assertRaisesRegex(ValueError, "full base"):
                release.compatible(before, after)
        release.compatible({"SFX Desk Personal.exe": (1, "a")}, {"SFX Desk Personal.exe": (1, "b")})

    def test_split_limits_and_exact_names(self):
        feed = fixture()
        release.validate_feed(feed)
        for part in (dict(bytes=2**31), dict(bytes=True), dict(bytes=0),
                     dict(name="../setup.exe"), dict(name="SFX-Desk-Personal-0.1.47-win-x64-Setup-2.bin"),
                     dict(sha256="A" * 64)):
            invalid = copy.deepcopy(feed)
            invalid["install"][1].update(part)
            with self.subTest(part=part), self.assertRaises(ValueError):
                release.validate_feed(invalid)
        feed["install"] *= 5
        with self.assertRaises(ValueError):
            release.validate_feed(feed)

    def test_patch_only_uses_empty_install_but_requires_routes(self):
        feed = fixture()
        feed["install"] = []
        release.validate_feed(feed)
        for field, value in (("update", []), ("update", feed["update"] * 2),
                             ("update", feed["update"] * 33), ("notes", "x" * 16385),
                             ("baseVersion", "0.1.46"), ("version", "0.1.046")):
            with self.subTest(field=field), self.assertRaises(ValueError):
                release.validate_feed({**feed, field: value})

    def test_routes_exact_and_fail_closed(self):
        entries = fixture()["update"]
        expected = {(row["from"], row["layout"]): row["program_sha256"] for row in entries}
        release.match_routes(entries, expected)
        for bad in (entries[:-1], entries * 2, [{**entries[0], "program_sha256": "2" * 64}, entries[1]]):
            with self.assertRaises(ValueError):
                release.match_routes(bad, expected)

    def test_hash_the_file_not_just_its_name_or_size(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "patch.exe"
            path.write_bytes(b"x")
            entry = asset(path.name, release.digest(path))
            release.check_file(path, entry)
            path.write_bytes(b"y")
            with self.assertRaises(ValueError):
                release.check_file(path, entry)


@unittest.skipUnless(os.environ.get("SFX_RELEASE_ARCHIVES"), "requires genuine local public archives")
class PublicArchive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        archive = Path(os.environ["SFX_RELEASE_ARCHIVES"]).resolve()
        cls.a = archive / "sfx-desk-release-0.1.46-20261209"
        cls.b = archive / "sfx-desk-release-0.1.47-20261210"
        cls.key = release.public_key(archive / "sfx-desk-online-update-0.1.41-20261208/stable-public-key.txt")
        cls.old = release.snapshot(cls.a, cls.key)
        cls.new = release.snapshot(cls.b, cls.key)
        cls.manifests = {f"0.1.{i}": archive / folder / "payload/package-manifest.json" for i, folder in (
            (42, "sfx-desk-release-0.1.42-20261208-notice-r2"), (43, "sfx-desk-release-0.1.43-20261209"),
            (44, "sfx-desk-release-0.1.44-20261209"), (45, "sfx-desk-release-0.1.45-20261209"),
            (46, cls.a.name))}

    def test_next_requires_both_hashes_for_six_versions(self):
        routes = release.required(self.new, self.new, "0.1.48")
        self.assertEqual(len(routes), 12)
        self.assertNotEqual(routes["0.1.47", "bound"], routes["0.1.47", "registered"])
        page = release.landing(self.new)
        self.assertIn("关于和更新", page)
        self.assertIn(release.FIRST_INSTALL, page)
        for part in self.new.feed["install"]:
            self.assertIn("/download/v0.1.47/" + part["name"], page)
        self.assertNotIn("latest/download", page)
        self.assertNotIn("Online-Setup.exe", page)
        release.production_base(self.new)
        with self.assertRaisesRegex(ValueError, "pinned"):
            release.production_base(self.old)
        published_page = (Path(__file__).resolve().parents[1] / "docs/FIRST_INSTALL.md").read_text(encoding="utf8")
        for part in self.new.feed["install"]:
            self.assertIn("/download/v0.1.47/" + part["name"], published_page)
            self.assertIn(part["sha256"], published_page)
        self.assertNotIn("latest/download", published_page)
        self.assertNotIn("Online-Setup.exe", published_page)

    def test_different_base_and_predecessor(self):
        self.assertEqual(release.required(self.old, self.new, "0.1.48"),
                         release.required(self.new, self.new, "0.1.48"))
        with self.assertRaises(ValueError):
            release.required(self.new, self.old, "0.1.48")

    def test_recorded_patches_and_qa_match_public_signed_inventory(self):
        routes = release.required(self.old, self.old, "0.1.47")
        feed, paths = release.prepare(self.b, routes, "0.1.47", self.new.feed["notes"], self.manifests)
        self.assertEqual(feed["install"], [])
        self.assertEqual(len(paths), 10)
        self.assertCountEqual(feed["update"], self.new.feed["update"])

    def test_rejects_wrong_source_manifest(self):
        bad = {**self.manifests, "0.1.42": self.manifests["0.1.43"]}
        with self.assertRaises(ValueError):
            release.audit_payloads(self.b, release.required(self.old, self.old, "0.1.47"), "0.1.47", bad)

    def test_rejects_misattributed_native_qa(self):
        original = release.read_json
        def swapped(path):
            rows = original(path)
            rows[0]["programSha256"] = self.new.programs["bound"]
            return rows
        with patch.object(release, "read_json", swapped), self.assertRaisesRegex(ValueError, "QA receipt"):
            release.qa_programs(self.b, self.new.feed["update"])

    def test_tampered_signature_and_unsigned_body_rejected(self):
        envelope = json.loads((self.b / "public-feed" / release.FEED).read_bytes())
        envelope["body"] += " "
        for item in (envelope, self.new.feed):
            with self.assertRaises(ValueError):
                release.open_signed(json.dumps(item).encode(), self.key)

    def test_real_signed_full_feed_is_not_a_signed_patch_only_feed(self):
        with self.assertRaisesRegex(ValueError, "patch-only body"):
            release.signed_inventory(self.key, self.b / "public-feed" / release.FEED,
                                     {**self.new.feed, "install": []})

    def test_strict_receipt_refuses_even_genuine_extra_bootstrap(self):
        # The real full receipt contains precisely one unlisted binary, the legacy bootstrap.
        raw = (self.b / "public-feed" / release.FEED).read_bytes()
        state = release.read_json(self.b / "public-receipt.json")
        sums = (self.b / "release" / release.SUMS).read_bytes()
        with self.assertRaisesRegex(ValueError, "unexpected assets"):
            release.check_public(self.new.feed, raw, state, sums=sums)

    @unittest.skipUnless(os.name == "nt", "Windows PowerShell 7 release path")
    def test_signer_validation_only_explicit_modes(self):
        signer = Path(__file__).resolve().parents[1] / "scripts/sign-distribution.ps1"
        body = {**self.new.feed, "install": []}
        with tempfile.TemporaryDirectory() as folder:
            patch_body = Path(folder) / "distribution-body.json"
            out = Path(folder) / release.FEED
            patch_body.write_text(json.dumps(body), encoding="utf8")
            for src, patch_only, message in ((patch_body, True, "Validated distribution inputs"),
                                             (patch_body, False, "A full release must include"),
                                             (self.b / "distribution-body.json", True, "Patch-only requires")):
                cmd = ["pwsh", "-NoProfile", "-NonInteractive", "-File", str(signer), "-ValidateOnly",
                       "-BodyFile", str(src), "-Output", str(out), "-Assets", str(self.b)]
                result = subprocess.run(cmd + (["-PatchOnly"] if patch_only else []),
                                        capture_output=True, encoding="utf8", errors="replace", timeout=120)
                self.assertIn(message, result.stdout + result.stderr)
                self.assertEqual(result.returncode == 0, src == patch_body and patch_only)
                self.assertFalse(out.exists())

    def test_receipt_rejects_wrong_tag_url_digest_state_and_missing_asset(self):
        path = self.b / "public-feed" / release.FEED
        state = release.read_json(self.b / "public-receipt.json")
        for change in ("tag", "url", "hash", "draft", "state", "missing"):
            bad = copy.deepcopy(state)
            if change == "tag": bad["tagName"] = "v0.1.48"
            if change == "url": bad["assets"][0]["url"] = "https://example.org/patch"
            if change == "hash": bad["assets"][0]["digest"] = "sha256:" + "f" * 64
            if change == "draft": bad["isDraft"] = True
            if change == "state": bad["assets"][0]["state"] = "deleted"
            if change == "missing": del bad["assets"][0]
            with self.subTest(change=change), self.assertRaises(ValueError):
                release.check_public(self.new.feed, path.read_bytes(), bad)
