"""Verify a newly packaged library-progress UI using an existing isolated QA profile.

Run with the installed project .venv Python, --portable <portable-candidates/...>
and --profile <.cache/.../data>. Stop the fixture worker first. The profile must
contain only small, existing .cache source fixtures and a checkpointed database.
Use --library-id when more than one library exists. No fixture is generated.
--self-test exercises safety checks without launching an app or using a database.
Workbench geometry is checked at 1920x1024, 1440x900 and 1280x900, including
permanent history, visible filters/counts and dedicated index/batch navigation.
--result-waveforms additionally requires exactly three matching owned fixtures
and verifies native thumbnails and compact result columns at all three sizes.
--library-workspaces preauthorizes only uniquely named QA groups using the selected
fixture library or no libraries. Requires exactly three existing fixture records.
Original SoundSeeker inspection/import is forbidden, even when this flag is off.
--empty-history deletes only the prevalidated three-file QA profile's test search
roots via UI and checks catalog fallback/reload, instead of running indexing tests.
--player-controls also checks persistent .37/0 volume across two fixtures, both
preview channels and reload. A test-only pre-mute PCM tap checks CORS decoding;
an independent zero-gain output path plus --mute-audio prevents hardware playback.
The exact original synthetic-profile volume key is restored, including absence.
This is signal/transport evidence, not audible listening. Full indexing QA follows.
"""

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import socket
import sqlite3
import stat
import subprocess
import sys
import threading
import time
import uuid
from urllib.parse import urlsplit

from verify_library_workspaces_qa import (WORKSPACE_GUARD, WorkspaceQATests, check_fixture,
                                        check_history_actions, check_selects, check_source_fixture,
                                        verify_history_actions, verify_library_workspaces,
                                        verify_refreshed_snapshot_facets, wait_snapshot_facets,
                                        native_request, settled_call)


PROJECT = Path(__file__).resolve().parents[1]
VIEWPORTS = ((1920, 1024), (1440, 900), (1280, 900))


def owned_path(value, parent, *, directory=True):
    original = Path(value)
    if not original.is_absolute() or ".." in original.parts:
        raise ValueError(f"An explicit absolute owned path is required: {value}")
    try:
        resolved = original.resolve(strict=True)
        boundary = Path(parent).resolve(strict=True)
        if resolved == boundary or not resolved.is_relative_to(boundary):
            raise ValueError(f"Path is not strictly inside {boundary}: {value}")
        for component in (original, *original.parents):
            reject_link(component)
        if directory and not resolved.is_dir() or not directory and not resolved.is_file():
            raise ValueError(f"Wrong path type: {value}")
        return resolved
    except OSError as error:
        raise ValueError(f"Owned path must already exist: {value}") from error


def reject_link(path):
    metadata = path.lstat()
    if stat.S_ISLNK(metadata.st_mode) or getattr(metadata, "st_file_attributes", 0) & 0x400:
        raise ValueError(f"Symlinks and reparse points are not allowed: {path}")


def choose_library(libraries, identifier=None):
    choices = [library for library in libraries if identifier is None or library["id"] == identifier]
    if len(choices) != 1:
        raise ValueError("Supply --library-id selecting exactly one existing QA library")
    return choices[0]


def check_health(health, profile, models):
    for key, expected in (("dataRoot", profile), ("modelRoot", models)):
        actual = health.get(key)
        if not isinstance(actual, str) or not Path(actual).is_absolute() or Path(actual).resolve() != expected:
            raise ValueError(f"Worker identity rejected: {key}={actual!r}, expected {expected}")


def check_preview_volume(snapshot, expected):
    assert snapshot["slider"] == expected, "Preview slider reset after switching/reload"
    assert snapshot["stored"] is not None and float(snapshot["stored"]) == expected, "Persistent preview volume reset"
    assert len(snapshot["media"]) == 2 and {item["label"] for item in snapshot["media"]} == {"音频预览", "选区音频预览"}, "Missing preview channel"
    assert all(abs(item["volume"] - expected) < 1e-7 for item in snapshot["media"]), "Full/region media volume differs from persistent slider"


def check_player_signal(evidence, expected):
    assert evidence["safe"] and evidence["contextState"] == "running", "No verified hardware-silent WebAudio route"
    assert evidence["crossOrigin"] == "anonymous" and evidence["src"], "Missing anonymous-CORS media source"
    assert abs(evidence["volume"] - expected) < 1e-7 and evidence["unmutedDuringProbe"], "Signal probe stayed media-muted or changed volume"
    assert evidence["samples"] >= 2 and evidence["sampleSpan"] >= .01, "No advancing AudioContext sampling window"
    assert math.isfinite(evidence["peak"]) and evidence["peak"] >= 0, "Invalid PCM peak"
    assert evidence["muteGain"] == 0 and evidence["outputPeak"] == 0, "Hardware output was not zero"
    assert (evidence["peak"] > 1e-7 if expected > 0 else evidence["peak"] == 0), "No decoded WebAudio signal (possible CORS silence), or volume zero leaked signal"
    assert evidence["paused"] and not evidence["ended"], "Space must pause actual media before natural end"
    assert abs(evidence["gain"]) < 1e-7, "Envelope gain did not reach zero after Space pause"
    ramps = [call for call in evidence["calls"] if call["method"] == "linearRampToValueAtTime"]
    assert any(call["args"][0] == 1 and .004 <= call["args"][1] - call.get("startTime", call["at"]) <= .006 for call in ramps), "Missing 5 ms fade-in ramp"
    fades = [call for call in evidence["calls"][evidence["pauseMarker"]:]
             if call["method"] == "linearRampToValueAtTime" and call["args"][0] == 0]
    assert fades and .004 <= fades[-1]["args"][1] - fades[-1].get("startTime", fades[-1]["at"]) <= .006, "Missing Space-triggered 5 ms fade-out"
    fade_end = fades[-1]["args"][1]
    assert evidence["contextTime"] >= fade_end, "Sampled before scheduled fade end"
    assert evidence["pauseEvents"] and all(event["contextTime"] >= fade_end and abs(event["gain"]) < 1e-7
                                          for event in evidence["pauseEvents"]), "Media paused before envelope reached zero"


def check_bounds(bounds, container, name):
    assert bounds and bounds["visible"] and bounds["unclipped"], f"Hidden or clipped {name}"
    assert bounds["width"] > 0 and bounds["height"] > 0, f"Missing {name}"
    assert bounds["x"] >= container.get("x", 0) - 1 and bounds["y"] >= container.get("y", 0) - 1, f"{name} starts outside its container"
    assert bounds["x"] + bounds["width"] <= container.get("x", 0) + container["width"] + 1, f"{name} overflows horizontally"
    assert bounds["y"] + bounds["height"] <= container.get("y", 0) + container["height"] + 1, f"{name} overflows vertically"


def check_summary_counts(counts, progress=None):
    stages = (("metadata", "提取文件信息计数", "提取"), ("vectors", "生成向量计数", "向量"), ("ucs", "UCS 分类计数", "UCS"))
    assert [count["label"] for count in counts] == [label for _, label, _ in stages], "Missing/duplicate summary stage counts"
    for count, (key, label, prefix) in zip(counts, stages):
        assert count["visible"] and count["unclipped"] and count["textFits"], f"Summary count is hidden or truncated: {label}"
        assert count["whiteSpace"] == "nowrap", f"Summary count split across lines: {label}"
        match = re.fullmatch(rf"{prefix} (未知|[0-9,\s]+) / (待确认|[0-9,\s]+)(（无需处理）)?", count["text"])
        assert match, f"Unexpected summary count: {count['text']}"
        if progress is not None:
            processed, total, empty = match.groups()
            native = progress[key]
            assert processed != "未知" and int(re.sub(r"[,\s]", "", processed)) == native["processed"], f"Stale processed count: {label}"
            plan_ready = progress.get("indexPlanReady", progress.get("discoveryComplete", False))
            if key != "metadata" and not plan_ready:
                assert total == "待确认" and not empty, f"Premature total: {label}"
            else:
                assert total != "待确认" and int(re.sub(r"[,\s]", "", total)) == native["total"], f"Stale total: {label}"
                assert bool(empty) == (native["total"] == 0), f"Incorrect zero-work status: {label}"


def check_footer(layout):
    footer, player, viewport = layout["footer"], layout["player"], layout["viewport"]
    assert layout["scrollWidth"] <= viewport["width"] + 1, "Page-level horizontal overflow"
    assert layout["scrollHeight"] <= viewport["height"] + 1, "Page-level vertical overflow"
    check_bounds(footer, viewport, "index footer")
    check_bounds(player, viewport, "player")
    assert footer["y"] >= player["y"] + player["height"] - 1, "Footer overlaps the player"
    assert footer["height"] <= 96, "Index summary is not a compact footer"
    check_summary_counts(layout["summaryCounts"])
    for count in layout["summaryCounts"]:
        check_bounds(count, footer, count["label"])


def check_geometry(layout, restored=None):
    check_footer(layout)
    assert not layout["mainHidden"] and layout["mainVisible"], "Workbench is hidden or unmounted"
    assert not layout["management"] and not layout["progressDialogs"] and not layout["visibleProgressPanels"], "Management is overlaying the workbench"
    regions = layout["regions"]
    assert set(regions) == {"resource", "results", "detail", "player"}
    for name, bounds in regions.items():
        check_bounds(bounds, layout["viewport"], name)
    assert regions["resource"]["x"] + regions["resource"]["width"] <= regions["results"]["x"] + 1
    assert regions["results"]["x"] + regions["results"]["width"] <= regions["detail"]["x"] + 1
    assert all(bounds["y"] + bounds["height"] <= regions["player"]["y"] + 1
               for name, bounds in regions.items() if name != "player"), "Player overlaps a workbench region"
    history = layout["history"]
    assert history["permanent"] and history["compact"], "History must be a permanent compact section, not a drawer"
    check_bounds(history["frame"], regions["resource"], "history allocation")
    check_bounds(history, history["frame"], "history section")
    check_bounds(history["scroll"], history, "history list")
    assert history["height"] <= 200 + 1 and history["overflowY"] in {"auto", "scroll"}, "History must be bounded with its own scroll"
    check_history_actions(history)
    check_selects(layout["selects"])
    assert layout["controls"] and layout["tables"], "Missing visible filters or result tables"
    for control in layout["controls"]:
        assert not control["disclosure"], f"Control still behind a disclosure: {control['label']}"
        check_bounds(control, regions["results"], control["label"])
    for table in layout["tables"]:
        check_bounds(table, regions["results"], "result table")
        assert table["overflowY"] in {"auto", "scroll"} and table["overflowX"] in {"auto", "scroll"}, "Result table must scroll independently"
    if layout.get("workspaceSelector"):
        check_bounds(layout["workspaceSelector"], layout["viewport"], "workspace selector")
        check_bounds(layout["workspaceManagerButton"], layout["viewport"], "manage workspaces")
        check_selects([layout["workspaceSelector"]])
    for bar in layout["categoryBars"]:
        check_bounds(bar, regions["results"], "result category bar")
        assert bar["overflowX"] in {"auto", "scroll"}, "Category bar cannot scroll independently"
        assert not bar["busy"], "Current complete snapshot category counts are not ready"
        assert bar["textFits"] and all(chip["visible"] and chip["textFits"] and not chip["disclosure"] for chip in bar["chips"]), "Unreadable result categories"
    assert layout["categoryBars"], "Missing current result category bar"
    if restored is not None:
        check_geometry(restored)
        for name in ("footer", "player", "results"):
            for dimension in ("x", "y", "width", "height"):
                assert abs(layout[name][dimension] - restored[name][dimension]) <= 1, f"Workbench restoration shifted {name}.{dimension}"
        for dimension in ("x", "y", "width", "height"):
            assert abs(history["frame"][dimension] - restored["history"]["frame"][dimension]) <= 1, f"History allocation changed: {dimension}"


def check_management_geometry(layout, before, name):
    check_footer(layout)
    assert layout["mainHidden"] and not layout["mainVisible"], "Management must hide, not replace or overlay, main"
    assert not layout["progressDialogs"], "Index progress must not be a popup"
    assert len(layout["management"]) == 1 and layout["management"][0]["name"] == name, "Wrong dedicated workspace"
    management = layout["management"][0]
    check_bounds(management, layout["viewport"], name)
    assert management["overflowY"] in {"auto", "scroll"}, "Management page cannot scroll its full stages"
    assert management["y"] + management["height"] <= layout["player"]["y"] + 1, "Management page overlaps the player"
    assert layout["visibleProgressPanels"] == (1 if name == "库与索引工作区" else 0)
    if name == "库与索引工作区":
        assert layout["originalImportPanels"] == 0, "Normal index page mounted original-index import UI"
    for region in ("footer", "player"):
        for dimension in ("x", "y", "width", "height"):
            assert abs(before[region][dimension] - layout[region][dimension]) <= 1, f"Navigation shifted {region}.{dimension}"


def check_snapshot(before, after, *, workbench_hidden=False):
    assert before.keys() == after.keys(), "Snapshot fields changed"
    for key in before:
        if key == "columns" and workbench_hidden:
            before_columns = [{field: value for field, value in column.items() if field != "scroll"} for column in before[key]]
            after_columns = [{field: value for field, value in column.items() if field != "scroll"} for column in after[key]]
            assert before_columns == after_columns, "Hidden result DOM/selection changed"
        elif key != "audio":
            assert before[key] == after[key], f"Search/selection snapshot changed: {key}"
    assert before["audio"].keys() == after["audio"].keys(), "Player snapshot fields changed"
    for key in before["audio"]:
        if key == "time":
            assert abs(before["audio"][key] - after["audio"][key]) <= .05, "Paused playback position changed"
        else:
            assert before["audio"][key] == after["audio"][key], f"Player identity/state changed: {key}"


def source_hashes(roots, deadline):
    remaining_ms(deadline)
    output = {}
    total_bytes = 0
    for root in sorted(set(roots)):
        for directory, directories, files in os.walk(root, followlinks=False):
            remaining_ms(deadline)
            reject_link(Path(directory))
            for name in directories:
                reject_link(Path(directory) / name)
            for name in sorted(files):
                source = Path(directory) / name
                reject_link(source)
                metadata = source.stat()
                if not stat.S_ISREG(metadata.st_mode):
                    raise ValueError(f"Non-regular source fixture: {source}")
                total_bytes += metadata.st_size
                if len(output) >= 512 or total_bytes > 128 * 1024 * 1024:
                    raise ValueError("Only small QA fixtures are allowed (512 files / 128 MiB)")
                output[str(source)] = {"sha256": sha256(source, deadline), "size": metadata.st_size, "mtimeNs": metadata.st_mtime_ns}
    return output


def remaining_ms(deadline, cap=15000):
    remaining = int((deadline - time.monotonic()) * 1000)
    if remaining <= 0:
        raise TimeoutError("Library progress UI verification deadline exceeded")
    return min(remaining, cap)


def sha256(path, deadline):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(1024 * 1024):
            remaining_ms(deadline)
            digest.update(chunk)
    return digest.hexdigest()


def prepare_inputs(arguments, deadline):
    portable = owned_path(arguments.portable, PROJECT / "portable-candidates")
    profile = owned_path(arguments.profile, PROJECT / ".cache")
    executable = owned_path(portable / "SFX Desk Personal.exe", portable, directory=False)
    worker = owned_path(portable / "resources/worker/sfx-worker.exe", portable, directory=False)
    models = owned_path(portable / "resources/models", portable)
    database = owned_path(profile / "app.sqlite3", profile, directory=False)
    if database.stat().st_nlink != 1:
        raise ValueError("QA database must not be hard-linked to another profile")
    journal = database.with_name(database.name + "-wal")
    if journal.exists() and journal.stat().st_size:
        raise ValueError("Stop the parent fixture worker and checkpoint the QA profile before running UI verification")
    with sqlite3.connect(database.as_uri() + "?mode=ro&immutable=1", uri=True) as connection:
        connection.row_factory = sqlite3.Row
        libraries = [dict(row) for row in connection.execute("SELECT id,name,root_path FROM libraries LIMIT 21")]
        files = [dict(row) for row in connection.execute("SELECT id,library_id,path,file_name,extension FROM audio_files ORDER BY id LIMIT 2001")]
    if not libraries or len(libraries) > 20 or not files or len(files) > 2000:
        raise ValueError("An existing small tagged QA profile is required; no empty/large-profile fallback")
    roots = {library["id"]: owned_path(library["root_path"], PROJECT / ".cache") for library in libraries}
    for root in roots.values():
        if profile.is_relative_to(root):
            raise ValueError("A fixture library must not include the QA database or report directory")
    for record in files:
        owned_path(record["path"], roots[record["library_id"]], directory=False)
    library = choose_library(libraries, arguments.library_id)
    if getattr(arguments, "library_workspaces", False) or getattr(arguments, "empty_history", False) or getattr(arguments, "player_controls", False):
        check_fixture(files, library["id"])
    previewable = [record for record in files if record["library_id"] == library["id"] and record["extension"].lower().lstrip(".") in {"wav", "bwf", "flac", "aif", "aiff"}]
    if not previewable:
        raise ValueError("The chosen QA library needs an existing waveform-capable source fixture")
    source_before = source_hashes(list(roots.values()), deadline)
    if getattr(arguments, "library_workspaces", False) or getattr(arguments, "empty_history", False) or getattr(arguments, "player_controls", False):
        check_source_fixture(files, source_before)
    rust = (PROJECT / "desktop/src-tauri/src/portable.rs").read_text(encoding="utf-8")
    state = (PROJECT / "desktop/src-tauri/src/state.rs").read_text(encoding="utf-8")
    if 'var_os("SFX_DESK_DATA_ROOT")' not in state or "Some(_) => None" not in rust or "let data_root = explicit_data_root" not in rust:
        raise ValueError("Rust data-root precedence changed; review the launcher before running")
    return {"portable": portable, "profile": profile, "executable": executable, "worker": worker,
            "models": models, "library": library, "source": previewable[0], "roots": list(roots.values()),
            "sourceBefore": source_before, "libraries": libraries, "files": files,
            "workspacePrefix": "UI-QA-workspaces-" + uuid.uuid4().hex}


