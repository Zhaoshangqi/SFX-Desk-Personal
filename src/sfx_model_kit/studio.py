from __future__ import annotations

import json
import math
import os
import random
import re
import subprocess
import threading
import time
import uuid
from pathlib import Path

import numpy as np
import soundfile as sf

from .audio import resolve_ffmpeg
from .desktop_store import connect, digest, now

EFFECTS = {
    "lowpass": {"frequency": (20, 20000, 8000)},
    "highpass": {"frequency": (20, 20000, 80)},
    "eq": {"frequency": (20, 20000, 1000), "gain": (-24, 24, 0), "q": (.1, 10, 1)},
    "distortion": {"drive": (1, 30, 3)},
    "reverb": {"mix": (0, .9, .25), "size": (.1, 3, 1)},
    "distance": {"meters": (0, 1000, 5), "rolloff": (.1, 2, 1)},
    "adsr": {"attack": (0, 60, .01), "decay": (0, 60, .1), "sustain": (0, 1, .7), "release": (0, 60, .2)},
    "random": {"gainRange": (0, 12, 2), "panRange": (0, 1, .2)},
}


def number(value, name, minimum, maximum):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not minimum <= value <= maximum:
        raise ValueError(f"{name} must be between {minimum} and {maximum}")
    return float(value)


def validate_project(project):
    if not isinstance(project, dict) or project.get("version", 1) != 1:
        raise ValueError("Unsupported layer project version")
    name = str(project.get("name", "Untitled")).strip()[:120] or "Untitled"
    layers = project.get("layers", [])
    if not isinstance(layers, list) or len(layers) > 64:
        raise ValueError("A layer project supports at most 64 layers")
    output = {"version": 1, "name": name, "layers": [], "masterGainDb": number(project.get("masterGainDb", 0), "master gain", -60, 12),
              "sampleRate": int(number(project.get("sampleRate", 48000), "sample rate", 8000, 192000)),
              "channels": int(number(project.get("channels", 2), "channels", 1, 2)),
              "bitDepth": int(number(project.get("bitDepth", 24), "bit depth", 16, 32)),
              "tail": number(project.get("tail", 1), "tail", 0, 30), "limiter": bool(project.get("limiter", False)),
              "seed": int(number(project.get("seed", 1), "seed", 0, 2147483647))}
    for key in ("sampleRate", "bitDepth", "channels", "seed"):
        if project.get(key, output[key]) != output[key]:
            raise ValueError(f"{key} must be an integer")
    if output["bitDepth"] not in (16, 24, 32) or project.get("channels", 2) not in (1, 2):
        raise ValueError("Unsupported output bit depth or channel count")
    seen = set()
    for position, source in enumerate(layers):
        if not isinstance(source, dict):
            raise ValueError("Invalid layer")
        layer_id = str(source.get("id") or uuid.uuid4())
        if layer_id in seen or len(layer_id) > 100:
            raise ValueError("Layer IDs must be unique")
        seen.add(layer_id)
        file_id = source.get("fileId")
        if isinstance(file_id, bool) or not isinstance(file_id, int) or file_id <= 0:
            raise ValueError("Layer must reference an indexed audio file")
        layer = {"id": layer_id, "fileId": file_id, "name": str(source.get("name", f"Layer {position + 1}"))[:120],
                 "mute": bool(source.get("mute", False)), "solo": bool(source.get("solo", False)), "reverse": bool(source.get("reverse", False))}
        for key, minimum, maximum, default in (("offset", 0, 3600, 0), ("trimStart", 0, 3600, 0), ("gainDb", -60, 24, 0),
                                               ("pan", -1, 1, 0), ("speed", .25, 4, 1), ("pitch", -24, 24, 0),
                                               ("fadeIn", 0, 60, 0), ("fadeOut", 0, 60, 0), ("loops", 1, 32, 1)):
            layer[key] = number(source.get(key, default), key, minimum, maximum)
        if layer["loops"] != int(layer["loops"]):
            raise ValueError("Loop count must be an integer")
        layer["loops"] = int(layer["loops"])
        layer["trimEnd"] = None if source.get("trimEnd") is None else number(source["trimEnd"], "trimEnd", 0, 3600)
        if layer["trimEnd"] is not None and layer["trimEnd"] <= layer["trimStart"]:
            raise ValueError("Trim end must be after trim start")
        layer["effects"] = []
        effects = source.get("effects", [])
        if not isinstance(effects, list) or len(effects) > 16:
            raise ValueError("At most 16 effects are supported per layer")
        for effect in effects:
            if not isinstance(effect, dict):
                raise ValueError("Invalid effect")
            kind = effect.get("type")
            if kind not in EFFECTS:
                raise ValueError("Unsupported effect")
            normalized = {"type": kind, "bypass": bool(effect.get("bypass", False))}
            for key, (minimum, maximum, default) in EFFECTS[kind].items():
                normalized[key] = number(effect.get(key, default), key, minimum, maximum)
            layer["effects"].append(normalized)
        layer["automation"] = {}
        if not isinstance(source.get("automation", {}), dict):
            raise ValueError("Invalid automation")
        for parameter, bounds in (("gainDb", (-60, 24)), ("pan", (-1, 1))):
            points = source.get("automation", {}).get(parameter, [])
            if not isinstance(points, list) or len(points) > 100:
                raise ValueError("At most 100 automation points are supported")
            normalized = []
            for point in points:
                if not isinstance(point, list) or len(point) != 2:
                    raise ValueError("Automation points must be [seconds,value] pairs")
                normalized.append([number(point[0], "automation time", 0, 3600), number(point[1], parameter, *bounds)])
            normalized.sort(key=lambda point: point[0])
            if len({point[0] for point in normalized}) != len(normalized):
                raise ValueError("Automation times must be unique")
            layer["automation"][parameter] = normalized
        output["layers"].append(layer)
    return output


