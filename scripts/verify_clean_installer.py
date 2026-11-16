import argparse
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import uuid
import winreg

from verify_clean_portable import launch_and_test


ROOT = Path(__file__).resolve().parents[1]
APP_ID = "{43C3A42A-4E77-4D38-9174-132995571B28}_is1"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--installer", required=True, type=Path)
    parser.add_argument("--payload", required=True, type=Path)
    parser.add_argument("--install-root", type=Path)
    args = parser.parse_args()
    installer, payload = args.installer.resolve(strict=True), args.payload.resolve(strict=True)
    assert installer.is_relative_to(ROOT / "releases") and payload.is_relative_to(ROOT / "releases")
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\" + APP_ID):
            raise RuntimeError("An installed user copy exists; refusing to replace its uninstall registration")
    except FileNotFoundError:
        pass
    token = uuid.uuid4().hex[:12]
    qa = ROOT / ".cache" / ("clean-installer-qa-" + token)
    qa.mkdir()
    install_root = (args.install_root or Path(os.environ["LOCALAPPDATA"])).resolve(strict=True)
    destination = install_root / ("SFX-Installer-QA-" + token)
    assert not destination.exists() and destination.parent == install_root
    assert not str(destination).startswith('\\\\')
    report = {"scope": "Same host, isolated installation, not a clean VM", "destination": str(destination), "passed": False}
    spec = importlib.util.spec_from_file_location("packager", ROOT / "scripts/package-clean-portable.py")
    packager = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(packager)
    manifest = packager.verify(payload)
    startup = subprocess.STARTUPINFO()
    startup.dwFlags = subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = 0
    try:
        guarded = qa / 'configured-installation'
        guarded.mkdir()
        configured_profile = guarded / 'data-location.json'
        configured_profile.write_text('{"version":1,"dataRoot":"E:/preserve-only-test"}', encoding='utf-8')
        rejected = subprocess.run([str(installer), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/NOICONS", "/TASKS=",
                                   "/DIR=" + str(guarded), "/LOG=" + str(qa / "configured-profile-rejected.log")],
                                  timeout=120, startupinfo=startup, creationflags=subprocess.CREATE_NO_WINDOW)
        assert rejected.returncode != 0
        assert configured_profile.read_text(encoding='utf-8') == '{"version":1,"dataRoot":"E:/preserve-only-test"}'
        assert not (guarded / 'SFX Desk Personal.exe').exists()
        report['configuredProfileOverwriteRejected'] = True
        install = subprocess.run([str(installer), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/NOICONS", "/TASKS=",
                                  "/DIR=" + str(destination), "/LOG=" + str(qa / "install.log")],
                                 timeout=900, startupinfo=startup, creationflags=subprocess.CREATE_NO_WINDOW)
        assert install.returncode == 0, install.returncode
        assert not (destination / "data").exists()
        for entry in manifest["files"]:
            assert packager.digest(destination / entry["path"]) == entry["sha256"], entry["path"]
        report["installedFileHashesVerified"] = len(manifest["files"])
        (qa / "invalid-original-config.json").write_text("invalid config must not be read")
        report["firstRun"] = launch_and_test(destination, qa, "installed", True, True, cpu_only=True)
        upgrade_sentinel = destination / "data" / "upgrade-preserve.txt"
        upgrade_sentinel.write_text(token, encoding="utf-8")
        repair = subprocess.run([str(installer), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/NOICONS", "/TASKS=",
                                 "/DIR=" + str(destination), "/LOG=" + str(qa / "repair-install.log")],
                                timeout=900, startupinfo=startup, creationflags=subprocess.CREATE_NO_WINDOW)
        assert repair.returncode == 0, repair.returncode
        assert upgrade_sentinel.read_text(encoding="utf-8") == token
        report["repairInstallPreservesUserData"] = True
        report["restart"] = launch_and_test(destination, qa, "restart", False, True)
        from verify_network_package import scan
        gpu_result, gpu_snapshot = scan(destination, qa / 'synthetic-library', qa / 'installed-worker-gpu', 2,
                                        shared_model_root=destination / 'resources/models')
        report['installedWorkerIngestion'] = {key: value for key, value in gpu_result.items() if key != 'samples'}
        runtime_log = (qa / 'installed-worker-gpu/worker.log').read_text(encoding='utf-8', errors='replace')
        report['installedWorkerCudaProviderConfirmed'] = "CLAP audio actual providers: ['CUDAExecutionProvider'" in runtime_log
        sentinel = destination / "data" / "uninstall-preserve.txt"
        sentinel.write_text("user-created data must survive uninstall", encoding="utf8")
        uninstaller = destination / "unins000.exe"
        assert uninstaller.resolve().parent == destination.resolve() and uninstaller.is_file()
        uninstall = subprocess.run([str(uninstaller), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/LOG=" + str(qa / "uninstall.log")],
                                   timeout=300, startupinfo=startup, creationflags=subprocess.CREATE_NO_WINDOW)
        assert uninstall.returncode == 0, uninstall.returncode
        assert not (destination / "SFX Desk Personal.exe").exists()
        assert sentinel.read_text(encoding="utf8") == "user-created data must survive uninstall"
        assert (destination / "data/app.sqlite3").is_file()
        report["uninstallPreservesUserData"] = True
        packager.verify(payload)
        report["deliveredPayloadStillClean"] = True
        report["passed"] = True
    except Exception as error:
        report["error"] = repr(error)
        raise
    finally:
        (qa / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
        print(json.dumps({"passed": report["passed"], "report": str(qa / "report.json")}), flush=True)


if __name__ == "__main__":
    main()