PLAYER_AUDIO_INSTRUMENT = r"""() => {
  if (typeof AudioContext !== 'function' || typeof AudioNode !== 'function' || typeof GainNode !== 'function'
      || typeof AudioContext.prototype.createMediaElementSource !== 'function') {
    return {ready: false, error: 'Native WebAudio interception APIs unavailable; no media may be unmuted'};
  }
  const connect = AudioNode.prototype.connect, disconnect = AudioNode.prototype.disconnect;
  const createSource = AudioContext.prototype.createMediaElementSource;
  const sources = new WeakMap(), edges = new WeakMap(), routes = new WeakMap(), armed = new Set(), wrappedGains = new WeakSet();
  const fail = message => { throw new Error(`Silent player QA: ${message}`); };
  const state = {ready: true, route: 'MediaElementSource -> production GainNode -> analyser -> muteGain(0) -> output analyser -> destination'};
  const routeFor = media => {
    const source = sources.get(media);
    const targets = source && edges.get(source);
    if (!targets || targets.size !== 1) return null;
    const route = routes.get([...targets][0]);
    return route?.active && route.upstream instanceof GainNode ? route : null;
  };
  const safe = (media, route) => !!route && route.active && route.mute.gain.value === 0
    && route.upstream.context.state === 'running' && routeFor(media) === route;
  AudioContext.prototype.createMediaElementSource = function(media) {
    const source = createSource.call(this, media);
    sources.set(media, source);
    media.addEventListener('pause', () => {
      const route = routeFor(media);
      if (route?.pauseMarker !== null && route?.pauseMarker !== undefined) {
        route.pauseEvents.push({contextTime: this.currentTime, gain: route.upstream.gain.value});
      }
    });
    media.addEventListener('playing', () => {
      const route = routeFor(media);
      if (route) route.playingObserved = true;
    });
    return source;
  };
  AudioNode.prototype.connect = function(target, ...ports) {
    if (target === this.context.destination) {
      let route = routes.get(this);
      if (!route?.active) {
        const tap = this.context.createAnalyser(), mute = this.context.createGain(), output = this.context.createAnalyser();
        tap.fftSize = output.fftSize = 256;
        mute.gain.value = 0;
        if (mute.gain.value !== 0 || typeof tap.getFloatTimeDomainData !== 'function'
            || typeof output.getFloatTimeDomainData !== 'function') fail('cannot establish zero output path');
        connect.call(tap, mute); connect.call(mute, output); connect.call(output, target);
        route = {upstream: this, tap, mute, output, active: true, calls: [], pauseMarker: null, pauseEvents: []};
        routes.set(this, route);
        if (this instanceof GainNode && !wrappedGains.has(this)) {
          wrappedGains.add(this);
          for (const method of ['cancelScheduledValues', 'setValueAtTime', 'linearRampToValueAtTime']) {
            const original = this.gain[method];
            if (typeof original !== 'function') fail(`unsupported gain automation: ${method}`);
            Object.defineProperty(this.gain, method, {configurable: true, value: (...args) => {
              const active = routes.get(this);
              if (active.calls.length >= 2000) fail('gain observation budget exceeded');
              const call = {method, args, at: this.context.currentTime};
              if (method === 'setValueAtTime') active.automationStart = args[1];
              if (method === 'linearRampToValueAtTime' && active.automationStart !== undefined) call.startTime = active.automationStart;
              active.calls.push(call);
              return original.apply(this.gain, args);
            }});
          }
        }
      }
      connect.call(this, route.tap, ...ports);
      return target;
    }
    const result = connect.call(this, target, ...ports);
    if (!edges.has(this)) edges.set(this, new Set());
    edges.get(this).add(target);
    return result;
  };
  AudioNode.prototype.disconnect = function(...args) {
    const route = routes.get(this);
    const destinationDisconnect = route?.active && (args.length === 0 || typeof args[0] === 'number' || args[0] === this.context.destination);
    if (destinationDisconnect && args[0] === this.context.destination) args[0] = route.tap;
    const result = disconnect.apply(this, args);
    if (destinationDisconnect) {
      route.active = false;
      disconnect.call(route.tap); disconnect.call(route.mute); disconnect.call(route.output);
    }
    if (args.length === 0 || typeof args[0] === 'number') edges.delete(this);
    else edges.get(this)?.delete(args[0]);
    state.disarmAll();
    return result;
  };
  state.arm = media => {
    media.muted = true;
    const route = routeFor(media);
    if (!(media instanceof HTMLMediaElement) || !media.closest('.waveform-player')
        || !['音频预览', '选区音频预览'].includes(media.getAttribute('aria-label'))
        || media.crossOrigin !== 'anonymous' || media.paused || !safe(media, route) || !route.playingObserved) fail('refusing unverified media unmute');
    Object.assign(route, {peak: 0, outputPeak: 0, samples: 0, sampleStart: route.upstream.context.currentTime,
      sampleSpan: 0, unmutedDuringProbe: false, pauseMarker: null, pauseEvents: []});
    armed.add(media);
    media.muted = false;
    route.unmutedDuringProbe = !media.muted;
  };
  state.begin = media => {
    state.disarmAll(); media.muted = true;
    if (!media.paused) fail('probe must begin paused');
    const route = routeFor(media);
    if (route) { route.calls = []; route.pauseMarker = null; route.pauseEvents = []; route.automationStart = undefined; route.playingObserved = false; }
  };
  state.canArm = media => {
    const route = routeFor(media);
    return !!route?.playingObserved && !media.paused && safe(media, route);
  };
  state.sample = media => {
    const route = routeFor(media);
    if (!armed.has(media) || media.muted || !safe(media, route)) {
      const reason = {armed: armed.has(media), muted: media.muted, safe: safe(media, route)};
      state.disarmAll(); fail('probe lost safe route: ' + JSON.stringify(reason));
    }
    const peak = analyser => {
      const buffer = new Float32Array(analyser.fftSize);
      analyser.getFloatTimeDomainData(buffer);
      if (!buffer.every(Number.isFinite)) { state.disarmAll(); fail('invalid PCM'); }
      return buffer.reduce((maximum, value) => Math.max(maximum, Math.abs(value)), 0);
    };
    route.peak = Math.max(route.peak, peak(route.tap));
    route.outputPeak = Math.max(route.outputPeak, peak(route.output));
    route.samples++;
    route.sampleSpan = route.upstream.context.currentTime - route.sampleStart;
    if (route.outputPeak !== 0) { state.disarmAll(); fail('nonzero output after mute'); }
    return route.samples >= 2 && route.sampleSpan >= .01 && (media.volume === 0 || route.peak > 1e-7);
  };
  state.markPause = media => {
    const route = routeFor(media);
    if (!armed.has(media) || !safe(media, route)) fail('pause requires verified probe');
    route.pauseMarker = route.calls.length; route.pauseEvents = [];
  };
  state.snapshot = media => {
    const route = routeFor(media);
    if (!route) fail('missing production source/gain route');
    return {route: state.route, safe: safe(media, route), contextState: route.upstream.context.state,
      contextTime: route.upstream.context.currentTime, crossOrigin: media.crossOrigin, src: media.currentSrc || media.src,
      volume: media.volume, paused: media.paused, ended: media.ended, gain: route.upstream.gain.value,
      muteGain: route.mute.gain.value, peak: route.peak, outputPeak: route.outputPeak, samples: route.samples,
      sampleSpan: route.sampleSpan, unmutedDuringProbe: route.unmutedDuringProbe,
      calls: route.calls, pauseMarker: route.pauseMarker, pauseEvents: route.pauseEvents};
  };
  state.disarmAll = () => { for (const media of armed) media.muted = true; armed.clear(); };
  return state;
}"""


PREVIEW_VOLUME_KEY = "sfx-desk-preview-volume"
RESTORE_PREVIEW_VOLUME = r"""({key, original}) => {
  if (key !== 'sfx-desk-preview-volume' || original !== null && typeof original !== 'string') {
    throw new Error('Only the original synthetic-profile preview volume key may be restored');
  }
  if (original === null) localStorage.removeItem(key); else localStorage.setItem(key, original);
  if (localStorage.getItem(key) !== original) throw new Error('Preview volume restoration failed');
}"""
PREVIEW_VOLUME_SNAPSHOT = r"""() => ({
  slider: Number(document.querySelector('.waveform-player input[aria-label="音量"]').value),
  stored: localStorage.getItem('sfx-desk-preview-volume'),
  media: [...document.querySelectorAll('.waveform-player audio')].map(audio => ({
    label: audio.getAttribute('aria-label'), volume: audio.volume, muted: audio.muted, paused: audio.paused
  }))
})"""


INSTRUMENT = r"""({root, budget, resultWaveforms = false, libraryWorkspaces = false, playerControls = false, libraryId, workspacePrefix}) => {
  if (playerControls && !window.__playerAudioQA) throw new Error('Missing early silent-output instrumentation');
  const bridge = window.__TAURI_INTERNALS__;
  const original = window.fetch.bind(window);
  const normalize = value => String(value).replaceAll('\\', '/').replace(/\/+$/, '').toLowerCase();
  const state = {calls: [], starts: 0, startedId: null, terminal: null, held: null, violations: [], baseline: null,
    currentSearchIndex: null, pendingSearchIndex: null, qaReadTicket: null};
  state.workspaceGuard = (__WORKSPACE_GUARD__)({enabled: libraryWorkspaces, libraryId, prefix: workspacePrefix});
  state.checkSnapshotRead = (method, params) => {
    const keys = Object.keys(params), scopes = keys.filter(key => ['session_id', 'tree_node_id'].includes(key));
    if (!['search', 'search_result_facets'].includes(method) || scopes.length !== 1
      || typeof params[scopes[0]] !== 'string' || !params[scopes[0]]
      || keys.some(key => !['session_id', 'tree_node_id', ...(method === 'search' ? ['limit', 'offset'] : [])].includes(key))
      || method === 'search' && (!Number.isInteger(params.limit) || params.limit < 1 || params.limit > 3
        || !Number.isInteger(params.offset) || params.offset < 0 || params.offset > 2)) throw new Error('QA read must only hydrate the existing three-fixture snapshot');
  };
  if (resultWaveforms) {
    state.plays = [];
    state.visibleRows = () => [...document.querySelectorAll('.result-row')].filter(row => {
      const wave = row.querySelector('.result-waveform'), table = row.closest('.result-table');
      if (!wave || !table) return false;
      const bounds = wave.getBoundingClientRect(), clip = table.getBoundingClientRect();
      return bounds.width > 0 && bounds.height > 0 && bounds.right > Math.max(0, clip.left)
        && bounds.left < Math.min(innerWidth, clip.right) && bounds.bottom > Math.max(0, clip.top)
        && bounds.top < Math.min(innerHeight, clip.bottom);
    }).map(row => row.getAttribute('aria-label'));
  }
  const identities = new WeakMap(); let sequence = 0;
  const identity = element => { if (!identities.has(element)) identities.set(element, ++sequence); return identities.get(element); };
  state.snapshot = () => {
    const audio = document.querySelector('audio[aria-label="音频预览"]');
    if (!audio) throw new Error('Expected the owned fixture player');
    return {query: document.querySelector('[aria-label="搜索音效"]').value,
      filters: [...document.querySelectorAll('.search-panel select, .refinement-panel select, .refinement-panel input')]
        .map(control => [control.getAttribute('aria-label') || control.closest('label')?.textContent.trim(), control.value, control.type === 'checkbox' ? control.checked : null]),
      scope: document.querySelector('.search-scope')?.textContent,
      mode: document.querySelector('.mode-button--active')?.textContent,
      columns: [...document.querySelectorAll('.result-pane')].map(pane => ({node: identity(pane), name: pane.getAttribute('aria-label'),
        rows: [...pane.querySelectorAll('.result-row')].map(row => ({node: identity(row), name: row.getAttribute('aria-label'), selected: row.classList.contains('result-row--selected')})),
        checks: [...pane.querySelectorAll('input[type="checkbox"]')].map(input => [input.getAttribute('aria-label'), input.checked]),
        scroll: pane.querySelector('.result-table')?.scrollTop ?? 0})),
      player: document.querySelector('.player-copy strong')?.textContent,
      audio: {node: identity(audio), src: audio.currentSrc || audio.src, paused: audio.paused, time: audio.currentTime, volume: audio.volume, muted: audio.muted, rate: audio.playbackRate}};
  };
  const instrumentedFetch = async (input, options = {}, ...rest) => {
    const url = new URL(typeof input === 'string' ? input : input.url);
    if (url.hostname !== 'ipc.localhost' && url.protocol !== 'ipc:') return original(input, options, ...rest);
    const command = decodeURIComponent(url.pathname.replace(/^\//, ''));
    const args = typeof options.body === 'string' ? JSON.parse(options.body) : {};
    const method = command === 'worker_request' ? args.method : command;
    const entry = {method, params: command === 'worker_request' ? args.params ?? {} : args, at: performance.now(), settled: false};
    if (state.qaReadTicket && state.qaReadTicket.method === method
      && JSON.stringify(state.qaReadTicket.params) === JSON.stringify(entry.params)) {
      entry.qaRead = true; state.qaReadTicket.claimed = true; state.qaReadTicket = null;
    }
    if (method === 'search' && !entry.qaRead) state.pendingSearchIndex = state.calls.length;
    if (method === 'search_result_facets' && !entry.qaRead) entry.snapshotSearchIndex = state.currentSearchIndex;
    if (resultWaveforms && method === 'waveform_thumbnail') {
      entry.visibleRows = state.visibleRows();
      entry.scheduling = args.scheduling;
    }
    if (state.calls.length >= 2000) throw new Error('QA RPC budget exceeded');
    state.calls.push(entry);
    try {
      if (entry.qaRead) state.checkSnapshotRead(method, entry.params);
      state.workspaceGuard.before(method, entry.params);
    }
    catch (error) {
      entry.error = String(error); entry.settled = true; state.violations.push(entry); throw error;
    }
    if (method === 'start_scan') {
      if (normalize(entry.params.root) !== normalize(root) || state.starts !== 0) {
        state.violations.push(entry); throw new Error('Only one UI scan of the selected QA root is allowed');
      }
      state.starts++;
    }
    if (['scan_library', 'control_job', 'import_index', 'delete_library'].includes(method)) {
      state.violations.push(entry); throw new Error('Unexpected mutation blocked by isolated verifier');
    }
    try {
      const response = await original(input, options, ...rest);
      const result = response.headers.get('content-type')?.includes('application/json') ? await response.clone().json() : await response.clone().text();
      if (response.headers.get('Tauri-Response') !== 'ok') {
        entry.error = `Native RPC error: ${method}`;
        entry.settled = true;
        entry.finishedAt = performance.now();
        state.workspaceGuard.failed(method);
        return response;
      }
      if (method === 'preview' && entry.params.phase === 'region') entry.result = result;
      if (method === 'prepare_clip' && state.holdClipResponse) {
        entry.result = result;
        await new Promise(resolve => {
          const timer = setTimeout(resolve, budget);
          (state.clipReleases ??= []).push(() => { clearTimeout(timer); resolve(); });
        });
      }
      if (sessionStorage.getItem('sfx-qa-hold-startup') === '1' && method === 'search'
          && entry.params.query === '' && !entry.params.session_id && !entry.params.tree_node_id
          && !state.startupHeld) {
        state.startupHeld = {result, params: entry.params};
        await new Promise(resolve => {
          const timer = setTimeout(resolve, budget);
          state.releaseStartup = () => { clearTimeout(timer); resolve(); };
        });
      }
      if (['jobs', 'health', 'facets', 'start_scan'].includes(method)) entry.result = result;
      if (['list_workspaces', 'save_workspace', 'select_workspace', 'delete_workspace', 'search_result_facets', 'list_libraries', 'save_search_node', 'prepare_clip'].includes(method)) entry.result = result;
      if (method === 'search') entry.result = resultWaveforms || libraryWorkspaces ? result : {sessionId: result.sessionId, total: result.total};
      if (method === 'search' && !entry.qaRead && state.pendingSearchIndex === state.calls.indexOf(entry)) state.currentSearchIndex = state.pendingSearchIndex;
      state.workspaceGuard.after(method, entry.params, result);
      if (resultWaveforms && ['waveform_thumbnail', 'preview'].includes(method)) entry.result = result;
      if (method === 'start_scan') {
        state.startedId = result?.jobId;
        if (!state.startedId) throw new Error('start_scan did not identify its job');
      }
      if (method === 'jobs') {
        state.jobs = result;
        const job = result.find(job => job.id === state.startedId);
        if (job && ['completed', 'failed', 'paused', 'cancelled'].includes(job.state)) state.terminal = job;
      }
      if (method === 'facets' && Object.keys(entry.params).length === 0 && state.terminal && !state.held) {
        state.held = {result, at: performance.now()};
        await new Promise((resolve, reject) => {
          const timer = setTimeout(() => reject(new Error('QA facets gate timed out')), budget);
          state.release = () => { clearTimeout(timer); resolve(); };
        });
      }
      entry.settled = true; entry.finishedAt = performance.now(); return response;
    } catch (error) {
      state.workspaceGuard.failed(method);
      entry.error = String(error); entry.settled = true; throw error;
    }
  };
  window.fetch = instrumentedFetch;
  if (window.fetch !== instrumentedFetch) throw new Error('Could not install the owned QA fetch observer');
  document.addEventListener('play', event => {
    if (event.target instanceof HTMLMediaElement) {
      event.target.muted = true;
      if (resultWaveforms) state.plays.push({src: event.target.currentSrc || event.target.src, at: performance.now()});
    }
  }, true);
  window.__libraryProgressQA = state;
}""".replace("__WORKSPACE_GUARD__", WORKSPACE_GUARD)