def automation_expression(points, fallback):
    if not points:
        return str(fallback)
    result = str(points[-1][1])
    for index in range(len(points) - 2, -1, -1):
        start, initial = points[index]
        end, final = points[index + 1]
        slope = (final - initial) / (end - start)
        result = f"if(lt(t,{end}),{initial}+(t-{start})*{slope},{result})"
    return f"if(lt(t,{points[0][0]}),{points[0][1]},{result})"


def tempo_filters(tempo):
    filters = []
    while tempo < .5:
        filters.append("atempo=0.5")
        tempo /= .5
    while tempo > 2:
        filters.append("atempo=2")
        tempo /= 2
    filters.append(f"atempo={tempo}")
    return filters


def layer_filters(layer, duration, sample_rate, seed):
    end = layer["trimEnd"] if layer["trimEnd"] is not None else duration
    end = min(end, duration)
    if end <= layer["trimStart"]:
        raise ValueError("Layer trim lies outside the source audio")
    trimmed_duration = end - layer["trimStart"]
    processed_duration = trimmed_duration * layer["loops"] / layer["speed"]
    if processed_duration + layer["offset"] > 3600:
        raise ValueError("Layer project exceeds the one-hour render limit")
    filters = [f"atrim=start={layer['trimStart']}:end={end}", "asetpts=PTS-STARTPTS", f"aresample={sample_rate}", "aformat=channel_layouts=stereo"]
    if layer["reverse"]:
        filters.append("areverse")
    if layer["loops"] > 1:
        filters.append(f"aloop=loop={layer['loops'] - 1}:size={max(1, round(trimmed_duration * sample_rate))}")
    ratio = 2 ** (layer["pitch"] / 12)
    if layer["pitch"]:
        filters.extend([f"asetrate={sample_rate * ratio}", f"aresample={sample_rate}"])
    filters.extend(tempo_filters(layer["speed"] / ratio))
    if layer["fadeIn"]:
        filters.append(f"afade=t=in:st=0:d={min(layer['fadeIn'], processed_duration)}")
    if layer["fadeOut"]:
        fade = min(layer["fadeOut"], processed_duration)
        filters.append(f"afade=t=out:st={processed_duration - fade}:d={fade}")
    randomizer = random.Random(f"{seed}:{layer['id']}")
    for effect in layer["effects"]:
        if effect["bypass"]:
            continue
        kind = effect["type"]
        if kind in ("lowpass", "highpass"):
            filters.append(f"{kind}=f={min(effect['frequency'], sample_rate * .49)}")
        elif kind == "eq":
            filters.append(f"equalizer=f={min(effect['frequency'], sample_rate * .49)}:t=q:w={effect['q']}:g={effect['gain']}")
        elif kind == "distortion":
            drive = effect["drive"]
            filters.append(f"aeval=exprs='tanh(val(0)*{drive})/tanh({drive})|tanh(val(1)*{drive})/tanh({drive})'")
        elif kind == "reverb":
            if effect["mix"] == 0:
                continue
            delays = "|".join(str(round(delay * effect["size"])) for delay in (29, 43, 71, 109, 163, 227))
            decays = "|".join(str(effect["mix"] * decay) for decay in (.65, .54, .43, .31, .22, .15))
            filters.append(f"aecho=1:0.8:{delays}:{decays}")
        elif kind == "distance":
            gain = (1 + effect["meters"]) ** -effect["rolloff"]
            frequency = min(sample_rate * .49, max(200, 20000 / (1 + effect["meters"] * .1)))
            filters.extend([f"volume={gain}", f"lowpass=f={frequency}"])
        elif kind == "adsr":
            attack = max(effect["attack"], .00001)
            decay = max(effect["decay"], .00001)
            release = min(max(effect["release"], .00001), processed_duration)
            sustain = effect["sustain"]
            envelope = f"if(lt(t,{attack}),t/{attack},if(lt(t,{attack + decay}),1-(1-{sustain})*(t-{attack})/{decay},{sustain}))*min(1,max(0,({processed_duration}-t)/{release}))"
            filters.append(f"volume='{envelope}':eval=frame")
        elif kind == "random":
            gain = 10 ** (randomizer.uniform(-effect["gainRange"], effect["gainRange"]) / 20)
            pan = randomizer.uniform(-effect["panRange"], effect["panRange"])
            filters.extend([f"volume={gain}", f"pan=stereo|c0={min(1, 1 - pan)}*c0|c1={min(1, 1 + pan)}*c1"])
    gain = automation_expression(layer["automation"]["gainDb"], layer["gainDb"])
    pan = automation_expression(layer["automation"]["pan"], layer["pan"])
    filters.append(f"volume='pow(10,({gain})/20)':eval=frame")
    filters.append(f"aeval=exprs='val(0)*min(1,1-({pan}))|val(1)*min(1,1+({pan}))'")
    filters.append(f"adelay={round(layer['offset'] * sample_rate)}S:all=1")
    return filters, processed_duration + layer["offset"]


