import argparse
import hashlib
import json
from pathlib import Path
import zipfile


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def qualify_reports(reports):
    if len(reports) < 2:
        raise ValueError('Two independently ordered packaged comparisons are required')
    if {report.get('order') for report in reports} != {'ABBA', 'BAAB'}:
        raise ValueError('Both ABBA and BAAB orderings are required')
    for report in reports:
        if not report.get('passed') or not report.get('sourceSignaturesUnchanged') or report.get('elapsedReductionPercent', 0) < 3:
            raise ValueError('Packaged speed/source gate failed')
        runs = report.get('runs', [])
        if len(runs) != 4 or any(not run.get('rawBitParity') or not run.get('metadataUcsParity') or run.get('exitCode') != 0 for run in runs):
            raise ValueError('Packaged exact parity/exit gate failed')
    return True


def allowed_changes(baseline, candidate):
    if baseline.keys() != candidate.keys():
        raise ValueError('Dependency inventory changed; full upgrade required')
    changed = sorted(name for name in baseline if baseline[name] != candidate[name])
    if not changed or not set(changed) <= {'sfx-worker.exe', 'sfx-worker.pkg', '_internal/base_library.zip'}:
        raise ValueError('Unsupported dependency changes; full upgrade required')
    return changed


def qualify_baseline(checksum):
    supported = {'4830a92fcd395ab30d8b8d71f88da41a5a57abee9100bd001bcbaa03c78d0327',
                 '0858fd77ad6315c8c3dcba6cfdd4cc53b992c213cd2faa43b4e738c105ec606c'}
    if checksum not in supported:
        raise ValueError('Unsupported installed baseline')
    return True


def inventory(root):
    return {path.relative_to(root).as_posix(): digest(path) for path in root.rglob('*') if path.is_file()}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--baseline-worker', type=Path, required=True)
    parser.add_argument('--candidate-worker', type=Path, required=True)
    parser.add_argument('--models', type=Path, required=True)
    parser.add_argument('--reports', type=Path, nargs='+', required=True)
    parser.add_argument('--gpu-report', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    arguments = parser.parse_args()
    reports = [json.loads(path.read_text(encoding='utf-8')) for path in arguments.reports]
    qualify_reports(reports)
    gpu_report = json.loads(arguments.gpu_report.read_text(encoding='utf-8'))
    if not gpu_report.get('passed') or gpu_report.get('exitCode') != 0 or not gpu_report.get('pauseResume'):
        raise ValueError('Packaged pause/resume/exit acceptance is required')
    baseline = inventory(arguments.baseline_worker)
    candidate = inventory(arguments.candidate_worker)
    changed = allowed_changes(baseline, candidate)
    qualify_baseline(baseline.get('sfx-worker.pkg'))
    manifest = {'scope': 'Worker-only upgrade, not a clean installer', 'baselineFiles': baseline,
                'changedFiles': [{'path': 'resources/worker/' + name, 'baselineSha256': baseline[name], 'sha256': candidate[name]} for name in changed],
                'modelManifestSha256': digest(arguments.models / 'manifest.json'),
                'performanceReports': [{'path': str(path), 'sha256': digest(path), 'order': report.get('order'), 'meanSeconds': report['meanSeconds'], 'elapsedReductionPercent': report['elapsedReductionPercent']} for path, report in zip(arguments.reports, reports, strict=True)],
                'gpuAcceptance': str(arguments.gpu_report), 'dataIncluded': False, 'experimentalAheadEnabled': False}
    readme = '\n'.join(['SFX Desk Personal 扫描升级测试包', '',
        '本包是现有版本的 worker 升级，不是另一台电脑可独立安装的纯净版。',
        '仅适用于 manifest.json 记录的基线；程序和模型依赖必须一致。',
        '应用前先暂停扫描、正常关闭程序并备份 resources/worker。',
        '把 resources 文件夹合并到 SFX Desk Personal.exe 所在目录；不要覆盖、移动或删除 data 和原始音频。',
        f'本包替换 {len(changed)} 个程序文件；不自动开始扫描。已有索引不清空，模型、分析窗口、精度及检索排序不变。',
        '要回退时正常关闭程序，再恢复备份的 worker 程序文件。',
        '本包启用已验收的流水线、网络元数据并发及只读状态连接复用。失败的合并执行图、提前推理原型均不包含。',
        f'性能数字来自 {"/".join(sorted({str(report.get("files", "未知数量")) for report in reports}))} 个真实文件的独立完整入库，包含模型初始化；不保证所有库获得相同提升。',
        '尚需用户整库测试，不等于已完成百万文件或原生界面验收。', ''])
    arguments.output.parent.mkdir(parents=True, exist_ok=True)
    if arguments.output.exists():
        raise ValueError('Refusing to overwrite an existing release')
    with zipfile.ZipFile(arguments.output, 'x', compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('manifest.json', json.dumps(manifest, indent=2, ensure_ascii=False))
        archive.writestr('README.txt', readme)
        for name in changed:
            archive.write(arguments.candidate_worker / name, 'resources/worker/' + name)
    with zipfile.ZipFile(arguments.output) as archive:
        if archive.testzip() is not None:
            raise ValueError('ZIP CRC failed')
        for name in changed:
            if hashlib.sha256(archive.read('resources/worker/' + name)).hexdigest() != candidate[name]:
                raise ValueError('ZIP payload hash mismatch')
    checksum = digest(arguments.output)
    arguments.output.with_suffix('.zip.sha256').write_text(checksum + '  ' + arguments.output.name + '\n', encoding='utf-8')
    arguments.output.with_suffix('.manifest.json').write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding='utf-8')
    print(json.dumps({'archive': str(arguments.output), 'sha256': checksum, 'changed': changed, 'bytes': arguments.output.stat().st_size}), flush=True)


if __name__ == '__main__':
    main()