GEOMETRY = r"""() => {
  const rectangle = element => {
    if (!element) return null;
    const bounds = element.getBoundingClientRect();
    let visible = bounds.width > 0 && bounds.height > 0, unclipped = true;
    for (let parent = element; parent; parent = parent.parentElement) {
      const style = getComputedStyle(parent);
      if (style.display === 'none' || style.visibility === 'hidden' || Number(style.opacity) === 0) visible = false;
      if (parent === element) continue;
      const clip = parent.getBoundingClientRect();
      if (['hidden', 'clip', 'auto', 'scroll'].includes(style.overflowX)
        && (bounds.left < clip.left - 1 || bounds.right > clip.right + 1)) unclipped = false;
      if (['hidden', 'clip', 'auto', 'scroll'].includes(style.overflowY)
        && (bounds.top < clip.top - 1 || bounds.bottom > clip.bottom + 1)) unclipped = false;
    }
    return {x: bounds.x, y: bounds.y, width: bounds.width, height: bounds.height, visible, unclipped};
  };
  const find = selector => rectangle(document.querySelector(selector));
  const main = document.querySelector('main.workspace');
  const history = document.querySelector('.search-history');
  const historyScroll = history?.querySelector('.search-history__scroll');
  const selectMetrics = element => {
    const style = getComputedStyle(element);
    return {...rectangle(element), label: element.getAttribute('aria-label'),
      paddingTop: parseFloat(style.paddingTop), paddingBottom: parseFloat(style.paddingBottom),
      borderTop: parseFloat(style.borderTopWidth), borderBottom: parseFloat(style.borderBottomWidth),
      lineHeight: style.lineHeight === 'normal' ? parseFloat(style.fontSize) * 1.2 : parseFloat(style.lineHeight), fontSize: parseFloat(style.fontSize)};
  };
  const textFits = element => {
    const range = document.createRange(); range.selectNodeContents(element);
    const bounds = element.getBoundingClientRect(), text = range.getBoundingClientRect();
    return element.scrollWidth <= element.clientWidth + 1 && text.width <= element.clientWidth + 1
      && text.top >= bounds.top - 1 && text.bottom <= bounds.bottom + 1;
  };
  const controls = ['结果内搜索', '结果排序', '素材库筛选', 'UCS 分类筛选', '标签筛选', '播放列表筛选', '格式筛选', '声道筛选', '最短时长', '最长时长', '在当前全部结果内搜索']
    .map(label => [label, document.querySelector(`.refinement-panel [aria-label="${label}"]`)]);
  for (const label of ['仅收藏']) {
    controls.push([label, [...document.querySelectorAll('.refinement-panel label')].find(element => element.textContent.trim() === label)?.querySelector('input')]);
  }
  return {viewport: {width: innerWidth, height: innerHeight}, scrollWidth: document.documentElement.scrollWidth,
    scrollHeight: document.documentElement.scrollHeight, pageScroll: {x: scrollX, y: scrollY},
    footer: find('.index-status-footer'), player: find('.player-bar'), results: find('.results-panel'),
    mainHidden: main?.hidden === true, mainVisible: !!rectangle(main)?.visible,
    management: [...document.querySelectorAll('.management-page')].filter(element => rectangle(element).visible)
      .map(element => ({...rectangle(element), name: element.getAttribute('aria-label'), overflowY: getComputedStyle(element).overflowY})),
    progressDialogs: document.querySelectorAll('[role="dialog"][aria-label="后台索引任务"]').length,
    visibleProgressPanels: [...document.querySelectorAll('.index-progress__panel')].filter(element => rectangle(element).visible).length,
    originalImportPanels: document.querySelectorAll('.migration-card, .library-import-page').length,
    regions: Object.fromEntries(Object.entries({resource: '.resource-column', results: '.results-panel', detail: '.detail-panel', player: '.player-bar'})
      .map(([name, selector]) => [name, find(selector)])),
    history: {...rectangle(history), frame: find('.resource-history'), scroll: rectangle(historyScroll),
      permanent: history?.tagName === 'SECTION' && !history.closest('details, [role="dialog"]') && !history.querySelector(':scope > summary'),
      compact: !!history?.querySelector('.persistent-search-tree--compact'), overflowY: historyScroll ? getComputedStyle(historyScroll).overflowY : null,
      operationDisclosures: [...(history?.querySelectorAll('summary, button') ?? [])].filter(element => element.textContent.trim() === '操作').length,
      rows: [...(history?.querySelectorAll('li[data-node-id]') ?? [])].map(item => {
        const row = item.querySelector(':scope > .persistent-search-tree__row');
        const bounds = row.getBoundingClientRect(), children = item.querySelector(':scope > ul');
        const status = item.querySelector(':scope > .search-tree-meta [role="status"], :scope > .persistent-search-tree__row [role="status"]');
        const error = item.querySelector(':scope > .error-banner');
        return {...rectangle(row), id: item.dataset.nodeId, selected: item.getAttribute('aria-selected') === 'true',
          hovered: row.matches(':hover'), focusWithin: row.contains(document.activeElement),
          toolsHovered: !!row.querySelector('.search-tree-tools:hover'), actionHovered: !!row.querySelector('.search-tree-actions:hover'),
          actionFocusWithin: !!row.querySelector('.search-tree-actions')?.contains(document.activeElement), editing: item.dataset.editing === 'true',
          persistence: item.dataset.persistence, exceptional: !!item.querySelector(':scope > .search-tree-meta, :scope > .search-tree-editor, :scope > .error-banner'),
          itemHeight: (children ? children.getBoundingClientRect().top : item.getBoundingClientRect().bottom) - bounds.top,
          mode: {...rectangle(row.querySelector('.search-tree-mode')), text: row.querySelector('.search-tree-mode')?.textContent},
          title: {...rectangle(row.querySelector('.search-tree-title')), text: row.querySelector('.search-tree-title')?.textContent},
          count: {...rectangle(row.querySelector('.search-tree-count')), text: row.querySelector('.search-tree-count')?.textContent},
          statusVisible: !!rectangle(status)?.visible, statusText: status?.textContent,
          retry: rectangle(item.querySelector(':scope > .search-tree-meta button')), error: rectangle(error)};
      }),
      actions: [...(history?.querySelectorAll('.search-tree-actions') ?? [])].map(group => {
        const bounds = group.getBoundingClientRect(), clip = historyScroll.getBoundingClientRect();
        const item = group.closest('li[data-node-id]'), row = group.closest('.persistent-search-tree__row');
        return {...rectangle(group), id: item.dataset.nodeId, disclosure: !!group.closest('details'),
          fullyInScroll: bounds.top >= clip.top && bounds.bottom <= clip.bottom,
          revealExpected: !!row.querySelector('.search-tree-tools:hover') || group.matches(':hover') || group.contains(document.activeElement) || item.dataset.editing === 'true',
          scrollWidth: group.scrollWidth, clientWidth: group.clientWidth, scrollLeft: group.scrollLeft,
          buttons: [...group.querySelectorAll('button')].map(element => ({...rectangle(element), text: element.textContent.trim(),
            textFits: textFits(element.querySelector(':scope > [aria-hidden="true"]') ?? element),
            action: element.dataset.historyAction, ariaLabel: element.getAttribute('aria-label'),
            focused: document.activeElement === element, disabled: element.disabled, tabIndex: element.tabIndex}))};
      })},
    selects: [...document.querySelectorAll('.refinement-panel select')].map(selectMetrics),
    workspaceSelector: document.querySelector('select[aria-label="搜索工作区"]') ? selectMetrics(document.querySelector('select[aria-label="搜索工作区"]')) : null,
    workspaceManagerButton: find('button[aria-label="管理工作区"]'),
    categoryBars: [...document.querySelectorAll('.result-categories')].map(element => ({...rectangle(element),
      overflowX: getComputedStyle(element).overflowX, busy: element.getAttribute('aria-busy') !== 'false',
      textFits: textFits(element.querySelector(':scope > span')),
      chips: [...element.querySelectorAll('button')].map(button => ({...rectangle(button), text: button.textContent,
        textFits: textFits(button), disclosure: !!button.closest('details')}))})),
    controls: controls.map(([label, element]) => ({...rectangle(element), label, disclosure: !element || !!element.closest('details')})),
    tables: [...document.querySelectorAll('.result-table')].map(element => ({...rectangle(element),
      clientHeight: element.clientHeight, scrollHeight: element.scrollHeight, clientWidth: element.clientWidth, scrollWidth: element.scrollWidth,
      top: element.scrollTop, left: element.scrollLeft, overflowX: getComputedStyle(element).overflowX, overflowY: getComputedStyle(element).overflowY})),
    summaryCounts: [...document.querySelectorAll('.index-status-footer .index-progress__summary .index-progress__stage-count')]
      .map(element => ({...rectangle(element), label: element.getAttribute('aria-label'), text: element.textContent,
        whiteSpace: getComputedStyle(element).whiteSpace, textFits: element.scrollWidth <= element.clientWidth + 1}))};
}"""


RESULT_GEOMETRY = r"""() => {
  const rectangle = element => {
    if (!element) throw new Error('Missing compact result layout element');
    const {x, y, width, height} = element.getBoundingClientRect(); return {x, y, width, height};
  };
  const table = document.querySelector('.result-table');
  const visible = window.__libraryProgressQA.visibleRows();
  return {viewport: {width: innerWidth, height: innerHeight}, scrollWidth: document.documentElement.scrollWidth,
    scrollHeight: document.documentElement.scrollHeight,
    regions: Object.fromEntries(Object.entries({resource: '.resource-column', results: '.results-panel',
      detail: '.detail-panel', player: '.player-bar'}).map(([name, selector]) => [name, rectangle(document.querySelector(selector))])),
    table: {clientWidth: table.clientWidth, scrollWidth: table.scrollWidth},
    headers: [...table.querySelectorAll('.result-table__header > span')].map(element => ({...rectangle(element), text: element.textContent})),
    rows: [...table.querySelectorAll('.result-row')].map(row => ({name: row.querySelector('.result-row__name strong')?.textContent,
      visible: visible.includes(row.getAttribute('aria-label')), state: row.querySelector('.result-waveform')?.dataset.state,
      path: row.querySelector('.result-waveform[data-state="ready"] svg path')?.getAttribute('d'),
      category: row.querySelector('.result-row__category')?.textContent, score: row.querySelector('.result-match')?.textContent,
      cells: [...row.children].map(rectangle)}))};
}"""


def check_thumbnail_path(peaks, path):
    assert isinstance(peaks, list) and 1 <= len(peaks) <= 96, "Native thumbnail peak count is invalid"
    assert all(type(peak) in (int, float) and math.isfinite(peak) and peak >= 0 for peak in peaks), "Invalid native peaks"
    segment = r"M([0-9]+(?:\.[0-9]+)?),([0-9]+(?:\.[0-9]+)?)V([0-9]+(?:\.[0-9]+)?)"
    assert isinstance(path, str) and re.fullmatch(f"(?:{segment})+", path), "Missing or unexpected thumbnail SVG path"
    coordinates = re.findall(segment, path)
    assert len(coordinates) == len(peaks), "SVG did not render the native peak count"
    maximum = max(peaks) or 1
    for index, (peak, actual) in enumerate(zip(peaks, coordinates)):
        height = peak / maximum * 10
        expected = ((index + .5) * 96 / len(peaks), 12 - height, 12 + height)
        assert all(abs(float(value) - target) <= .011 for value, target in zip(actual, expected)), "SVG differs from native peaks"


def check_thumbnail_rpc(call, record):
    assert call.get("method") == "waveform_thumbnail" and call.get("settled") and not call.get("error"), "Missing successful native thumbnail RPC"
    assert call.get("params") == {"file_id": record["id"]}, "Thumbnail requested a different source"
    assert "选择 " + record["fileName"] in call.get("visibleRows", []), "Thumbnail eagerly requested an offscreen source"
    scheduling = call.get("scheduling") or {}
    assert scheduling.get("scope") == "thumbnail" and scheduling.get("owner"), "Thumbnail did not use its owned native scope"
    assert type(scheduling.get("generation")) is int and scheduling["generation"] > 0
    result = call.get("result") or {}
    assert result.get("fileId") == record["id"] and re.fullmatch("[a-f0-9]{64}", result.get("sourceIdentity", "")), "Native thumbnail source identity mismatch"
    assert type(result.get("duration")) in (int, float) and math.isfinite(result["duration"]) and result["duration"] > 0
    assert all(type(result.get(field)) is int and result[field] > 0 for field in ("sampleRate", "channels"))
    return result


def check_result_columns(layout):
    viewport = layout["viewport"]
    assert layout["scrollWidth"] <= viewport["width"] + 1, "Compact results caused page-level horizontal overflow"
    assert layout["scrollHeight"] <= viewport["height"] + 1, "Compact results caused page-level vertical overflow"
    regions = layout["regions"]
    for name, bounds in regions.items():
        assert bounds["width"] > 0 and bounds["height"] > 0, f"Missing workbench region: {name}"
        assert bounds["x"] >= -1 and bounds["y"] >= -1
        assert bounds["x"] + bounds["width"] <= viewport["width"] + 1
        assert bounds["y"] + bounds["height"] <= viewport["height"] + 1
    assert regions["resource"]["x"] + regions["resource"]["width"] <= regions["results"]["x"] + 1
    assert regions["results"]["x"] + regions["results"]["width"] <= regions["detail"]["x"] + 1
    assert all(bounds["y"] + bounds["height"] <= regions["player"]["y"] + 1
               for name, bounds in regions.items() if name != "player"), "Player overlaps a workbench region"
    assert len(layout["headers"]) == 7 and len(layout["rows"]) == 3
    for row in layout["rows"]:
        assert row["visible"], "All three fixture thumbnails must be visible"
        assert len(row["cells"]) == 7
        for index, (header, cell) in enumerate(zip(layout["headers"], row["cells"])):
            assert abs(header["x"] - cell["x"]) <= 1.5, f"Header/cell column {index} is misaligned"
            assert 0 < cell["width"] <= header["width"] + 1.5, f"Cell exceeds column {index}"


def verify_path_browse(page, inputs, qa, deadline):
    from playwright.sync_api import expect

    names = page.locator("button.result-row").evaluate_all("rows => rows.map(row => row.getAttribute('aria-label')).sort()")
    assert len(names) == 3, "Path browsing QA requires all three owned fixture results"
    evidence = []
    for tab in ("路径", "音效库", "全部资源"):
        expect(page.locator(".workbench-advanced")).to_have_count(0)
        filters = page.get_by_role("region", name="标签与技术筛选", exact=True)
        expect(filters).to_be_visible()
        assert filters.evaluate("element => element.tagName === 'SECTION' && !element.closest('details')")
        before_draft = page.evaluate("window.__libraryProgressQA.calls.length")
        page.get_by_label("UCS 分类筛选", exact=True).select_option(index=1)
        page.get_by_label("仅收藏", exact=True).check()
        page.get_by_label("在当前全部结果内搜索", exact=True).check()
        page.get_by_label("格式筛选", exact=True).select_option("mp3")
        page.get_by_label("最短时长", exact=True).fill("99")
        page.get_by_role("searchbox", name="搜索音效", exact=True).fill("stale-query-not-a-fixture")
        assert not page.evaluate("marker => window.__libraryProgressQA.calls.slice(marker).some(call => call.method === 'search')", before_draft), "Draft filter preparation unexpectedly searched"
        marker = page.evaluate("window.__libraryProgressQA.calls.length")
        if tab == "全部资源":
            page.get_by_role("button", name=tab, exact=True).click()
        else:
            page.get_by_role("tab", name=tab, exact=True).click()
            if tab == "路径":
                page.get_by_role("button", name="选择目录 " + inputs["library"]["name"], exact=True).click()
            else:
                page.locator("#resource-panel .resource-choice").filter(has=page.get_by_text(inputs["library"]["name"], exact=True)).click()
        page.wait_for_function("marker => window.__libraryProgressQA.calls.slice(marker).some(call => call.method === 'search' && call.settled)", arg=marker, timeout=remaining_ms(deadline))
        call = page.evaluate("marker => window.__libraryProgressQA.calls.slice(marker).find(call => call.method === 'search')", marker)
        assert not call.get("error"), call
        params = call["params"]
        assert params.get("query") == "", "Directory/library navigation retained the previous query"
        expected = {"libraryId": inputs["library"]["id"]}
        if tab == "路径":
            expected["pathPrefix"] = inputs["library"]["root_path"]
        if tab == "全部资源":
            expected = {"libraryId": "", "ucs": "", "playlistId": "", "favorite": False, "tag": ""}
        assert params["filters"] == expected, "Navigation intersected an old category/technical filter"
        assert not any(key in params for key in ("within_session", "within_tree_node_id", "tree_node_id", "session_id")), "Navigation reused a parent or stale snapshot"
        assert call["result"]["total"] == 3, "Browsing must return every owned fixture"
        expect(page.locator("button.result-row")).to_have_count(3, timeout=remaining_ms(deadline))
        assert page.locator("button.result-row").evaluate_all("rows => rows.map(row => row.getAttribute('aria-label')).sort()") == names
        assert page.get_by_label("UCS 分类筛选", exact=True).input_value() == ""
        assert page.get_by_label("格式筛选", exact=True).input_value() == ""
        assert page.get_by_label("最短时长", exact=True).input_value() == ""
        expect(page.get_by_label("仅收藏", exact=True)).not_to_be_checked()
        expect(page.get_by_label("在当前全部结果内搜索", exact=True)).not_to_be_checked()
        evidence.append({"tab": tab, "request": params, "total": call["result"]["total"]})
        page.screenshot(path=str(qa / f"10-path-browse-{len(evidence)}.png"), timeout=remaining_ms(deadline))
    page.get_by_role("tab", name="分类", exact=True).click()
    return evidence