class LayerStudio:
    def __init__(self, service):
        self.service = service
        self.lock = threading.RLock()
        self.thread = None
        self.cancelled = threading.Event()
        self.active_id = None
        with connect(service.database) as connection:
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS layer_projects(id TEXT PRIMARY KEY,name TEXT NOT NULL,project_json TEXT NOT NULL,revision INTEGER NOT NULL,updated_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS render_jobs(id TEXT PRIMARY KEY,project_id TEXT NOT NULL,state TEXT NOT NULL,request_json TEXT NOT NULL,result_json TEXT,error TEXT,created_at TEXT NOT NULL,updated_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS effect_presets(name TEXT PRIMARY KEY,effects_json TEXT NOT NULL,updated_at TEXT NOT NULL);
            """)
            if "revision" not in {row[1] for row in connection.execute("PRAGMA table_info(effect_presets)")}:
                connection.execute("ALTER TABLE effect_presets ADD COLUMN revision TEXT NOT NULL DEFAULT ''")
                for row in connection.execute("SELECT name FROM effect_presets").fetchall():
                    connection.execute("UPDATE effect_presets SET revision=? WHERE name=?", (str(uuid.uuid4()), row[0]))
            connection.execute("UPDATE render_jobs SET state='interrupted',error='应用在渲染完成前退出，请重新渲染' WHERE state IN ('running','cancelling')")

    def list_projects(self):
        with connect(self.service.database) as connection:
            return [dict(row) for row in connection.execute("SELECT id,name,revision,updated_at FROM layer_projects ORDER BY updated_at DESC")]

    def load(self, project_id):
        with connect(self.service.database) as connection:
            row = connection.execute("SELECT * FROM layer_projects WHERE id=?", (str(project_id),)).fetchone()
        if row is None:
            raise ValueError("Layer project does not exist")
        return {"id": row["id"], "revision": row["revision"], "project": json.loads(row["project_json"])}

    def save(self, project, project_id=None, expected_revision=0):
        normalized = validate_project(project)
        if project_id is not None:
            project_id = str(uuid.UUID(project_id))
        else:
            project_id = str(uuid.uuid4())
        with connect(self.service.database) as connection:
            for layer in normalized["layers"]:
                if not connection.execute("SELECT id FROM audio_files WHERE id=?", (layer["fileId"],)).fetchone():
                    raise ValueError("Layer references a missing index record")
            existing = connection.execute("SELECT revision FROM layer_projects WHERE id=?", (project_id,)).fetchone()
            payload = json.dumps(normalized, ensure_ascii=False)
            if existing:
                cursor = connection.execute("UPDATE layer_projects SET name=?,project_json=?,revision=revision+1,updated_at=? WHERE id=? AND revision=?",
                    (normalized["name"], payload, now(), project_id, expected_revision))
                if cursor.rowcount != 1:
                    raise ValueError("项目已被其他窗口更新，请重新载入，未覆盖现有项目")
                revision = expected_revision + 1
            else:
                if expected_revision != 0:
                    raise ValueError("Project revision is no longer available")
                if connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='personal_revision_highwater'").fetchone():
                    if connection.execute("SELECT 1 FROM personal_revision_highwater WHERE table_name='layer_projects' AND id=?", (project_id,)).fetchone():
                        raise ValueError("Project revision is no longer available; create a new project ID")
                revision = 1
                connection.execute("INSERT INTO layer_projects VALUES(?,?,?,?,?)", (project_id, normalized["name"], payload, revision, now()))
        return {"id": project_id, "revision": revision, "project": normalized}

    def delete_project(self, project_id, expected_revision):
        with self.lock, connect(self.service.database) as connection:
            connection.execute("BEGIN IMMEDIATE")
            if connection.execute("SELECT 1 FROM render_jobs WHERE project_id=? AND state IN ('running','cancelling')", (project_id,)).fetchone():
                raise ValueError("项目正在渲染，请等待完成或取消后再删除")
            cursor = connection.execute("DELETE FROM layer_projects WHERE id=? AND revision=?", (project_id, expected_revision))
            if cursor.rowcount != 1:
                raise ValueError("Project revision is no longer available; reload before deleting")
        return {"id": project_id, "deleted": True}

    def delete_effect_preset(self, name, expected_revision):
        with connect(self.service.database) as connection:
            cursor = connection.execute("DELETE FROM effect_presets WHERE name=? AND revision=?", (name, expected_revision))
            if cursor.rowcount != 1:
                raise ValueError("Preset revision is no longer available; reload before deleting")
        return self.presets()

    def presets(self, name=None, effects=None):
        with connect(self.service.database) as connection:
            if name is not None:
                validated = validate_project({"layers": [{"fileId": 1, "effects": effects}]})["layers"][0]["effects"]
                if not isinstance(name, str) or not name.strip() or len(name) > 100:
                    raise ValueError("Invalid preset name")
                connection.execute("INSERT INTO effect_presets(name,effects_json,updated_at,revision) VALUES(?,?,?,?) ON CONFLICT(name) DO UPDATE SET effects_json=excluded.effects_json,updated_at=excluded.updated_at,revision=excluded.revision", (name.strip(), json.dumps(validated), now(), str(uuid.uuid4())))
            return [{"name": row[0], "effects": json.loads(row[1]), "revision": row[2]} for row in connection.execute("SELECT name,effects_json,revision FROM effect_presets ORDER BY name")]

    def history(self):
        with connect(self.service.database) as connection:
            return [{**dict(row), "result": json.loads(row["result_json"]) if row["result_json"] else None} for row in connection.execute("SELECT id,project_id,state,result_json,error,created_at,updated_at FROM render_jobs ORDER BY created_at DESC,rowid DESC LIMIT 40")]

    def start(self, project_id, expected_revision, format="wav", stems=False, destination=None):
        with self.lock:
            if self.thread and self.thread.is_alive():
                raise ValueError("已有渲染任务，请等待完成或先取消")
            prepared = self.prepare(project_id, expected_revision, format, stems, destination)
            self.cancelled.clear()
            self.active_id = prepared[0]
            self.thread = threading.Thread(target=self.background, args=(prepared,), name="sfx-render", daemon=True)
            self.thread.start()
            return {"jobId": self.active_id, "state": "running"}

    def background(self, prepared):
        try:
            self.render_prepared(*prepared, cancellation=self.cancelled)
        except Exception:
            pass

    def cancel(self, job_id):
        with self.lock:
            if job_id != self.active_id:
                raise ValueError("渲染任务不在运行中")
            with connect(self.service.database) as connection:
                connection.execute("UPDATE render_jobs SET state='cancelling',updated_at=? WHERE id=? AND state='running'", (now(), job_id))
            self.cancelled.set()
        return {"jobId": job_id}

    def close(self):
        self.cancelled.set()
        if self.thread:
            self.thread.join(timeout=3)

    def render(self, project_id, expected_revision, format="wav", stems=False, destination=None):
        return self.render_prepared(*self.prepare(project_id, expected_revision, format, stems, destination))

    def prepare(self, project_id, expected_revision, format, stems, destination):
        with self.lock:
            return self._prepare(project_id, expected_revision, format, stems, destination)

    def _prepare(self, project_id, expected_revision, format, stems, destination):
        saved = self.load(project_id)
        if saved["revision"] != expected_revision:
            raise ValueError("Render request uses an outdated project revision")
        project = saved["project"]
        if format not in ("wav", "flac", "mp3", "aac"):
            raise ValueError("Unsupported render format")
        compressed_rates = {"mp3": {8000, 11025, 12000, 16000, 22050, 24000, 32000, 44100, 48000},
                            "aac": {8000, 11025, 12000, 16000, 22050, 24000, 32000, 44100, 48000, 64000, 88200, 96000}}
        if format in compressed_rates and project["sampleRate"] not in compressed_rates[format]:
            raise ValueError(f"{format.upper()} 不支持所选采样率，请选择 44100/48000 Hz，或改用 WAV/FLAC")
        active = [layer for layer in project["layers"] if not layer["mute"]]
        if any(layer["solo"] for layer in active):
            active = [layer for layer in active if layer["solo"]]
        if not active:
            raise ValueError("Project contains no audible layers")
        ffmpeg = resolve_ffmpeg()
        if not ffmpeg:
            raise FileNotFoundError("FFmpeg is missing")
        target = Path(destination).resolve() if destination else self.service.data_root / "exports"
        target.mkdir(parents=True, exist_ok=True)
        job_id = str(uuid.uuid4())
        request = {"project": project, "revision": expected_revision, "format": format, "stems": bool(stems), "destination": str(target)}
        with connect(self.service.database) as connection:
            connection.execute("BEGIN IMMEDIATE")
            current = connection.execute("SELECT revision FROM layer_projects WHERE id=?", (project_id,)).fetchone()
            if current is None or current[0] != expected_revision:
                raise ValueError("Render request uses an outdated project revision")
            connection.execute("INSERT INTO render_jobs(id,project_id,state,request_json,created_at,updated_at) VALUES(?,?,'running',?,?,?)", (job_id, project_id, json.dumps(request), now(), now()))
        return job_id, project_id, request, active, ffmpeg

    def render_prepared(self, job_id, project_id, request, active, ffmpeg, cancellation=None):
        project, expected_revision = request["project"], request["revision"]
        format, stems, target = request["format"], request["stems"], Path(request["destination"])
        cache = self.service.data_root / "cache/previews" / ("render-" + job_id)
        cache.mkdir(parents=True)

        def check_cancelled():
            if cancellation and cancellation.is_set():
                raise InterruptedError("渲染已取消")

        def execute(arguments):
            check_cancelled()
            with subprocess.Popen([str(ffmpeg), "-hide_banner", "-v", "error", "-nostdin", "-y", *arguments],
                    stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as process:
                deadline = time.monotonic() + 600
                try:
                    while True:
                        check_cancelled()
                        if time.monotonic() > deadline:
                            raise TimeoutError("单步渲染超过十分钟，已停止")
                        try:
                            _, errors = process.communicate(timeout=.2)
                            break
                        except subprocess.TimeoutExpired:
                            continue
                    if process.returncode:
                        raise RuntimeError(errors.decode("utf-8", errors="replace")[-3000:])
                finally:
                    if process.poll() is None:
                        process.kill()
                        process.communicate()

        def peak_and_frames(path):
            peak, frames = 0., 0
            with sf.SoundFile(path) as audio:
                for block in audio.blocks(blocksize=65536, dtype="float32", always_2d=True):
                    check_cancelled()
                    if not np.isfinite(block).all():
                        raise ValueError("Render produced invalid sample values")
                    peak = max(peak, float(np.max(np.abs(block))))
                    frames += len(block)
            if frames <= 0:
                raise ValueError("Render produced no audio")
            if peak > 1 and not (format == "wav" and project["bitDepth"] == 32):
                raise ValueError(f"渲染峰值 {20 * math.log10(peak):.1f} dBFS，超出整数格式范围；请降低总增益或开启限幅")
            return peak, frames

        master = f"volume={project['masterGainDb']}dB"
        if project["limiter"]:
            master += ",alimiter=limit=0.98:level=false:latency=true"
        created = []
        try:
            duration = 0.
            rendered_layers = []
            fingerprints = []
            for position, layer in enumerate(active):
                check_cancelled()
                source = self.service.file_path(layer["fileId"])
                stat = source.stat()
                fingerprints.append((source, stat.st_size, stat.st_mtime_ns))
                try:
                    info = sf.info(source)
                    source_duration = info.duration
                except (RuntimeError, sf.SoundFileError):
                    source_duration = self.service.preview(layer["fileId"])["duration"]
                filters, layer_end = layer_filters(layer, source_duration, project["sampleRate"], project["seed"])
                duration = max(duration, layer_end)
                output = cache / f"layer-{position}.wav"
                execute(["-i", str(source), "-vn", "-af", ",".join(filters), "-ar", str(project["sampleRate"]), "-ac", "2", "-c:a", "pcm_f32le", str(output)])
                rendered_layers.append(output)
            duration += project["tail"]
            mixed = cache / "preview.wav"
            inputs = [value for path in rendered_layers for value in ("-i", str(path))]
            graph = "".join(f"[{index}:a]" for index in range(len(active))) + f"amix=inputs={len(active)}:duration=longest:normalize=0,{master}"
            graph += f",apad,atrim=duration={duration}[mix]"
            execute([*inputs, "-filter_complex", graph, "-map", "[mix]", "-ar", str(project["sampleRate"]), "-ac", str(project["channels"]), "-c:a", "pcm_f32le", str(mixed)])
            peak, frames = peak_and_frames(mixed)
            outputs = [(project["name"], mixed)]
            if stems:
                for index, (layer, path) in enumerate(zip(active, rendered_layers)):
                    stem_path = cache / f"stem-{index}.wav"
                    execute(["-i", str(path), "-af", f"{master},apad,atrim=duration={duration}", "-ac", str(project["channels"]), "-c:a", "pcm_f32le", str(stem_path)])
                    peak_and_frames(stem_path)
                    outputs.append((f"{project['name']}_{index + 1}_{layer['name']}", stem_path))
            for name, source in outputs:
                stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")[:120] or "SFX"
                if stem.upper().split('.')[0] in {"CON", "PRN", "AUX", "NUL", *[f"COM{index}" for index in range(1, 10)], *[f"LPT{index}" for index in range(1, 10)]}:
                    stem = "SFX_" + stem
                extension = "m4a" if format == "aac" else format
                temporary = target / f".sfx-render-{uuid.uuid4()}.{extension}"
                codecs = {"wav": ["-c:a", {16: "pcm_s16le", 24: "pcm_s24le", 32: "pcm_f32le"}[project["bitDepth"]]],
                          "flac": ["-c:a", "flac", "-sample_fmt", "s16" if project["bitDepth"] == 16 else "s32"],
                          "mp3": ["-c:a", "libmp3lame", "-b:a", "320k"], "aac": ["-c:a", "aac", "-b:a", "256k"]}
                try:
                    execute(["-i", str(source), "-map_metadata", "-1", "-ar", str(project["sampleRate"]), *codecs[format], str(temporary)])
                    execute(["-i", str(temporary), "-f", "null", "-"])
                    for suffix in range(10000):
                        check_cancelled()
                        final = target / f"{stem}_render{'' if suffix == 0 else '_' + str(suffix)}.{extension}"
                        try:
                            os.link(temporary, final)
                            created.append({"path": str(final), "sha256": digest(final)})
                            break
                        except FileExistsError:
                            continue
                    else:
                        raise ValueError("No unused render filename")
                finally:
                    temporary.unlink(missing_ok=True)
            unchanged = all((path.stat().st_size, path.stat().st_mtime_ns) == (size, modified) for path, size, modified in fingerprints)
            if not unchanged:
                raise ValueError("源文件在渲染期间发生变化，请检查素材后重新渲染")
            check_cancelled()
            result = {"jobId": job_id, "projectId": project_id, "revision": expected_revision, "outputs": created,
                      "previewPath": str(mixed), "duration": frames / project["sampleRate"], "peak": peak, "sourceUnchanged": unchanged}
            with connect(self.service.database) as connection:
                connection.execute("UPDATE render_jobs SET state='completed',result_json=?,updated_at=? WHERE id=?", (json.dumps(result), now(), job_id))
            return result
        except Exception as error:
            with connect(self.service.database) as connection:
                connection.execute("UPDATE render_jobs SET state=?,error=?,result_json=?,updated_at=? WHERE id=?", ("cancelled" if isinstance(error, InterruptedError) else "failed", str(error), json.dumps({"outputs": created}), now(), job_id))
            raise
        finally:
            for pattern in ("layer-*.wav", "stem-*.wav"):
                for path in cache.glob(pattern):
                    path.unlink(missing_ok=True)