def verify_result_waveforms(page, inputs, qa, deadline, submitted_query):
    from playwright.sync_api import expect

    search = page.evaluate("""query => [...window.__libraryProgressQA.calls].reverse().find(call =>
      call.method === 'search' && call.params.query === query && call.settled && !call.error)?.result""", submitted_query)
    records = search.get("results", []) if isinstance(search, dict) else []
    assert len(records) == search.get("total") == 3, "--result-waveforms requires exactly three matching owned fixtures"
    assert len({record["id"] for record in records}) == len({record["fileName"] for record in records}) == 3
    for record in records:
        assert record["libraryId"] == inputs["library"]["id"], "Result is outside the selected QA library"
        owned_path(record["path"], Path(inputs["library"]["root_path"]), directory=False)
    facets = page.evaluate("""async timeout => {
      let timer;
      try { return await Promise.race([
        window.__TAURI_INTERNALS__.invoke('worker_request', {method:'facets', params:{}}),
        new Promise((_, reject) => { timer = setTimeout(() => reject(new Error('Native facets deadline exceeded')), timeout); })
      ]); } finally { clearTimeout(timer); }
    }""", remaining_ms(deadline))
    categories = {category["catid"]: category for category in facets["categories"]}
    original_viewport = page.evaluate("() => ({width: innerWidth, height: innerHeight})")
    evidence = {"search": search, "facets": facets, "layouts": [], "offscreenCoverage": "Three visible fixtures only; cancellation and larger offscreen sets remain frontend-test coverage"}
    try:
        for width, height in VIEWPORTS:
            page.set_viewport_size({"width": width, "height": height})
            page.wait_for_function("""() => document.querySelectorAll('.result-row').length === 3
              && document.querySelectorAll('.result-row .result-waveform[data-state="ready"] svg path').length === 3""",
                polling=100, timeout=remaining_ms(deadline, 60000))
            layout = page.evaluate(RESULT_GEOMETRY)
            page.screenshot(path=str(qa / f"08-result-waveforms-{width}x{height}.png"), timeout=remaining_ms(deadline))
            check_result_columns(layout)
            assert [header["text"] for header in layout["headers"]] == ["波形", "名称", "分类", "时长", "匹配", "采样率", "声道"]
            assert [row["name"] for row in layout["rows"]] == [record["fileName"] for record in records]
            calls = page.evaluate("() => window.__libraryProgressQA.calls.filter(call => call.method === 'waveform_thumbnail')")
            assert len(calls) >= 3, "Missing genuine frontend thumbnail RPCs; startup must be observed, not replaced with forced QA requests"
            assert {call["params"].get("file_id") for call in calls} == {record["id"] for record in records}
            for call in calls:
                record = next(record for record in records if record["id"] == call["params"]["file_id"])
                assert "选择 " + record["fileName"] in call.get("visibleRows", []), "Thumbnail eagerly requested an offscreen source"
            for row, record in zip(layout["rows"], records):
                successful = [call for call in calls if call["params"].get("file_id") == record["id"] and call["settled"] and not call.get("error")]
                assert successful, f"No successful native thumbnail RPC for {record['fileName']}"
                call = successful[-1]
                thumbnail = check_thumbnail_rpc(call, record)
                check_thumbnail_path(thumbnail["peaks"], row["path"])
                category = categories.get(record.get("ucsCatid"))
                assert category, "Fixture category must be present in the real facets response"
                labels = [category.get(field + "Zh") if (category.get(field + "Zh") or "").strip()
                          else category.get(field, "") for field in ("category", "subcategory")]
                expected_category = " › ".join(label for label in labels if label)
                assert row["category"] == expected_category, "Row category does not match translated native facets"
                score = record.get("semanticScore")
                if type(score) in (int, float) and math.isfinite(score):
                    assert re.fullmatch(r"-?\d+\.\d{2}", row["score"]) and abs(float(row["score"]) - score) <= .0051
                else:
                    assert row["score"] == "—", "Keyword-only result fabricated a semantic match score"
            assert any(re.search(r"[\u3400-\u9fff]", row["category"]) for row in layout["rows"]), "No translated Chinese fixture category was verified"
            evidence["layouts"].append(layout)
            evidence["thumbnailCalls"] = calls
        target = records[0]
        row = page.get_by_role("button", name="选择 " + target["fileName"], exact=True)
        marker = page.evaluate("() => ({at: performance.now(), calls: window.__libraryProgressQA.calls.length})")
        row.locator('.result-waveform[data-state="ready"]').click(timeout=remaining_ms(deadline))
        expect(row).to_have_attribute("aria-pressed", "true", timeout=remaining_ms(deadline))
        page.wait_for_function("""({id, marker}) => {
          const state = window.__libraryProgressQA, audio = document.querySelector('audio[aria-label="音频预览"]');
          return state.calls.slice(marker.calls).some(call => call.method === 'preview' && call.params.file_id === id
            && call.settled && !call.error && call.result?.fileId === id && call.result.path)
            && audio?.readyState >= 3 && state.plays.some(play => play.at >= marker.at && play.src === (audio.currentSrc || audio.src));
        }""", arg={"id": target["id"], "marker": marker}, polling=50, timeout=remaining_ms(deadline, 60000))
        expect(page.locator(".player-copy strong")).to_have_text(target["fileName"])
        page.locator('audio[aria-label="音频预览"]').evaluate("audio => { audio.muted = true; audio.pause(); }")
        detail = page.locator(".detail-panel")
        actions = detail.locator(".detail-actions")
        expect(actions).to_be_visible()
        assert detail.evaluate("""panel => {
          const actions = panel.querySelector('.detail-actions'), metadata = panel.querySelector('.detail-list');
          return !!(actions.compareDocumentPosition(metadata) & Node.DOCUMENT_POSITION_FOLLOWING)
            && actions.getBoundingClientRect().bottom <= metadata.getBoundingClientRect().top + 1;
        }"""), "Detail actions must precede metadata"
        location = detail.locator(".detail-location")
        expect(location).to_be_visible()
        assert location.evaluate("element => element.tagName === 'SECTION' && !element.closest('details')"), "File location must be a permanent section"
        expect(location.locator("summary")).to_have_count(0)
        expect(location.locator("dd")).to_have_count(2)
        expect(location.locator("dd").nth(0)).to_have_text(inputs["library"]["name"])
        assert location.locator("dd").nth(1).text_content() == target["path"], "File location changed the exact native source path"
        expect(location.locator("dd").nth(1)).to_be_visible()
        evidence["detail"] = {"actionsBeforeMetadata": True, "locationAlwaysVisible": True,
                              "library": location.locator("dd").nth(0).inner_text(), "exactPath": location.locator("dd").nth(1).inner_text()}
        page.screenshot(path=str(qa / "09-result-waveform-audition-location.png"), timeout=remaining_ms(deadline))
        evidence["audition"] = page.evaluate("""marker => ({plays: window.__libraryProgressQA.plays.filter(play => play.at >= marker.at),
          calls: window.__libraryProgressQA.calls.slice(marker.calls).filter(call => call.method === 'preview')})""", marker)
        return evidence
    finally:
        page.set_viewport_size(original_viewport)


class OwnedApp:
    def __init__(self, inputs, environment, log, deadline):
        import ctypes
        from ctypes import wintypes
        import psutil

        self.ctypes, self.wintypes, self.psutil = ctypes, wintypes, psutil
        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self.user = ctypes.WinDLL("user32", use_last_error=True)
        self.stopped = threading.Event()
        self.timed_out = False
        self.hidden_windows = set()
        self.monitor_error = None

        class BasicLimits(ctypes.Structure):
            _fields_ = [("process_time", ctypes.c_int64), ("job_time", ctypes.c_int64),
                        ("flags", wintypes.DWORD), ("minimum", ctypes.c_size_t), ("maximum", ctypes.c_size_t),
                        ("active", wintypes.DWORD), ("affinity", ctypes.c_size_t),
                        ("priority", wintypes.DWORD), ("scheduling", wintypes.DWORD)]

        class ExtendedLimits(ctypes.Structure):
            _fields_ = [("basic", BasicLimits), ("io", ctypes.c_uint64 * 6),
                        ("process_memory", ctypes.c_size_t), ("job_memory", ctypes.c_size_t),
                        ("peak_process", ctypes.c_size_t), ("peak_job", ctypes.c_size_t)]

        declarations = {
            "CreateJobObjectW": ([ctypes.c_void_p, wintypes.LPCWSTR], wintypes.HANDLE),
            "SetInformationJobObject": ([wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD], wintypes.BOOL),
            "AssignProcessToJobObject": ([wintypes.HANDLE, wintypes.HANDLE], wintypes.BOOL),
            "TerminateJobObject": ([wintypes.HANDLE, wintypes.UINT], wintypes.BOOL),
            "CloseHandle": ([wintypes.HANDLE], wintypes.BOOL),
            "OpenThread": ([wintypes.DWORD, wintypes.BOOL, wintypes.DWORD], wintypes.HANDLE),
            "ResumeThread": ([wintypes.HANDLE], wintypes.DWORD),
            "OpenProcess": ([wintypes.DWORD, wintypes.BOOL, wintypes.DWORD], wintypes.HANDLE),
            "IsProcessInJob": ([wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.BOOL)], wintypes.BOOL),
        }
        for name, (parameters, result) in declarations.items():
            function = getattr(self.kernel, name)
            function.argtypes, function.restype = parameters, result
        self.job = self.kernel.CreateJobObjectW(None, None)
        if not self.job:
            raise ctypes.WinError(ctypes.get_last_error())
        limits = ExtendedLimits()
        limits.basic.flags = 0x2000
        self.process = None
        try:
            if not self.kernel.SetInformationJobObject(self.job, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
                raise ctypes.WinError(ctypes.get_last_error())
            startup = subprocess.STARTUPINFO()
            startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startup.wShowWindow = 0
            self.started_at = time.monotonic()
            self.process = subprocess.Popen([str(inputs["executable"])], cwd=inputs["portable"], env=environment,
                stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, startupinfo=startup,
                creationflags=subprocess.CREATE_NO_WINDOW | 0x00000004)
            if not self.kernel.AssignProcessToJobObject(self.job, int(self.process._handle)):
                raise ctypes.WinError(ctypes.get_last_error())
            self.root = psutil.Process(self.process.pid)
            self.thread = threading.Thread(target=self.watch, args=(deadline,), daemon=True)
            self.thread.start()
            threads = self.root.threads()
            if not threads:
                raise RuntimeError("Owned suspended app has no launch thread")
            for thread in threads:
                handle = self.kernel.OpenThread(2, False, thread.id)
                if not handle:
                    raise ctypes.WinError(ctypes.get_last_error())
                try:
                    if self.kernel.ResumeThread(handle) == 0xFFFFFFFF:
                        raise ctypes.WinError(ctypes.get_last_error())
                finally:
                    self.kernel.CloseHandle(handle)
        except BaseException:
            self.stopped.set()
            if hasattr(self, "thread"):
                self.thread.join(timeout=2)
            if self.process is not None and self.process.poll() is None:
                self.process.kill()
                self.process.wait(timeout=5)
            self.kernel.CloseHandle(self.job)
            raise

    def windows(self, close=False):
        ctypes, wintypes = self.ctypes, self.wintypes
        callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        self.user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        self.user.ShowWindowAsync.argtypes = [wintypes.HWND, ctypes.c_int]
        self.user.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        self.user.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]

        @callback_type
        def visit(window, _parameter):
            identifier = wintypes.DWORD()
            self.user.GetWindowThreadProcessId(window, ctypes.byref(identifier))
            if self.process.poll() is None and identifier.value == self.process.pid:
                self.hidden_windows.add(int(window))
                if close:
                    self.user.PostMessageW(window, 0x0010, 0, 0)
                else:
                    self.user.ShowWindowAsync(window, 0)
            return True

        self.user.EnumWindows(visit, 0)

    def watch(self, deadline):
        try:
            while not self.stopped.wait(.1):
                if time.monotonic() >= deadline:
                    self.timed_out = True
                    self.kernel.TerminateJobObject(self.job, 124)
                    return
                if self.process.poll() is None:
                    self.windows()
        except Exception as error:
            self.monitor_error = str(error)
            self.kernel.TerminateJobObject(self.job, 125)

    def contains_pid(self, identifier):
        process = self.kernel.OpenProcess(0x1000, False, identifier)
        if not process:
            return False
        try:
            belongs = self.wintypes.BOOL()
            return bool(self.kernel.IsProcessInJob(process, self.job, self.ctypes.byref(belongs)) and belongs.value)
        finally:
            self.kernel.CloseHandle(process)

    def assert_cdp_owned(self, port):
        listeners = [connection for connection in self.psutil.net_connections(kind="tcp")
                     if connection.status == "LISTEN" and connection.laddr.port == port]
        if not listeners or any(not connection.pid or not self.contains_pid(connection.pid) for connection in listeners):
            raise RuntimeError("CDP listener is not exclusively in the newly launched app's job object")
        return sorted({connection.pid for connection in listeners})

    def close(self):
        self.stopped.set()
        self.thread.join(timeout=2)
        owned = [self.root]
        try:
            owned.extend(self.root.children(recursive=True))
        except self.psutil.NoSuchProcess:
            pass
        try:
            if self.process.poll() is None:
                self.windows(close=True)
                try:
                    self.process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass
        finally:
            self.kernel.TerminateJobObject(self.job, 0)
            self.kernel.CloseHandle(self.job)
        self.process.wait(timeout=5)
        _, alive = self.psutil.wait_procs(owned, timeout=5)
        return {"exitCode": self.process.returncode, "deadlineExpired": self.timed_out,
                "monitorError": self.monitor_error, "hiddenOwnedWindows": len(self.hidden_windows),
                "trackedOwnedPids": [process.pid for process in owned],
                "remainingOwnedPids": [process.pid for process in alive if process.is_running()]}


def verify_independent_scroll(page, deadline):
    table = page.locator(".result-table").first
    saved = table.evaluate("element => ({style: element.getAttribute('style'), top: element.scrollTop, left: element.scrollLeft})")
    before = page.evaluate(GEOMETRY)
    outer_scroll = r"""() => [...new Set([document.scrollingElement,
      ...document.querySelectorAll('.workspace, .results-panel, .result-pane, .resource-column, .resource-history, .search-history__scroll, .resource-content, .detail-panel, .player-bar')])]
      .map(element => [element.scrollLeft, element.scrollTop])"""
    try:
        table.evaluate("element => { element.style.maxHeight = `${element.querySelector('.result-table__header').getBoundingClientRect().height + 16}px`; }")
        outer_before = page.evaluate(outer_scroll)
        table.evaluate("element => { element.scrollTop = element.scrollHeight; element.scrollLeft = element.scrollWidth; }")
        page.wait_for_function("document.querySelector('.result-table').scrollTop > 0", timeout=remaining_ms(deadline))
        after = page.evaluate(GEOMETRY)
        check_geometry(before, after)
        assert page.evaluate(outer_scroll) == outer_before, "Table scrolling moved the page, sibling regions or history"
        measured = after["tables"][0]
        assert measured["scrollHeight"] > measured["clientHeight"] and measured["top"] > 0, "Result table did not scroll vertically"
        if measured["scrollWidth"] > measured["clientWidth"] + 1:
            assert measured["left"] > 0, "Wide result columns cannot scroll horizontally"
        return {"boundedFixtureProbe": True, "table": measured, "outerScrollUnchanged": True, "historyAllocationUnchanged": True}
    finally:
        table.evaluate("""(element, saved) => {
          if (saved.style === null) element.removeAttribute('style'); else element.setAttribute('style', saved.style);
          element.scrollTop = saved.top; element.scrollLeft = saved.left;
        }""", saved)


def verify_workbench_layouts(page, qa, deadline, prefix):
    from playwright.sync_api import expect

    original_viewport = page.evaluate("() => ({width: innerWidth, height: innerHeight})")
    evidence = []
    try:
        for width, height in VIEWPORTS:
            page.set_viewport_size({"width": width, "height": height})
            expect(page.get_by_role("region", name="搜索记录列表", exact=True)).to_be_visible()
            expect(page.get_by_role("region", name="当前生效条件", exact=True)).to_be_visible()
            expect(page.locator(".workbench-advanced, details.organization-search-options")).to_have_count(0)
            page.wait_for_function("() => [...document.querySelectorAll('.result-categories')].some(element => element.getAttribute('aria-busy') === 'false')", timeout=remaining_ms(deadline))
            actions = verify_history_actions(page, deadline)
            layout = page.evaluate(GEOMETRY)
            page.screenshot(path=str(qa / f"{prefix}-workbench-{width}x{height}.png"), timeout=remaining_ms(deadline))
            check_geometry(layout)
            scroll = verify_independent_scroll(page, deadline)
            check_geometry(layout, page.evaluate(GEOMETRY))
            evidence.append({"layout": layout, "independentScroll": scroll, "historyActions": actions})
        return evidence
    finally:
        page.set_viewport_size(original_viewport)


def verify_workspace_navigation(page, qa, deadline, before, geometry):
    from playwright.sync_api import expect

    main = page.locator("main.workspace")
    navigation = page.get_by_role("navigation", name="功能导航", exact=True)
    home = navigation.get_by_role("button", name="搜索工作台", exact=True)
    footer_open = page.get_by_role("contentinfo", name="索引状态栏", exact=True).get_by_role("button", name="后台索引进度", exact=True)
    evidence = []
    baseline = page.evaluate("() => window.__libraryProgressQA.calls.filter(call => ['search','preview'].includes(call.method))")
    for entry, name in ((footer_open, "库与索引工作区"),
                        (navigation.get_by_role("button", name="批量搜索", exact=True), "批量搜索工作区"),
                        (navigation.get_by_role("button", name="库与索引", exact=True), "库与索引工作区")):
        entry.focus()
        entry.press("Enter")
        workspace = page.get_by_role("region", name=name, exact=True)
        expect(workspace).to_be_visible()
        expect(main).to_have_count(1)
        expect(main).to_have_attribute("hidden", "")
        expect(main).not_to_be_visible()
        expect(page.get_by_role("region", name="试听播放器", exact=True)).to_be_visible()
        layout = page.evaluate(GEOMETRY)
        check_management_geometry(layout, geometry, name)
        check_snapshot(before, page.evaluate("() => window.__libraryProgressQA.snapshot()"), workbench_hidden=True)
        page.keyboard.press("Escape")
        expect(workspace).to_be_visible()
        home.focus()
        polls = page.evaluate("() => window.__libraryProgressQA.calls.filter(call => call.method === 'jobs' && call.settled).length")
        page.wait_for_function("count => window.__libraryProgressQA.calls.filter(call => call.method === 'jobs' && call.settled).length > count", arg=polls, polling=100, timeout=remaining_ms(deadline, 12000))
        expect(home).to_be_focused()
        check_snapshot(before, page.evaluate("() => window.__libraryProgressQA.snapshot()"), workbench_hidden=True)
        page.screenshot(path=str(qa / f"02-workspace-{len(evidence) + 1}.png"), timeout=remaining_ms(deadline))
        home.press("Enter")
        expect(main).to_be_visible()
        expect(main).not_to_have_attribute("hidden", "")
        expect(workspace).not_to_be_visible()
        check_geometry(geometry, page.evaluate(GEOMETRY))
        check_snapshot(before, page.evaluate("() => window.__libraryProgressQA.snapshot()"))
        assert page.evaluate("() => window.__libraryProgressQA.calls.filter(call => ['search','preview'].includes(call.method))") == baseline, "Workspace navigation reran search or replaced the preview"
        evidence.append({"workspace": name, "layout": layout, "mainRemainsMounted": True, "statePreservedWhileHiddenAndOnReturn": True,
                         "escapeDoesNotClosePage": True, "returnButtonPollFocusRetained": True, "searchPreviewCallsUnchanged": True})
    return evidence


def verify_result_interactions(page, qa, deadline):
    from playwright.sync_api import expect

    rows = page.locator("button.result-row")
    assert rows.count() >= 3, "Keyboard QA requires a query returning at least three owned fixtures"
    first, second, last = rows.first, rows.nth(1), rows.last
    table = first.locator("xpath=ancestor::div[contains(concat(' ', normalize-space(@class), ' '), ' result-table ')]")
    original_style = table.get_attribute("style")
    table.evaluate("table => { table.style.maxHeight = '82px'; }")
    first.focus()
    first.press("ArrowDown")
    expect(second).to_be_focused()
    expect(second).to_have_attribute("aria-pressed", "true")
    second.press("End")
    expect(last).to_be_focused()
    expect(last).to_have_attribute("aria-pressed", "true")
    last.press("Home")
    expect(first).to_be_focused()
    expect(first).to_have_attribute("aria-pressed", "true")
    row_bounds = first.bounding_box()
    header_bounds = table.locator(".result-table__header").bounding_box()
    assert row_bounds and header_bounds and row_bounds["y"] >= header_bounds["y"] + header_bounds["height"] - 1, "Home hid the focused row behind the sticky header"
    table.evaluate("(table, style) => { if (style === null) table.removeAttribute('style'); else table.setAttribute('style', style); }", original_style)
    page.wait_for_function("document.querySelector('audio[aria-label=\"音频预览\"]')?.readyState >= 3", polling=100, timeout=remaining_ms(deadline, 60000))
    audio = page.locator('audio[aria-label="音频预览"]')
    audio.evaluate("audio => { audio.muted = true; audio.pause(); audio.currentTime = 0; }")
    first.press("Space")
    page.wait_for_function("document.querySelector('audio[aria-label=\"音频预览\"]').paused === false", polling=50, timeout=remaining_ms(deadline))
    first.press("Space")
    page.wait_for_function("document.querySelector('audio[aria-label=\"音频预览\"]').paused", polling=50, timeout=remaining_ms(deadline))
    help_summary = page.get_by_text("结果说明", exact=True)
    help_panel = help_summary.locator("..")
    expect(help_panel).not_to_have_attribute("open", "")
    before = page.evaluate(GEOMETRY)
    help_summary.click()
    expect(help_panel).to_have_attribute("open", "")
    after = page.evaluate(GEOMETRY)
    for name in ("footer", "player", "results"):
        assert before[name] == after[name], f"Result help moved {name}"
    page.screenshot(path=str(qa / "07-result-help-keyboard.png"), timeout=remaining_ms(deadline))
    help_summary.press("Escape")
    expect(help_panel).not_to_have_attribute("open", "")
    expect(help_summary).to_be_focused()
    return {"arrowHomeEndSelectionAndFocus": True, "stickyHeaderDoesNotHideFocusedRow": True, "spacePlayPause": True,
            "helpCollapsedByDefault": True, "helpEscapeFocus": True, "helpGeometryStable": True,
            "before": before, "after": after}


def wait_player_paused(page, deadline):
    page.wait_for_function("""() => {
      const media = [...document.querySelectorAll('.waveform-player audio')];
      return media.length === 2 && media.every(audio => audio.paused);
    }""", polling=10, timeout=remaining_ms(deadline))


def verify_persistent_preview(page, inputs, qa, deadline, evidence):
    from playwright.sync_api import expect

    check_fixture(inputs["files"], inputs["library"]["id"])
    check_source_fixture(inputs["files"], inputs["sourceBefore"])
    check_health(native_request(page, "health", {}, deadline), inputs["profile"], inputs["models"])
    original = page.evaluate(PREVIEW_VOLUME_SNAPSHOT)
    evidence.update({"key": PREVIEW_VOLUME_KEY, "original": original, "restored": False,
                     "values": [.37, 0], "switches": [], "signals": [], "reloads": [], "selectedRowStops": [],
                     "scope": "Two owned synthetic files, full and region; decoded WebAudio PCM before a zero-gain hardware output path; not audible listening"})
    records = [inputs["source"], next(record for record in inputs["files"] if record["id"] != inputs["source"]["id"])]
    player = page.locator(".waveform-player")

    def open_all_resources():
        marker = page.evaluate("window.__libraryProgressQA.calls.length")
        page.get_by_role("button", name="全部资源", exact=True).click()
        page.wait_for_function("marker => window.__libraryProgressQA.calls.slice(marker).some(call => call.method === 'search' && call.settled && !call.error)",
                               arg=marker, timeout=remaining_ms(deadline))
        page.wait_for_function("""() => {
          const tables = [...document.querySelectorAll('.result-table')];
          return tables.length > 0 && tables.every(table => table.getAttribute('aria-busy') === 'false');
        }""", timeout=remaining_ms(deadline))
        expect(page.locator("button.result-row")).to_have_count(3, timeout=remaining_ms(deadline))

    def choose(record):
        row = page.get_by_role("button", name="选择 " + record["file_name"], exact=True)
        row.click()
        expect(page.locator(".player-copy strong")).to_have_text(record["file_name"], timeout=remaining_ms(deadline))
        page.get_by_label("音频波形", exact=True).wait_for(timeout=remaining_ms(deadline))
        page.wait_for_function("document.querySelector('audio[aria-label=\"音频预览\"]')?.readyState >= 3", timeout=remaining_ms(deadline))
        page.locator('.waveform-player audio').evaluate_all("items => { for (const audio of items) audio.muted = true; }")
        player.get_by_role("button", name="停止", exact=True).click()
        wait_player_paused(page, deadline)
        return row

    def volume_evidence(expected, phase, record):
        page.wait_for_function("""expected => {
          const items = [...document.querySelectorAll('.waveform-player audio')];
          return items.length === 2 && items.every(audio => Math.abs(audio.volume - expected) < 1e-7);
        }""", arg=expected, polling=10, timeout=remaining_ms(deadline))
        snapshot = page.evaluate(PREVIEW_VOLUME_SNAPSHOT)
        evidence["switches"].append({"fileId": record["id"], "fileName": record["file_name"], "phase": phase, **snapshot})
        check_preview_volume(snapshot, expected)
        return snapshot

    try:
        probe = page.evaluate("() => ({ready: window.__playerAudioQA?.ready, error: window.__playerAudioQA?.error, route: window.__playerAudioQA?.route})")
        evidence["instrumentation"] = probe
        assert probe.get("ready"), f"Actual CORS signal check unavailable; media remains muted: {probe}"
        open_all_resources()
        actual_names = page.locator("button.result-row").evaluate_all("rows => rows.map(row => row.getAttribute('aria-label')).sort()")
        assert actual_names == sorted("选择 " + record["file_name"] for record in inputs["files"]), "Volume QA results escaped three-fixture profile"
        choose(records[0])
        for expected in (.37, 0):
            player.get_by_role("slider", name="音量", exact=True).fill(str(expected))
            for record in records:
                row = choose(record)
                volume_evidence(expected, "file-switch", record)
                clear = player.get_by_role("button", name="清除选区", exact=True)
                if clear.is_enabled():
                    clear.click()
                player.get_by_role("button", name="停止", exact=True).click()
                wait_player_paused(page, deadline)
                for channel in ("音频预览", "选区音频预览"):
                    if channel == "选区音频预览":
                        player.get_by_label("选区起点（秒）", exact=True).fill("0.2")
                        player.get_by_label("选区终点（秒）", exact=True).fill("0.65")
                        expect(player.get_by_role("button", name="播放选区", exact=True)).to_be_enabled(timeout=remaining_ms(deadline))
                    audio = page.locator(f'audio[aria-label="{channel}"]')
                    audio.evaluate("audio => window.__playerAudioQA.begin(audio)")
                    waveform = page.get_by_label("音频波形", exact=True)
                    waveform.press("Space")
                    page.wait_for_function("label => { const audio = document.querySelector(`audio[aria-label=\"${label}\"]`); return audio && audio.readyState >= 3 && window.__playerAudioQA.canArm(audio); }",
                                           arg=channel, polling=10, timeout=remaining_ms(deadline))
                    entry = {"fileId": record["id"], "fileName": record["file_name"], "channel": channel, "expectedVolume": expected}
                    evidence["signals"].append(entry)
                    try:
                        audio.evaluate("audio => window.__playerAudioQA.arm(audio)")
                        page.wait_for_function("label => window.__playerAudioQA.sample(document.querySelector(`audio[aria-label=\"${label}\"]`))",
                                               arg=channel, polling=10, timeout=remaining_ms(deadline, 1500))
                        audio.evaluate("audio => window.__playerAudioQA.markPause(audio)")
                        waveform.press("Space")
                        wait_player_paused(page, deadline)
                        page.wait_for_function("label => window.__playerAudioQA.snapshot(document.querySelector(`audio[aria-label=\"${label}\"]`)).pauseEvents.length > 0",
                                               arg=channel, polling=10, timeout=remaining_ms(deadline))
                        entry.update(audio.evaluate("audio => window.__playerAudioQA.snapshot(audio)"))
                        check_player_signal(entry, expected)
                    finally:
                        try:
                            entry["finalProbeSnapshot"] = audio.evaluate("audio => window.__playerAudioQA.snapshot(audio)")
                        except Exception as error:
                            entry["finalProbeError"] = str(error)
                        finally:
                            page.evaluate("window.__playerAudioQA.disarmAll()")
                    volume_evidence(expected, channel + "-Space-pause", record)
                    waveform.press("Space")
                    page.wait_for_function("label => !document.querySelector(`audio[aria-label=\"${label}\"]`).paused",
                                           arg=channel, polling=10, timeout=remaining_ms(deadline))
                    row.click()
                    wait_player_paused(page, deadline)
                    stopped = volume_evidence(expected, channel + "-selected-row-stop", record)
                    assert all(item["paused"] and item["muted"] for item in stopped["media"]), "Selected-row stop must leave both channels paused and muted"
                    evidence["selectedRowStops"].append({"fileId": record["id"], "channel": channel, "volume": expected, "allPausedAndMuted": True})
            reload_entry = {"expectedVolume": expected, "before": page.evaluate(PREVIEW_VOLUME_SNAPSHOT),
                            "callsBeforeReload": page.evaluate("window.__libraryProgressQA.calls")}
            evidence["reloads"].append(reload_entry)
            assert not page.evaluate("window.__libraryProgressQA.violations"), "QA guard violation before reload"
            assert not any(call["method"] in {"transfer_files", "transfer_clip"} for call in reload_entry["callsBeforeReload"]), "Unexpected clipboard/DAW transfer"
            page.reload(wait_until="domcontentloaded", timeout=remaining_ms(deadline))
            page.wait_for_function("typeof window.__TAURI_INTERNALS__?.invoke === 'function' && !!window.__libraryProgressQA", timeout=remaining_ms(deadline))
            reload_entry["health"] = native_request(page, "health", {}, deadline)
            check_health(reload_entry["health"], inputs["profile"], inputs["models"])
            page.evaluate("window.__libraryProgressQA.workspaceGuard.authorize()")
            open_all_resources()
            choose(records[-1])
            reload_entry["after"] = volume_evidence(expected, "reload", records[-1])
        page.screenshot(path=str(qa / "player-volume-silent-signal.png"), timeout=remaining_ms(deadline))
        evidence["passed"] = True
    except Exception as error:
        evidence["error"] = f"{type(error).__name__}: {error}"
        raise
    finally:
        try:
            page.evaluate("""() => {
              window.__playerAudioQA?.disarmAll?.();
              for (const audio of document.querySelectorAll('.waveform-player audio')) { audio.muted = true; audio.pause(); }
            }""")
            cleanup_deadline = time.monotonic() + 10
            check_health(native_request(page, "health", {}, cleanup_deadline), inputs["profile"], inputs["models"])
            try:
                if player.get_by_role("slider", name="音量", exact=True).count():
                    player.get_by_role("slider", name="音量", exact=True).fill(str(original["slider"]), timeout=remaining_ms(cleanup_deadline))
            finally:
                page.evaluate(RESTORE_PREVIEW_VOLUME, {"key": PREVIEW_VOLUME_KEY, "original": original["stored"]})
            evidence["restoredRawSetting"] = page.evaluate("key => localStorage.getItem(key)", PREVIEW_VOLUME_KEY)
            evidence["restored"] = evidence["restoredRawSetting"] == original["stored"]
            assert evidence["restored"], "Synthetic-profile preview volume was not restored"
        except Exception as error:
            evidence["restoreError"] = str(error)
            evidence["passed"] = False
            raise


def verify_player_controls(page, inputs, qa, deadline, evidence):
    from playwright.sync_api import expect

    check_fixture(inputs["files"], inputs["library"]["id"])
    row = page.get_by_role("button", name="选择 " + inputs["source"]["file_name"], exact=True)
    row.click()
    waveform = page.get_by_label("音频波形", exact=True)
    waveform.wait_for(timeout=remaining_ms(deadline))
    player = page.locator(".waveform-player")
    page.wait_for_function("document.querySelector('audio[aria-label=\"音频预览\"]')?.readyState >= 3", timeout=remaining_ms(deadline))
    player.get_by_role("button", name="停止", exact=True).click()
    wait_player_paused(page, deadline)
    page.evaluate("""() => {
      window.__playerControlsQA = {plays: [], ended: [], regionTimes: [], keyTimes: [], playingTimes: []};
      window.__libraryProgressQA.holdClipResponse = true;
      window.addEventListener('keydown', event => { if (event.code === 'Space') window.__playerControlsQA.keyTimes.push(performance.now()); }, true);
      for (const audio of document.querySelectorAll('.waveform-player audio')) {
        audio.muted = true;
        audio.addEventListener('play', () => window.__playerControlsQA.plays.push({label: audio.getAttribute('aria-label'), time: audio.currentTime}));
        audio.addEventListener('playing', () => window.__playerControlsQA.playingTimes.push({label: audio.getAttribute('aria-label'), at: performance.now()}));
        audio.addEventListener('ended', () => window.__playerControlsQA.ended.push(audio.getAttribute('aria-label')));
        audio.addEventListener('timeupdate', () => {
          if (audio.getAttribute('aria-label') === '选区音频预览') window.__playerControlsQA.regionTimes.push(audio.currentTime);
        });
      }
    }""")
    player.get_by_label("选区起点（秒）", exact=True).fill("0.2")
    player.get_by_label("选区终点（秒）", exact=True).fill("0.65")
    waveform.focus()
    waveform.press("Space")
    page.wait_for_function("window.__playerControlsQA.playingTimes.some(event => event.label === '选区音频预览')", timeout=remaining_ms(deadline))
    audition_timing = page.evaluate("""() => {
      const state = window.__playerControlsQA;
      const call = [...window.__libraryProgressQA.calls].reverse().find(call => call.method === 'preview' && call.params.phase === 'region' && call.params.start === .2 && call.params.end === .65 && call.settled && !call.error);
      return {keydownToPlayingMs: state.playingTimes.find(event => event.label === '选区音频预览').at - state.keyTimes[0],
        previewRpcMs: call.finishedAt - call.at, result: call.result};
    }""")
    assert audition_timing["result"]["previewPath"] and abs(audition_timing["result"]["duration"] - .45) < .002
    expect(player.get_by_role("button", name="拖动选区到 DAW", exact=True)).to_be_disabled()
    player.get_by_role("button", name="停止", exact=True).click()
    wait_player_paused(page, deadline)
    page.evaluate("""() => {
      window.__libraryProgressQA.holdClipResponse = false;
      for (const release of window.__libraryProgressQA.clipReleases ?? []) release();
    }""")
    expect(player.get_by_role("button", name="拖动选区到 DAW", exact=True)).to_be_enabled(timeout=remaining_ms(deadline))
    expect(player.get_by_role("button", name="播放选区", exact=True)).to_be_enabled(timeout=remaining_ms(deadline))
    page.wait_for_function("document.querySelector('audio[aria-label=\"选区音频预览\"]')?.readyState >= 3", timeout=remaining_ms(deadline))
    prepare = page.evaluate("() => [...window.__libraryProgressQA.calls].reverse().find(call => call.method === 'prepare_clip' && call.settled && !call.error)")
    assert prepare["params"]["start"] == .2 and prepare["params"]["end"] == .65
    assert abs(prepare["result"]["duration"] - .45) < .002
    assert prepare["result"]["token"] and prepare["result"]["previewPath"]
    expect(player.get_by_role("button", name="拖动选区到 DAW", exact=True)).to_be_enabled()
    expect(player.get_by_role("button", name="复制裁剪片段", exact=True)).to_be_enabled()
    expect(player.get_by_role("button", name="拖动原文件到 DAW", exact=True)).to_be_enabled()
    clear = player.get_by_role("button", name="清除选区", exact=True)
    clear.press("Space")
    page.wait_for_function("document.querySelector('audio[aria-label=\"选区音频预览\"]').paused === false", timeout=remaining_ms(deadline))
    assert player.get_by_label("选区起点（秒）", exact=True).input_value() == "0.2", "Space activated the focused clear button"
    page.wait_for_function("document.querySelector('audio[aria-label=\"选区音频预览\"]').currentTime >= .06", timeout=remaining_ms(deadline))
    clear.press("Space")
    wait_player_paused(page, deadline)
    clear.press("Space")
    page.wait_for_function("window.__playerControlsQA.plays.length >= 2", timeout=remaining_ms(deadline))
    plays = page.evaluate("window.__playerControlsQA.plays")
    assert all(play["label"] == "选区音频预览" and play["time"] <= .04 for play in plays), "Selected playback resumed or used the full audio"
    page.wait_for_function("window.__playerControlsQA.ended.includes('选区音频预览')", timeout=remaining_ms(deadline))
    assert page.locator('audio[aria-label="音频预览"]').evaluate("audio => audio.paused"), "Whole file continued after selected audio ended"
    expect(player.get_by_label("播放时间", exact=True)).to_contain_text("0.650")
    player.get_by_role("button", name="放大选区", exact=True).click()
    expect(player.locator(".waveform-ruler")).to_contain_text("0.200 s")
    expect(player.locator(".waveform-ruler")).to_contain_text("0.650 s")
    player.get_by_role("button", name="显示全波形", exact=True).click()
    expect(player.locator(".waveform-ruler")).to_contain_text("0.000 s")
    player.get_by_label("循环选区", exact=True).check()
    page.evaluate("window.__playerControlsQA.regionTimes = []")
    player.get_by_role("button", name="播放选区", exact=True).click()
    page.wait_for_function("window.__playerControlsQA.regionTimes.some((value, index, values) => index > 0 && value < values[index - 1] - .05)", timeout=remaining_ms(deadline))
    player.get_by_role("button", name="停止", exact=True).click()
    wait_player_paused(page, deadline)
    expect(player.get_by_label("播放时间", exact=True)).to_contain_text("0.200")
    assert page.locator('.waveform-player audio').evaluate_all("items => items.every(audio => audio.paused)")
    player.get_by_label("循环选区", exact=True).uncheck()
    waveform.click(position={"x": waveform.bounding_box()["width"] * .85, "y": 20})
    expect(player.locator(".waveform-selection")).to_have_count(0)
    expect(player.get_by_role("button", name="拖动选区到 DAW", exact=True)).to_be_disabled()
    assert player.get_by_label("选区起点（秒）", exact=True).input_value() == "0"
    assert page.locator('audio[aria-label="音频预览"]').evaluate("audio => audio.currentTime") > .8
    waveform.press("Space")
    page.wait_for_function("document.querySelector('audio[aria-label=\"音频预览\"]').paused === false", timeout=remaining_ms(deadline))
    waveform.press("Space")
    wait_player_paused(page, deadline)
    assert not page.evaluate("window.__libraryProgressQA.calls.some(call => ['transfer_files','transfer_clip'].includes(call.method))"), "Native QA must not replace clipboard or enter an external DAW drop"
    page.screenshot(path=str(qa / "player-controls.png"), timeout=remaining_ms(deadline))
    evidence.update({"spaceDoesNotActivateFocusedButton": True, "selectedStartAndRestart": plays,
            "auditionBeforeExportReady": True, "auditionTiming": audition_timing, "outsideClickClearsAndSeeks": True,
            "selectedEndStops": True, "loopObserved": True, "zoomAndReset": True,
            "stopAtSelectionStart": True, "clearSelection": True, "realClipPrepared": prepare["result"],
            "transferBoundary": "Native buttons enabled with real prepared token; no clipboard mutation or external DAW drop in QA"})
    evidence["persistentVolume"] = {}
    verify_persistent_preview(page, inputs, qa, deadline, evidence["persistentVolume"])
    return evidence


def verify_empty_history(page, inputs, qa, deadline):
    from playwright.sync_api import expect

    workspace_state = native_request(page, "list_workspaces", {}, deadline)
    assert workspace_state == {"workspaces": [], "activeId": None}, "Empty-history QA requires an ungrouped fixture profile"
    expected_names = sorted("选择 " + record["file_name"] for record in inputs["files"])
    assert len(inputs["libraries"]) == 1 and len(expected_names) == 3
    expect(page.get_by_role("button", name="搜索", exact=True)).to_be_enabled(timeout=remaining_ms(deadline))
    tree = native_request(page, "list_search_nodes", {}, deadline)
    assert 0 < len(tree["nodes"]) <= 32, "Expected bounded fixture-only search history"
    evidence = {"initialNodeCount": len(tree["nodes"]), "deletedRootCount": 0}
    roots = page.locator('[role="tree"][aria-label="搜索树"] > [role="treeitem"]')
    for iteration in range(32):
        root_count = roots.count()
        if not root_count:
            break
        root = roots.first
        if root_count == 1:
            root.locator(".search-tree-title").first.click()
            expect(root.locator(".search-tree-title").first).to_have_attribute("aria-current", "page", timeout=remaining_ms(deadline))
            expect(page.get_by_role("button", name="搜索", exact=True)).to_be_enabled(timeout=remaining_ms(deadline))
        marker = page.evaluate("window.__libraryProgressQA.calls.length")
        deletion_button = root.get_by_role("button", name=re.compile(r"^删除搜索分支 ")).first
        deletion_button.focus()
        deletion_button.press("Enter")
        deletion = settled_call(page, "delete_search_node", marker, deadline)
        assert deletion["params"]["node_id"] in {node["id"] for node in tree["nodes"]}
        expect(roots).to_have_count(root_count - 1, timeout=remaining_ms(deadline))
        evidence["deletedRootCount"] += 1
        if root_count == 1:
            browse = settled_call(page, "search", marker, deadline)
            assert browse["params"] == {"query": "", "mode": "keyword", "sort": "name", "filters": {}, "limit": 200, "offset": 0}
            evidence["fallbackRequest"] = browse["params"]
            break
    expect(page.get_by_text("暂无搜索记录", exact=True)).to_be_visible(timeout=remaining_ms(deadline))
    expect(page.locator("button.result-row")).to_have_count(3, timeout=remaining_ms(deadline))
    assert sorted(page.locator("button.result-row").evaluate_all("rows => rows.map(row => row.getAttribute('aria-label'))")) == expected_names
    assert native_request(page, "list_search_nodes", {}, deadline)["nodes"] == []
    evidence["emptyHistoryWithAllFixturesVisible"] = True
    page.screenshot(path=str(qa / "empty-history-catalog.png"), timeout=remaining_ms(deadline))
    page.evaluate("sessionStorage.setItem('sfx-qa-hold-startup', '1')")
    page.reload(wait_until="domcontentloaded", timeout=remaining_ms(deadline))
    page.wait_for_function("!!window.__libraryProgressQA", timeout=remaining_ms(deadline))
    health = native_request(page, "health", {}, deadline)
    check_health(health, inputs["profile"], inputs["models"])
    page.wait_for_function("!!window.__libraryProgressQA.startupHeld && typeof window.__libraryProgressQA.releaseStartup === 'function'", timeout=remaining_ms(deadline))
    expect(page.locator("button.result-row")).to_have_count(0, timeout=remaining_ms(deadline))
    query = page.get_by_role("searchbox", name="搜索音效", exact=True)
    query.click()
    query.fill("startup unsent draft")
    held = page.evaluate("window.__libraryProgressQA.startupHeld")
    assert len(held["result"]["results"]) == 3 and held["params"] == {"query": ""}
    page.evaluate("sessionStorage.removeItem('sfx-qa-hold-startup'); window.__libraryProgressQA.releaseStartup()")
    expect(page.locator("button.result-row")).to_have_count(3, timeout=remaining_ms(deadline))
    expect(query).to_have_value("startup unsent draft")
    assert sorted(page.locator("button.result-row").evaluate_all("rows => rows.map(row => row.getAttribute('aria-label'))")) == expected_names
    assert not page.evaluate("window.__libraryProgressQA.violations")
    evidence["reloadFromEmptyHistoryWithAllFixturesVisible"] = True
    evidence["startupFocusAndUnsubmittedDraftPreserved"] = True
    page.screenshot(path=str(qa / "empty-history-reloaded.png"), timeout=remaining_ms(deadline))
    return evidence


def ui_run(playwright, owned, port, inputs, arguments, qa, deadline, report):
    from playwright.sync_api import expect

    browser = None
    connect_deadline = min(deadline, time.monotonic() + 60)
    last_error = None
    while time.monotonic() < connect_deadline:
        if owned.process.poll() is not None:
            raise RuntimeError("The newly launched QA app exited before CDP was ready")
        try:
            report["cdpOwnerPids"] = owned.assert_cdp_owned(port)
            browser = playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{port}", timeout=remaining_ms(connect_deadline, 1500))
            break
        except Exception as error:
            last_error = str(error)
            time.sleep(.2)
    if browser is None:
        raise TimeoutError(f"Owned CDP connection did not become ready: {last_error}")
    page = None
    try:
        if len(browser.contexts) != 1:
            raise RuntimeError("Expected exactly one owned WebView context")
        context = browser.contexts[0]
        context.set_default_timeout(15000)
        report["blockedNetwork"] = []

        def filter_network(route):
            if urlsplit(route.request.url).hostname in {"tauri.localhost", "asset.localhost", "ipc.localhost"}:
                route.continue_()
            else:
                report["blockedNetwork"].append(route.request.url)
                route.abort()

        context.route(re.compile(r"^https?://"), filter_network)
        page = context.pages[0] if context.pages else context.wait_for_event("page", timeout=remaining_ms(deadline, 30000))
        page.wait_for_url(re.compile(r"^(https?://tauri\.localhost|tauri://localhost)(/|$)"), timeout=remaining_ms(deadline, 30000))
        page.wait_for_function("typeof window.__TAURI_INTERNALS__?.invoke === 'function'", timeout=remaining_ms(deadline))
        if arguments.startup_timing_only:
            page.locator("button.result-row").first.wait_for(timeout=remaining_ms(deadline))
            observed_ms = (time.monotonic() - owned.started_at) * 1000
            names = page.locator("button.result-row").evaluate_all("rows => rows.map(row => row.getAttribute('aria-label'))")
            expected = {"选择 " + record["file_name"] for record in inputs["files"]}
            assert names and set(names) <= expected, "Startup displayed a row outside the isolated fixture"
            report["startupTiming"] = {"firstObservedMaterialMs": observed_ms, "visibleRows": len(names),
                "scope": "Fresh owned app process to first DOM-observed real row; includes CDP attachment and suspended launch setup; OS/WebView caches not flushed; not an exact first-paint timestamp or large-library guarantee"}
        health = page.evaluate("""async timeout => {
          let timer;
          try { return await Promise.race([
            window.__TAURI_INTERNALS__.invoke('worker_request', {method:'health', params:{}}),
            new Promise((_, reject) => { timer = setTimeout(() => reject(new Error('Health identity deadline exceeded')), timeout); })
          ]); } finally { clearTimeout(timer); }
        }""", remaining_ms(deadline, 45000))
        check_health(health, inputs["profile"], inputs["models"])
        report["healthBeforeMutations"] = health
        report["healthIdentityVerifiedBeforeHarnessMutations"] = True
        if arguments.startup_timing_only:
            page.screenshot(path=str(qa / "startup-materials.png"), timeout=remaining_ms(deadline))
            report["uiChecksPassed"] = True
            return
        result_waveforms = getattr(arguments, "result_waveforms", False)
        instrumentation = {"root": inputs["library"]["root_path"], "budget": remaining_ms(deadline, 600000),
                           "resultWaveforms": result_waveforms, "libraryWorkspaces": arguments.library_workspaces,
                           "playerControls": arguments.player_controls,
                           "libraryId": inputs["library"]["id"], "workspacePrefix": inputs["workspacePrefix"]}
        if result_waveforms or arguments.library_workspaces or arguments.empty_history or arguments.player_controls:
            player_init = f"window.__playerAudioQA = ({PLAYER_AUDIO_INSTRUMENT})();\n" if arguments.player_controls else ""
            page.add_init_script(script=player_init + f"({INSTRUMENT})({json.dumps(instrumentation)});")
            page.reload(wait_until="domcontentloaded", timeout=remaining_ms(deadline))
            page.wait_for_url(re.compile(r"^(https?://tauri\.localhost|tauri://localhost)(/|$)"), timeout=remaining_ms(deadline))
            page.wait_for_function("typeof window.__TAURI_INTERNALS__?.invoke === 'function' && !!window.__libraryProgressQA", timeout=remaining_ms(deadline))
            reloaded_health = page.evaluate("""async timeout => {
              let timer;
              try { return await Promise.race([
                window.__TAURI_INTERNALS__.invoke('worker_request', {method:'health', params:{}}),
                new Promise((_, reject) => { timer = setTimeout(() => reject(new Error('Reload health identity deadline exceeded')), timeout); })
              ]); } finally { clearTimeout(timer); }
            }""", remaining_ms(deadline, 45000))
            check_health(reloaded_health, inputs["profile"], inputs["models"])
            if result_waveforms:
                report["resultWaveformsReloadHealth"] = reloaded_health
            if arguments.library_workspaces:
                report["libraryWorkspacesReloadHealth"] = reloaded_health
            if arguments.player_controls:
                report["playerControlsReloadHealth"] = reloaded_health
        else:
            page.evaluate(INSTRUMENT, instrumentation)
        page.evaluate("window.__libraryProgressQA.workspaceGuard.authorize()")
        initial_jobs = page.evaluate("() => window.__TAURI_INTERNALS__.invoke('worker_request', {method:'jobs', params:{}})")
        assert all(job["state"] in {"completed", "paused", "cancelled", "failed"} for job in initial_jobs), "Existing active QA work must finish before this verification"
        assert not any(job["state"] in {"scanning", "indexing"} for job in initial_jobs)
        report["initialJobs"] = initial_jobs
        if arguments.empty_history:
            report["emptyHistory"] = verify_empty_history(page, inputs, qa, deadline)
            report["uiChecksPassed"] = True
            return
        footer = page.get_by_role("contentinfo", name="索引状态栏", exact=True)
        footer.wait_for(timeout=remaining_ms(deadline))
        open_indexes = footer.get_by_role("button", name="后台索引进度", exact=True)
        index_workspace = page.get_by_role("region", name="库与索引工作区", exact=True)
        panel = index_workspace.get_by_role("region", name="后台索引任务", exact=True)
        home = page.get_by_role("navigation", name="功能导航", exact=True).get_by_role("button", name="搜索工作台", exact=True)
        query = page.get_by_role("searchbox", name="搜索音效", exact=True)
        if arguments.library_workspaces:
            report["libraryWorkspaces"] = {}
            verify_library_workspaces(page, inputs, qa, deadline, report["libraryWorkspaces"])
        page.get_by_role("button", name="关键词", exact=True).click()
        submitted_query = arguments.query or Path(inputs["source"]["file_name"]).stem
        query.fill(submitted_query)
        page.get_by_role("button", name="搜索", exact=True).click()
        page.wait_for_function("query => window.__libraryProgressQA.calls.some(call => call.method === 'search' && call.params.query === query && call.settled && !call.error)", arg=submitted_query, polling=100, timeout=remaining_ms(deadline, 15000))
        row = page.get_by_role("button", name="选择 " + inputs["source"]["file_name"], exact=True)
        row.wait_for(timeout=remaining_ms(deadline, 45000))
        if result_waveforms:
            report["resultWaveforms"] = verify_result_waveforms(page, inputs, qa, deadline, submitted_query)
        if arguments.player_controls:
            report["playerControls"] = {}
            verify_player_controls(page, inputs, qa, deadline, report["playerControls"])
        if arguments.path_browse:
            report["pathBrowse"] = verify_path_browse(page, inputs, qa, deadline)
        row.click()
        page.get_by_label("音频波形", exact=True).wait_for(timeout=remaining_ms(deadline, 60000))
        player = page.get_by_role("region", name="试听播放器", exact=True)
        page.wait_for_function("document.querySelector('audio[aria-label=\"音频预览\"]')?.readyState >= 3", timeout=remaining_ms(deadline, 60000))
        if arguments.result_interactions:
            report["resultInteractions"] = verify_result_interactions(page, qa, deadline)
            row.click()
            page.wait_for_function("document.querySelector('audio[aria-label=\"音频预览\"]')?.readyState >= 3", polling=100, timeout=remaining_ms(deadline, 60000))
        pause = player.get_by_role("button", name="暂停", exact=True)
        if pause.count():
            pause.click()
        page.locator('audio[aria-label="音频预览"]').evaluate("audio => { audio.muted = true; audio.pause(); audio.currentTime = Math.min(.125, audio.duration / 4); }")
        page.wait_for_function("document.querySelector('audio[aria-label=\"音频预览\"]').paused", timeout=remaining_ms(deadline))
        report["workbenchLayouts"] = verify_workbench_layouts(page, qa, deadline, "01")
        query.fill("UI-QA-unsubmitted-" + uuid.uuid4().hex[:8])
        page.get_by_role("searchbox", name="结果内搜索", exact=True).fill("UI-QA-unsubmitted-refinement")
        checked = page.get_by_role("checkbox", name="勾选 " + inputs["source"]["file_name"], exact=True)
        if checked.count():
            checked.check()
        page.wait_for_function("window.__libraryProgressQA.calls.filter(call => ['search','preview'].includes(call.method)).every(call => call.settled)", timeout=remaining_ms(deadline, 30000))
        if arguments.library_workspaces:
            report["snapshotBeforeIndex"] = page.evaluate("() => window.__libraryProgressQA.calls[window.__libraryProgressQA.currentSearchIndex].result")
            report["resultFacetCallsBeforeIndex"] = wait_snapshot_facets(page, 0, report["snapshotBeforeIndex"], deadline)
        report["before"] = page.evaluate("() => window.__libraryProgressQA.snapshot()")
        report["baselineCalls"] = page.evaluate("() => window.__libraryProgressQA.calls.filter(call => ['search','preview'].includes(call.method) && !call.qaRead)")
        report["baselineFacets"] = page.evaluate("() => [...document.querySelectorAll('select[aria-label=\"UCS 分类筛选\"] option')].map(option => ({value:option.value, text:option.textContent}))")
        report["workbenchBefore"] = page.evaluate(GEOMETRY)
        check_geometry(report["workbenchBefore"])
        report["workspaceNavigation"] = verify_workspace_navigation(page, qa, deadline, report["before"], report["workbenchBefore"])
        history_list = page.get_by_role("region", name="搜索记录列表", exact=True)
        history_list.focus()
        history_polls = page.evaluate("() => window.__libraryProgressQA.calls.filter(call => call.method === 'jobs' && call.settled).length")
        page.wait_for_function("count => window.__libraryProgressQA.calls.filter(call => call.method === 'jobs' && call.settled).length > count", arg=history_polls, polling=100, timeout=remaining_ms(deadline, 12000))
        expect(history_list).to_be_focused()
        expect(history_list).to_be_visible()
        check_geometry(report["workbenchBefore"], page.evaluate(GEOMETRY))
        report["searchHistory"] = {"permanentCompactSection": True, "fixedAllocationAcrossNavigationAndPolls": True, "pollFocusRetained": True}
        open_indexes.click()
        expect(panel).to_be_visible()
        report["indexPageBefore"] = page.evaluate(GEOMETRY)
        check_management_geometry(report["indexPageBefore"], report["workbenchBefore"], "库与索引工作区")
        if arguments.result_interactions:
            history = panel.get_by_role("group", name="历史任务", exact=True)
            expect(history).to_have_count(1)
            history_summary = history.locator("summary").first
            expect(history).not_to_have_attribute("open", "")
            history_summary.focus()
            history_summary.press("Enter")
            expect(history).to_have_attribute("open", "")
            history_polls = page.evaluate("() => window.__libraryProgressQA.calls.filter(call => call.method === 'jobs' && call.settled).length")
            page.wait_for_function("count => window.__libraryProgressQA.calls.filter(call => call.method === 'jobs' && call.settled).length > count", arg=history_polls, polling=100, timeout=remaining_ms(deadline, 12000))
            expect(history_summary).to_be_focused()
            expect(history).to_have_attribute("open", "")
            history_summary.press("Space")
            expect(history).not_to_have_attribute("open", "")
            report["indexJobHistoryInteraction"] = {"nativeEnterSpace": True, "pollFocusRetained": True, "collapsedInitially": True}
        check_snapshot(report["before"], page.evaluate("() => window.__libraryProgressQA.snapshot()"), workbench_hidden=True)
        library_row = panel.locator(".index-progress__libraries > div").filter(has=page.get_by_title(inputs["library"]["root_path"], exact=True))
        assert library_row.count() == 1, "Chosen library control must be unambiguous"
        scan = library_row.get_by_role("button", name="补齐信息 / 增量扫描 " + inputs["library"]["name"], exact=True)
        expect(scan).to_be_enabled()
        scan.scroll_into_view_if_needed()
        page.screenshot(path=str(qa / "03-library-controls.png"), timeout=remaining_ms(deadline))
        result_facet_scan_marker = page.evaluate("window.__libraryProgressQA.calls.length")
        scan.click()
        page.wait_for_function("window.__libraryProgressQA.held !== null", timeout=remaining_ms(deadline, 600000))
        report["terminal"] = page.evaluate("() => window.__libraryProgressQA.terminal")
        report["heldFacets"] = page.evaluate("() => window.__libraryProgressQA.held.result")
        terminal = report["terminal"]
        assert terminal["state"] == "completed", terminal
        progress = terminal.get("progress", {})
        assert progress.get("version") == 1 and progress.get("indexPlanReady") is True, progress
        assert progress["metadata"]["description"] + progress["metadata"]["keywords"] > 0, "Expected existing tagged QA fixtures, not an untagged/generated profile"
        job_index = page.evaluate("() => window.__libraryProgressQA.jobs.findIndex(job => job.id === window.__libraryProgressQA.startedId)")
        job_card = panel.locator(".index-progress__job").nth(job_index)
        expect(job_card).to_contain_text("正在刷新素材库 / UCS 分类")
        assert "UCS 分类已更新" not in job_card.inner_text(), "UI declared refresh complete while the real facet response was held"
        expect(footer.locator(".index-progress__summary")).to_contain_text("正在刷新素材库 / UCS 分类")
        report["heldSummaryCounts"] = page.evaluate(GEOMETRY)["summaryCounts"]
        check_summary_counts(report["heldSummaryCounts"], progress)
        stages = job_card.locator(".index-progress__stages > li")
        stage_names = stages.locator(":scope > strong").all_text_contents()
        assert stage_names == ["发现文件", "提取文件信息", "准备模型", "生成向量", "UCS 分类", "保存索引", "界面刷新"], "Management page omitted full index stages"
        for stage in stages.all():
            stage.scroll_into_view_if_needed(timeout=remaining_ms(deadline))
            expect(stage).to_be_visible()
        report["indexPageStages"] = stage_names
        if any(progress[key]["failed"] for key in ("metadata", "vectors", "ucs")):
            expect(job_card).to_contain_text("已完成（部分失败）")
        job_card.scroll_into_view_if_needed()
        page.screenshot(path=str(qa / "04-awaiting-real-facets.png"), timeout=remaining_ms(deadline))
        report["noSyntheticCompletion"] = True
        page.evaluate("() => window.__libraryProgressQA.release()")
        expect(job_card).to_contain_text("UCS 分类已更新", timeout=remaining_ms(deadline))
        page.wait_for_function("""() => {
          const categories = window.__libraryProgressQA.held.result.categories;
          const options = [...document.querySelectorAll('select[aria-label="UCS 分类筛选"] option')].filter(option => option.value);
          return categories.length > 0 && options.length === categories.length && categories.every(category => options.some(option => option.value === category.catid && option.textContent.endsWith(`(${category.count})`)));
        }""", timeout=remaining_ms(deadline))
        if arguments.library_workspaces:
            report["resultFacetsAfterIndex"] = verify_refreshed_snapshot_facets(page, result_facet_scan_marker, report["snapshotBeforeIndex"], deadline)
        report["after"] = page.evaluate("() => window.__libraryProgressQA.snapshot()")
        check_snapshot(report["before"], report["after"], workbench_hidden=True)
        report["finalFacets"] = page.evaluate("() => [...document.querySelectorAll('select[aria-label=\"UCS 分类筛选\"] option')].map(option => ({value:option.value, text:option.textContent}))")
        report["categoriesChanged"] = report["baselineFacets"] != report["finalFacets"]
        if arguments.require_category_change:
            assert report["categoriesChanged"], "The supplied fixture did not demonstrate a changed category/count"
        report["finalIndexPage"] = page.evaluate(GEOMETRY)
        check_footer(report["finalIndexPage"])
        assert report["finalIndexPage"]["mainHidden"] and not report["finalIndexPage"]["mainVisible"], "Index refresh left the dedicated management page"
        check_summary_counts(report["finalIndexPage"]["summaryCounts"], progress)
        page.screenshot(path=str(qa / "05-refreshed-index-page.png"), timeout=remaining_ms(deadline))
        home.click()
        expect(page.locator("main.workspace")).to_be_visible()
        expect(index_workspace).not_to_be_visible()
        page.wait_for_function("() => { const bars = [...document.querySelectorAll('.result-categories')]; return bars.length > 0 && bars.every(element => element.getAttribute('aria-busy') === 'false'); }", timeout=remaining_ms(deadline))
        report["afterReturn"] = page.evaluate("() => window.__libraryProgressQA.snapshot()")
        check_snapshot(report["before"], report["afterReturn"])
        report["finalWorkbench"] = page.evaluate(GEOMETRY)
        check_geometry(report["finalWorkbench"])
        check_summary_counts(report["finalWorkbench"]["summaryCounts"], progress)
        report["refreshedWorkbenchLayouts"] = verify_workbench_layouts(page, qa, deadline, "06")
        for evidence in report["refreshedWorkbenchLayouts"]:
            check_summary_counts(evidence["layout"]["summaryCounts"], progress)
        check_snapshot(report["before"], page.evaluate("() => window.__libraryProgressQA.snapshot()"))
        report["finalSummary"] = footer.locator(".index-progress__summary").inner_text()
        report["calls"] = page.evaluate("() => window.__libraryProgressQA.calls")
        assert not page.evaluate("() => window.__libraryProgressQA.violations")
        starts = [call for call in report["calls"] if call["method"] == "start_scan"]
        assert len(starts) == 1 and Path(starts[0]["params"]["root"]).resolve() == Path(inputs["library"]["root_path"]).resolve()
        assert [call for call in report["calls"] if call["method"] in {"search", "preview"} and not call.get("qaRead")] == report["baselineCalls"], "Index refresh reran search or replaced the preview"
        report["uiChecksPassed"] = True
    except Exception:
        if page is not None:
            try:
                report["failureSnapshot"] = {"url": page.url, "alerts": page.get_by_role("alert").all_text_contents(),
                    "calls": page.evaluate("() => window.__libraryProgressQA?.calls ?? []")}
                page.screenshot(path=str(qa / "failure.png"), timeout=remaining_ms(deadline, 2000))
            except Exception:
                pass
        raise
    finally:
        try:
            browser.close()
        except Exception:
            pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--portable", type=Path)
    parser.add_argument("--profile", type=Path)
    parser.add_argument("--library-id")
    parser.add_argument("--query", help="Optional keyword query that includes the chosen library's first waveform fixture")
    parser.add_argument("--timeout", type=int, default=300, help="Whole verification deadline, 30-600 seconds")
    parser.add_argument("--require-category-change", action="store_true")
    parser.add_argument("--result-interactions", action="store_true", help="Check result keyboard navigation, Space and collapsed help using at least three matching QA files")
    parser.add_argument("--result-waveforms", action="store_true", help="Verify native thumbnails for exactly three matching fixtures, Chinese categories, audition and 1920x1024/1440x900/1280x900 layouts")
    parser.add_argument("--path-browse", action="store_true", help="Verify directory/library/all-resources clicks clear stale category/technical/query/parent scope using three owned fixtures")
    parser.add_argument("--library-workspaces", action="store_true", help="Preauthorize two unique QA groups using only the chosen three-audio fixture library or no members; verify CRUD, scope switching and exact result category chips; never open original-index import")
    parser.add_argument("--empty-history", action="store_true", help="Only in the prevalidated three-file QA profile: delete its test search roots through the UI, verify catalog fallback and empty-history reload; skip indexing tests")
    parser.add_argument("--player-controls", action="store_true", help="Three-fixture native player QA plus persistent .37/0 volume across two files, full/region channels, selected-row stop and reload; verify actual CORS-decoded WebAudio signal before a zero-output mute; restore original volume; no external drag/clipboard mutation; full indexing QA follows")
    parser.add_argument("--startup-timing-only", action="store_true", help="Measure fresh owned app launch to first observed real fixture row; no UI mutations, scans or reloads")
    parser.add_argument("--self-test", action="store_true")
    arguments = parser.parse_args()
    if arguments.self_test:
        return self_test()
    if not arguments.portable or not arguments.profile:
        parser.error("--portable and --profile are required; there is no default candidate or profile")
    if not 30 <= arguments.timeout <= 600:
        parser.error("--timeout must be between 30 and 600 seconds")
    if arguments.empty_history or arguments.startup_timing_only:
        if (arguments.empty_history and arguments.startup_timing_only) or any((arguments.player_controls, arguments.result_interactions, arguments.result_waveforms, arguments.library_workspaces, arguments.path_browse, arguments.require_category_change)):
            parser.error("--empty-history and --startup-timing-only are standalone verification modes")
    if os.name != "nt":
        parser.error("The owned hidden app launcher requires Windows")
    sys.stdout.reconfigure(encoding="utf-8")
    deadline = time.monotonic() + arguments.timeout
    inputs = prepare_inputs(arguments, deadline)
    import psutil
    from playwright.sync_api import sync_playwright

    for name in (".desktop-owner.lock", ".worker-owner.lock"):
        lease = inputs["profile"] / name
        if lease.exists():
            reject_link(lease)
            try:
                identifier = json.loads(lease.read_text(encoding="utf-8")).get("pid")
            except (ValueError, AttributeError):
                identifier = None
            if isinstance(identifier, int) and psutil.pid_exists(identifier):
                raise ValueError(f"QA profile may still be owned by PID {identifier}; refusing to start or kill it")
    qa = inputs["profile"] / ("library-progress-ui-" + uuid.uuid4().hex)
    qa.mkdir()
    temporary = qa / "temp"
    temporary.mkdir()
    environment = dict(os.environ, SFX_DESK_DATA_ROOT=str(inputs["profile"]), SFX_MODEL_ROOT=str(inputs["models"]),
        WEBVIEW2_USER_DATA_FOLDER=str(inputs["profile"] / "cache/webview"), PYTHONPATH="", PYTHONHOME="",
        TEMP=str(temporary), TMP=str(temporary), HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
        OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
    report = {"passed": False, "qaRoot": str(qa), "portable": str(inputs["portable"]), "profile": str(inputs["profile"]),
        "appSha256": sha256(inputs["executable"], deadline), "workerSha256": sha256(inputs["worker"], deadline),
        "sourceBefore": inputs["sourceBefore"], "library": inputs["library"], "timeoutSeconds": arguments.timeout,
        "scope": "one existing tagged QA library; muted paused transport; no production data or source writes",
        "playerControlsOptIn": arguments.player_controls,
        "audioEvidenceBoundary": "--mute-audio always; media muted except opt-in probes downstream of verified zero-gain output; PCM evidence is not audible listening",
        "libraryWorkspacesOptIn": arguments.library_workspaces,
        "harnessSha256": sha256(Path(__file__).resolve(), deadline),
        "workspaceHelperSha256": sha256(PROJECT / "scripts/verify_library_workspaces_qa.py", deadline),
        "overridePrecedence": "state.rs reads SFX_DESK_DATA_ROOT; portable.rs explicit root skips data-location.json; runtime health gate required",
        "startupCaveat": "Native initialization and normal startup may write this prevalidated isolated profile before the health RPC is available; no harness mutation precedes health identity verification."}
    owned = None
    try:
        with socket.socket() as reservation:
            reservation.bind(("127.0.0.1", 0))
            port = reservation.getsockname()[1]
        report["cdpPort"] = port
        environment["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = f"--remote-debugging-port={port} --remote-debugging-address=127.0.0.1 --mute-audio --disable-background-timer-throttling --disable-renderer-backgrounding"
        with (qa / "owned-app.log").open("w", encoding="utf-8") as log:
            try:
                owned = OwnedApp(inputs, environment, log, deadline)
                report["ownedAppPid"] = owned.process.pid
                with sync_playwright() as playwright:
                    ui_run(playwright, owned, port, inputs, arguments, qa, deadline, report)
            finally:
                if owned is not None:
                    report["cleanup"] = owned.close()
                    owned = None
        assert not report["cleanup"]["remainingOwnedPids"], report["cleanup"]
        assert not report["cleanup"]["deadlineExpired"] and not report["cleanup"]["monitorError"], report["cleanup"]
        report["passed"] = True
    except Exception as error:
        report["error"] = f"{type(error).__name__}: {error}"
    finally:
        if owned is not None:
            try:
                report["cleanup"] = owned.close()
            except Exception as error:
                report["cleanupError"] = str(error)
            report["passed"] = False
        try:
            report["sourceAfter"] = source_hashes(inputs["roots"], time.monotonic() + 30)
            report["sourceUnchanged"] = report["sourceAfter"] == inputs["sourceBefore"]
            if not report["sourceUnchanged"]:
                report["passed"] = False
        except Exception as error:
            report["sourceVerificationError"] = str(error)
            report["passed"] = False
        (qa / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"passed": report["passed"], "report": str(qa / "report.json"), "error": report.get("error")}, ensure_ascii=False), flush=True)
    return 0 if report["passed"] else 1


def self_test():
    import tempfile
    import unittest

    class SafetyTests(unittest.TestCase):
        def setUp(self):
            self.temporary = tempfile.TemporaryDirectory(prefix="progress-ui-selftest-", dir=PROJECT / ".cache")
            self.addCleanup(self.temporary.cleanup)
            self.root = Path(self.temporary.name)
            self.cache = self.root / ".cache"
            self.cache.mkdir()
            self.profile = self.cache / "qa"
            self.profile.mkdir()

        def test_owned_descendant(self):
            self.assertEqual(owned_path(self.profile, self.cache), self.profile)

        def test_parent_itself_is_not_a_profile(self):
            with self.assertRaises(ValueError):
                owned_path(self.cache, self.cache)

        def test_outside_paths_fail_closed(self):
            for path in (self.root, self.root / "personal-data", self.root / ".cache-sibling"):
                with self.subTest(path=path), self.assertRaises(ValueError):
                    owned_path(path, self.cache)

        def test_missing_profile_is_not_created(self):
            missing = self.cache / "missing"
            with self.assertRaises(ValueError):
                owned_path(missing, self.cache)
            self.assertFalse(missing.exists())

        def test_file_cannot_be_used_as_directory(self):
            source = self.profile / "file"
            source.write_bytes(b"fixture")
            with self.assertRaises(ValueError):
                owned_path(source, self.cache)

        def test_ambiguous_libraries_require_identifier(self):
            libraries = [{"id": "first"}, {"id": "second"}]
            with self.assertRaises(ValueError):
                choose_library(libraries)
            self.assertEqual(choose_library(libraries, "second"), libraries[1])
            with self.assertRaises(ValueError):
                choose_library(libraries, "missing")

        def test_health_identity_is_mandatory(self):
            models = self.root / "models"
            models.mkdir()
            check_health({"dataRoot": str(self.profile), "modelRoot": str(models)}, self.profile, models)
            with self.assertRaises(ValueError):
                check_health({"dataRoot": str(self.root), "modelRoot": str(models)}, self.profile, models)
            with self.assertRaises(ValueError):
                check_health({}, self.profile, models)

        def test_preview_volume_rejects_remount_and_channel_resets(self):
            self.assertTrue("check_preview_volume" in globals(), "Persistent volume validator is missing")
            snapshot = {"slider": .37, "stored": "0.37", "media": [
                {"label": label, "volume": .37, "muted": True}
                for label in ("音频预览", "选区音频预览")]}
            check_preview_volume(snapshot, .37)
            for field in ("slider", "stored", "media"):
                bad = json.loads(json.dumps(snapshot))
                if field == "media":
                    bad[field][1]["volume"] = 1
                else:
                    bad[field] = 1 if field == "slider" else "1"
                with self.subTest(field=field), self.assertRaises(AssertionError):
                    check_preview_volume(bad, .37)
            zero = {"slider": 0, "stored": "0", "media": [dict(item, volume=0) for item in snapshot["media"]]}
            check_preview_volume(zero, 0)
            with self.assertRaises(AssertionError):
                check_preview_volume({**zero, "media": []}, 0)

        def test_signal_requires_pcm_silent_output_and_completed_fade(self):
            self.assertTrue("check_player_signal" in globals(), "Actual WebAudio signal validator is missing")
            evidence = {"safe": True, "contextState": "running", "crossOrigin": "anonymous",
                "src": "http://asset.localhost/owned.wav", "volume": .37, "unmutedDuringProbe": True,
                "peak": .125, "outputPeak": 0, "muteGain": 0, "samples": 3, "sampleSpan": .02,
                "paused": True, "ended": False, "gain": 0, "contextTime": 1.03,
                "pauseMarker": 1, "calls": [
                    {"method": "linearRampToValueAtTime", "args": [1, .505], "at": .5},
                    {"method": "linearRampToValueAtTime", "args": [0, 1.005], "at": 1}],
                "pauseEvents": [{"contextTime": 1.02, "gain": 0}]}
            check_player_signal(evidence, .37)
            for patch in ({"peak": 0}, {"outputPeak": .01}, {"muteGain": 1}, {"safe": False},
                          {"crossOrigin": None}, {"samples": 0}, {"sampleSpan": 0},
                          {"unmutedDuringProbe": False}, {"paused": False}, {"ended": True},
                          {"gain": .2}, {"calls": []}, {"contextTime": 1},
                          {"pauseEvents": [{"contextTime": 1.001, "gain": .5}]}, {"peak": float("nan")}):
                with self.subTest(patch=patch), self.assertRaises(AssertionError):
                    check_player_signal({**evidence, **patch}, .37)
            check_player_signal({**evidence, "volume": 0, "peak": 0}, 0)
            with self.assertRaises(AssertionError):
                check_player_signal({**evidence, "volume": 0}, 0)

        def test_javascript_audio_route_is_fail_closed(self):
            script = "const install = (" + globals().get("PLAYER_AUDIO_INSTRUMENT", "() => null") + ");\n" + r"""
              const assert = require('node:assert/strict');
              class Param {
                value = 1;
                cancelScheduledValues() {}
                setValueAtTime(value) { this.value = value; return this; }
                linearRampToValueAtTime(value) { this.value = value; return this; }
              }
              class Node {
                constructor(context) { this.context = context; this.connections = []; }
                connect(target) { this.connections.push(target); return target; }
                disconnect(target) { this.connections = target ? this.connections.filter(item => item !== target) : []; }
              }
              class Gain extends Node { gain = new Param(); }
              class Analyser extends Node {
                fftSize = 256;
                getFloatTimeDomainData(buffer) { buffer.fill(this.testPeak ?? 0); }
              }
              class Media {
                muted = true; paused = false; ended = false; crossOrigin = 'anonymous'; volume = .37;
                src = 'http://asset.localhost/owned.wav'; currentSrc = this.src;
                listeners = {};
                closest() { return true; }
                getAttribute() { return '音频预览'; }
                addEventListener(name, callback) { this.listeners[name] = callback; }
                pause() { this.paused = true; this.listeners.pause?.(); }
              }
              class Context {
                state = 'running'; currentTime = 1; destination = new Node(this);
                createGain() { return new Gain(this); }
                createAnalyser() { return new Analyser(this); }
                createMediaElementSource() { return new Node(this); }
              }
              Object.assign(global, {AudioNode: Node, GainNode: Gain, HTMLMediaElement: Media,
                AudioContext: Context, window: global, document: {querySelectorAll: () => []}});
              const probe = install();
              assert.ok(probe?.ready, 'silent route instrumentation missing');
              const context = new Context(), media = new Media();
              assert.throws(() => probe.arm(media));
              assert.equal(media.muted, true);
              const source = context.createMediaElementSource(media), gain = context.createGain();
              source.connect(gain); assert.equal(gain.connect(context.destination), context.destination);
              const tap = gain.connections[0], mute = tap.connections[0], output = mute.connections[0];
              assert.ok(tap instanceof Analyser); assert.ok(mute instanceof Gain); assert.equal(mute.gain.value, 0);
              assert.ok(output instanceof Analyser); assert.deepEqual(output.connections, [context.destination]);
              assert.ok(!gain.connections.includes(context.destination));
              gain.gain.linearRampToValueAtTime(1, 1.005);
              assert.throws(() => probe.arm(media), 'paused=false is not proof the queued play/playing events have fired');
              media.listeners.playing();
              probe.arm(media); assert.equal(media.muted, false);
              tap.testPeak = .25; probe.sample(media); context.currentTime += .02; probe.sample(media);
              probe.markPause(media); gain.gain.linearRampToValueAtTime(0, context.currentTime + .005);
              context.currentTime += .02; media.pause();
              const evidence = probe.snapshot(media);
              assert.equal(evidence.peak, .25); assert.equal(evidence.outputPeak, 0);
              assert.equal(evidence.pauseEvents[0].gain, 0); assert.equal(evidence.calls.length, 2);
              probe.disarmAll(); assert.equal(media.muted, true);
              media.paused = false; mute.gain.value = .5;
              assert.throws(() => probe.arm(media)); assert.equal(media.muted, true);
              mute.gain.value = 0; media.crossOrigin = null;
              assert.throws(() => probe.arm(media)); assert.equal(media.muted, true);
              media.crossOrigin = 'anonymous'; gain.disconnect(context.destination);
              assert.equal(gain.connections.length, 0); assert.throws(() => probe.arm(media));
              gain.connect(context.destination); source.disconnect(gain);
              assert.throws(() => probe.arm(media)); assert.equal(media.muted, true);
              const other = new Context(), otherMedia = new Media(), otherSource = other.createMediaElementSource(otherMedia);
              otherSource.connect(other.destination);
              assert.throws(() => probe.arm(otherMedia)); assert.equal(otherMedia.muted, true);
              delete global.AudioNode;
              assert.equal(install().ready, false);
            """
            result = subprocess.run(["node", "-e", script], cwd=PROJECT, capture_output=True, text=True,
                                    encoding="utf-8", errors="replace", timeout=15,
                                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

        def test_volume_cleanup_restores_exact_key_without_other_storage_writes(self):
            script = "const restore = (" + globals().get("RESTORE_PREVIEW_VOLUME", "() => {}") + ");\n" + r"""
              const assert = require('node:assert/strict'), key = 'sfx-desk-preview-volume';
              const values = new Map([[key, '0.37'], ['unrelated', 'preserved']]);
              global.localStorage = {getItem: name => values.get(name) ?? null,
                setItem: (name, value) => values.set(name, value), removeItem: name => values.delete(name)};
              for (const original of [null, '0', '0.83', ' 0.50 ', 'invalid']) {
                values.set(key, '0.37'); restore({key, original});
                assert.equal(values.get(key) ?? null, original, 'restore the original raw setting, including absence');
                assert.equal(values.get('unrelated'), 'preserved');
              }
              assert.throws(() => restore({key: 'unrelated', original: null}));
            """
            result = subprocess.run(["node", "-e", script], cwd=PROJECT, capture_output=True, text=True,
                                    encoding="utf-8", errors="replace", timeout=15,
                                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

        def workbench_geometry(self, width=1440, height=900):
            def rectangle(left, top, wide, tall):
                return {"x": left, "y": top, "width": wide, "height": tall, "visible": True, "unclipped": True}

            player = rectangle(0, height - 220, width, 170)
            results = rectangle(206, 100, width - 532, height - 320)
            return {"viewport": {"width": width, "height": height}, "scrollWidth": width, "scrollHeight": height,
                    "footer": rectangle(0, height - 50, width, 50), "player": player, "results": results,
                    "mainHidden": False, "mainVisible": True, "management": [], "progressDialogs": 0,
                    "visibleProgressPanels": 0, "originalImportPanels": 0,
                    "regions": {"resource": rectangle(0, 100, 200, height - 320), "results": results,
                                "detail": rectangle(width - 320, 100, 320, height - 320), "player": player},
                    "history": {**rectangle(0, 140, 200, 200), "permanent": True, "compact": True,
                                "frame": rectangle(0, 140, 200, 210), "scroll": rectangle(0, 170, 200, 170),
                                "overflowY": "auto", "operationDisclosures": 0, "rows": [], "actions": []},
                    "selects": [{**rectangle(210, 120, 96, 28), "paddingTop": 3, "paddingBottom": 3,
                                 "borderTop": 1, "borderBottom": 1, "lineHeight": 18, "fontSize": 11}],
                    "categoryBars": [{**rectangle(206, 210, width - 532, 31), "overflowX": "auto", "busy": False, "textFits": True, "chips": []}],
                    "controls": [{**rectangle(210, 120, 80, 25), "label": "格式筛选", "disclosure": False}],
                    "tables": [{**rectangle(206, 250, width - 532, 300), "overflowX": "auto", "overflowY": "auto"}],
                    "summaryCounts": [{**rectangle(600 + index * 170, height - 30, 160, 20),
                                       "label": label, "text": text, "whiteSpace": "nowrap", "textFits": True}
                                      for index, (label, text) in enumerate([
                                          ("提取文件信息计数", "提取 3 / 3"), ("生成向量计数", "向量 3 / 3"), ("UCS 分类计数", "UCS 3 / 3")])]}

        def test_geometry_accepts_visible_workbench_at_all_sizes(self):
            for width, height in ((1920, 1024), (1440, 900), (1280, 900)):
                with self.subTest(width=width, height=height):
                    layout = self.workbench_geometry(width, height)
                    check_geometry(layout, json.loads(json.dumps(layout)))

        def test_geometry_rejects_clipped_select_text(self):
            layout = self.workbench_geometry()
            layout["selects"] = [{**layout["controls"][0], "height": 28, "paddingTop": 7,
                                  "paddingBottom": 7, "borderTop": 1, "borderBottom": 1,
                                  "lineHeight": 18, "fontSize": 11}]
            with self.assertRaises(AssertionError):
                check_geometry(layout)

        def test_geometry_rejects_history_operations_disclosure(self):
            layout = self.workbench_geometry()
            layout["history"]["operationDisclosures"] = 1
            with self.assertRaises(AssertionError):
                check_geometry(layout)

        def test_geometry_rejects_missing_or_pending_category_bar(self):
            layout = self.workbench_geometry()
            for bars in ([], [{**layout["categoryBars"][0], "busy": True}], [{**layout["categoryBars"][0], "unclipped": False}]):
                with self.subTest(bars=bars), self.assertRaises(AssertionError):
                    check_geometry({**layout, "categoryBars": bars})

        def test_geometry_rejects_clipping_disclosures_and_layout_shift(self):
            layout = self.workbench_geometry()
            for key in ("footer", "player", "results"):
                bad = json.loads(json.dumps(layout))
                bad[key]["y"] += 8
                with self.subTest(key=key), self.assertRaises(AssertionError):
                    check_geometry(layout, bad)
            for field, key, value in (("history", "permanent", False), ("history", "compact", False)):
                bad = json.loads(json.dumps(layout))
                bad[field][key] = value
                with self.subTest(key=key), self.assertRaises(AssertionError):
                    check_geometry(bad)
            for field, key, value in (("controls", "disclosure", True), ("controls", "unclipped", False),
                                      ("tables", "overflowY", "visible"), ("summaryCounts", "textFits", False),
                                      ("summaryCounts", "visible", False)):
                bad = json.loads(json.dumps(layout))
                bad[field][0][key] = value
                with self.subTest(field=field, key=key), self.assertRaises(AssertionError):
                    check_geometry(bad)
            bad = json.loads(json.dumps(layout))
            bad["regions"]["detail"]["unclipped"] = False
            with self.assertRaises(AssertionError):
                check_geometry(bad)
            bad = json.loads(json.dumps(layout))
            bad["history"]["frame"]["height"] += 8
            with self.assertRaises(AssertionError):
                check_geometry(layout, bad)

        def test_summary_counts_match_native_progress_and_unknown_totals(self):
            counts = self.workbench_geometry()["summaryCounts"]
            progress = {"indexPlanReady": True, "metadata": {"processed": 3, "total": 3},
                        "vectors": {"processed": 3, "total": 3}, "ucs": {"processed": 3, "total": 3}}
            check_summary_counts(counts, progress)
            with self.assertRaises(AssertionError):
                check_summary_counts(counts, {**progress, "ucs": {"processed": 2, "total": 3}})
            progress["indexPlanReady"] = False
            for count in counts[1:]:
                count["text"] = count["text"].replace("/ 3", "/ 待确认")
            check_summary_counts(counts, progress)
            progress["indexPlanReady"] = True
            progress["ucs"] = {"processed": 0, "total": 0}
            counts[1]["text"] = "向量 3 / 3"
            counts[2]["text"] = "UCS 0 / 0（无需处理）"
            check_summary_counts(counts, progress)
            with self.assertRaises(AssertionError):
                check_summary_counts(counts[:2], progress)

        def test_management_requires_hidden_mounted_main_not_popup(self):
            before = self.workbench_geometry()
            page = json.loads(json.dumps(before))
            page.update(mainHidden=True, mainVisible=False, visibleProgressPanels=1,
                        management=[{**before["results"], "name": "库与索引工作区", "overflowY": "auto"}])
            check_management_geometry(page, before, "库与索引工作区")
            for patch in ({"mainHidden": False}, {"mainVisible": True}, {"progressDialogs": 1},
                          {"management": []}, {"visibleProgressPanels": 0}, {"originalImportPanels": 1}):
                with self.subTest(patch=patch), self.assertRaises(AssertionError):
                    check_management_geometry({**page, **patch}, before, "库与索引工作区")

        def test_snapshot_detects_selection_and_order_changes(self):
            before = {"query": "draft", "rows": ["second", "first"], "selected": "first",
                      "audio": {"node": 1, "src": "fixture", "paused": True, "time": .125}}
            check_snapshot(before, dict(before))
            with self.assertRaises(AssertionError):
                check_snapshot(before, {**before, "rows": list(reversed(before["rows"]))})
            with self.assertRaises(AssertionError):
                check_snapshot(before, {**before, "selected": "second"})

        def test_hidden_tables_defer_only_scroll_comparison_until_return(self):
            before = {"query": "draft", "columns": [{"node": 1, "rows": ["first", "second"], "scroll": 64}],
                      "audio": {"node": 2, "src": "fixture", "paused": True, "time": .125}}
            hidden = json.loads(json.dumps(before))
            hidden["columns"][0]["scroll"] = 0
            check_snapshot(before, hidden, workbench_hidden=True)
            with self.assertRaises(AssertionError):
                check_snapshot(before, hidden)
            for patch in ({"rows": ["second", "first"]}, {"node": 3}):
                changed = {**hidden, "columns": [{**hidden["columns"][0], **patch}]}
                with self.subTest(patch=patch), self.assertRaises(AssertionError):
                    check_snapshot(before, changed, workbench_hidden=True)
            for patch in ({"paused": False}, {"time": .3}, {"src": "other"}, {"node": 3}):
                with self.subTest(patch=patch), self.assertRaises(AssertionError):
                    check_snapshot(before, {**hidden, "audio": {**hidden["audio"], **patch}}, workbench_hidden=True)

        def test_hashes_detect_source_changes_without_writing_sources(self):
            source = self.profile / "tagged.wav"
            source.write_bytes(b"tagged fixture")
            before = source_hashes([self.profile], time.monotonic() + 5)
            self.assertEqual(before[str(source)]["sha256"], hashlib.sha256(b"tagged fixture").hexdigest())
            source.write_bytes(b"changed fixture")
            self.assertNotEqual(before, source_hashes([self.profile], time.monotonic() + 5))

        def test_expired_hash_deadline_fails(self):
            with self.assertRaises(TimeoutError):
                source_hashes([self.profile], time.monotonic() - 1)

        def test_thumbnail_path_must_match_native_peaks(self):
            check_thumbnail_path([0, .25, .5], "M16.00,12.00V12.00M48.00,7.00V17.00M80.00,2.00V22.00")
            check_thumbnail_path([0], "M48.00,12.00V12.00")
            for peaks, path in [([], ""), ([1] * 97, "M48,2V22"), ([float("nan")], "M48,2V22"),
                                ([-1], "M48,2V22"), ([True], "M48,2V22"), ([.5], "M48,12V12"),
                                ([.5], "M48,2V22garbage")]:
                with self.subTest(peaks=peaks), self.assertRaises(AssertionError):
                    check_thumbnail_path(peaks, path)

        def test_result_columns_allow_central_scroll_not_page_overflow(self):
            layout = {"viewport": {"width": 1280, "height": 900}, "scrollWidth": 1280, "scrollHeight": 900,
                      "regions": {"resource": {"x": 0, "y": 40, "width": 200, "height": 660},
                                  "results": {"x": 206, "y": 40, "width": 748, "height": 660},
                                  "detail": {"x": 960, "y": 40, "width": 320, "height": 660},
                                  "player": {"x": 0, "y": 700, "width": 1280, "height": 170}},
                      "headers": [{"x": 237 + index * 100, "width": 100} for index in range(7)],
                      "rows": [{"visible": True, "cells": [{"x": 237 + index * 100, "width": 44} for index in range(7)]} for row in range(3)],
                      "table": {"clientWidth": 748, "scrollWidth": 780}}
            check_result_columns(layout)
            for field in ("scrollWidth", "scrollHeight"):
                bad = json.loads(json.dumps(layout))
                bad[field] += 10
                with self.subTest(field=field), self.assertRaises(AssertionError):
                    check_result_columns(bad)
            bad = json.loads(json.dumps(layout))
            bad["rows"][1]["cells"][2]["x"] += 8
            with self.assertRaises(AssertionError):
                check_result_columns(bad)

        def test_thumbnail_rpc_rejects_offscreen_or_wrong_scope(self):
            record = {"id": 7, "fileName": "owned.wav"}
            call = {"method": "waveform_thumbnail", "params": {"file_id": 7}, "settled": True,
                    "visibleRows": ["选择 owned.wav"], "scheduling": {"scope": "thumbnail", "generation": 1, "owner": "thumb-qa"},
                    "result": {"fileId": 7, "sourceIdentity": "a" * 64, "peaks": [.25], "duration": 1, "sampleRate": 48000, "channels": 1}}
            self.assertEqual(check_thumbnail_rpc(call, record), call["result"])
            for patch in ({"visibleRows": []}, {"error": "native failure"}, {"settled": False},
                          {"scheduling": {"scope": "preview"}}, {"params": {"file_id": 8}}):
                with self.subTest(patch=patch), self.assertRaises(AssertionError):
                    check_thumbnail_rpc({**call, **patch}, record)

    suite = unittest.TestSuite([unittest.defaultTestLoader.loadTestsFromTestCase(test_case) for test_case in (SafetyTests, WorkspaceQATests)])
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
