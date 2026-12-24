"""Fail-closed resource isolation for noninteractive S1 recruitment batches."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import uuid
from dataclasses import asdict, dataclass, replace
from pathlib import Path

ROOT = Path('/opt/hot-gap-aggregator')
MIB = 1024 * 1024
GIB = 1024 * MIB


def production_cli_guard(profile: str) -> int | None:
    """Direct production CLI runs receive the same limits as scheduled runs."""
    if Path(__file__).resolve().parents[1] != ROOT or os.environ.get('HOT_GAP_RESOURCE_GUARDED') == '1':
        return None
    if sys.argv[1:]:
        raise SystemExit('Direct production options require the guarded refresh; refusing unbounded fallback')
    return execute(profile, Limits())


@dataclass(frozen=True)
class Limits:
    memory_mb: int = 256
    start_available_mb: int = 1536
    stop_available_mb: int = 1024
    start_disk_gb: int = 10
    stop_disk_gb: int = 8
    runtime_seconds: int = 1800


def stage_limits(profile: str, limits: Limits, available: int | None = None) -> Limits:
    # Preserve at least the same host headroom even at the cgroup hard cap.
    cap = {'digest': 96, 'portals': 96, 'talent': 96,
           'talent_refresh': 96, 'capture_codefather': 96, 'daily_volume': 208,
           'prepare': 192, 'collect_xiaozhaoya': 176,
           'export_gongkao': 176, 'enrich_gongkao': 176}.get(profile)
    reserve = max(1280, limits.start_available_mb - limits.memory_mb)
    if available is not None and available < limits.start_available_mb:
        minimum = {'collect_gongkao': 216, 'export_qiuzhao': 216,
                   'sync_internal': 224, 'sync_public': 224}.get(profile)
        if minimum is not None:
            # Never borrow host headroom. Shrink the actual cgroup or wait.
            cap = max(minimum, (available - reserve) // 8 * 8)
    if cap is None or cap >= limits.memory_mb:
        return limits
    return replace(limits, memory_mb=cap, start_available_mb=reserve + cap)


def available_mb(text: str) -> int:
    for line in text.splitlines():
        if line.startswith('MemAvailable:'):
            return int(line.split()[1]) // 1024
    raise ValueError('MemAvailable is missing; refusing batch')


def gate(memory_mb: int, disk_bytes: int, limits: Limits, *, running: bool = False) -> str:
    memory_floor = limits.stop_available_mb if running else limits.start_available_mb
    disk_floor = limits.stop_disk_gb if running else limits.start_disk_gb
    if memory_mb < memory_floor:
        return f'available memory {memory_mb}MiB below reserved floor {memory_floor}MiB'
    if disk_bytes < disk_floor * GIB:
        return f'free disk below reserved floor {disk_floor}GiB'
    return ''


def command_for(profile: str) -> list[str]:
    python = str(ROOT / '.venv/bin/python')
    commands = {
        'refresh': ['/bin/bash', '/usr/local/sbin/hot-gap-feishu-refresh'],
        'talent': ['/usr/bin/flock', '-w', '5', '/run/lock/hot-gap-feishu-sync.lock',
                   python, '-m', 'app.capture_talent_centers', '--notify-failures'],
        'export_qiuzhao': [python, '-m', 'app.export_qiuzhao'],
        'export_gongkao': [python, '-m', 'app.export_gongkao'],
        'enrich_gongkao': [python, '-m', 'app.pipeline.gongkao_enrich'],
        'sync_internal': [python, '-m', 'app.sync_feishu'],
        'sync_public': [python, '-m', 'app.sync_feishu_public'],
        'daily_volume': [python, '-m', 'app.daily_volume'],
        'daily': ['/bin/bash', '/usr/local/sbin/hot-gap-daily-volume'],
        'prepare': ['/usr/bin/env', 'HOT_GAP_FEISHU_LOCKED=1',
                    '/bin/bash', '/usr/local/sbin/hot-gap-feishu-refresh'],
        'collect_xiaozhaoya': [python, '-m', 'app.collect_xiaozhaoya'],
        'collect_gongkao': [python, '-m', 'app.collect_gongkao'],
        'capture_codefather': [python, '-m', 'app.capture_codefather'],
        'talent_refresh': [python, '-m', 'app.capture_talent_centers', '--min-hours', '20', '--notify-failures'],
        'portals': [python, '-m', 'app.recruitment_portals', '--output', '/var/www/hot-gap/data/portals.json'],
        'digest': [python, '-m', 'app.notify_gongkao_digest'],
        'smoke': [python, '-c', "import time; print('guard smoke OK', flush=True); time.sleep(5)"],
        # Fixed, tiny acceptance workload. Never accepts arbitrary shell commands.
        'containment_test': [python, '-c', "bytearray(96 * 1024 * 1024)"],
    }
    return commands[profile]


def unit_command(profile: str, unit: str, limits: Limits) -> list[str]:
    if not unit.startswith('hot-gap-batch-') or not unit.endswith('.service'):
        raise ValueError('not a dedicated HotGap batch unit')
    return [
        '/usr/bin/systemd-run', '--quiet', '--wait', '--pipe', '--collect',
        '--service-type=exec', f'--unit={unit}', f'--working-directory={ROOT}',
        '--setenv=HOT_GAP_RESOURCE_GUARDED=1',
        '--setenv=GONGKAO_DISABLE_SEEDS=true',
        '--property=MemoryAccounting=yes', f'--property=MemoryMax={limits.memory_mb}M',
        f'--property=MemoryHigh={limits.memory_mb}M', '--property=MemorySwapMax=0',
        '--property=CPUQuota=20%', '--property=CPUWeight=10', '--property=IOWeight=10',
        '--property=Nice=15', '--property=TasksMax=64', '--property=OOMPolicy=kill',
        '--property=KillMode=control-group', '--property=TimeoutStopSec=5s',
        f'--property=RuntimeMaxSec={limits.runtime_seconds}s', *command_for(profile),
    ]


def notify(profile: str, reason: str) -> None:
    """One alert per profile/reason/date; notification failures remain visible."""
    try:
        from dotenv import load_dotenv
        from app.capture_monitor import notify_refresh_failure
        load_dotenv(ROOT / '.env')
        date_key = time.strftime('%Y-%m-%d')
        path = Path('/var/lib/hot-gap/batch-resource-alerts.json')
        previous = json.loads(path.read_text()) if path.exists() else {}
        key = profile + ':' + reason.split(' ', 2)[0]
        if previous.get(key) == date_key:
            return
        providers = notify_refresh_failure(
            'HotGap 批处理已受控停止',
            f'任务：{profile}\n原因：{reason}\n保留已发布快照；请查看批处理日志。',
            record_path=Path('/var/lib/hot-gap/refresh-failures.jsonl'),
        )
        if any(value == 'ok' for value in providers.values()):
            previous[key] = date_key
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_suffix('.tmp')
            temporary.write_text(json.dumps(previous))
            temporary.chmod(0o600)
            temporary.replace(path)
    except Exception as exc:
        print(json.dumps({'event': 'batch_guard_alert_failed', 'error_type': type(exc).__name__}), flush=True)


def execute(profile: str, limits: Limits, *, check_only: bool = False, alerts: bool = True) -> int:
    if profile in {'refresh', 'daily', 'publish'} and not check_only:
        from app.refresh_runner import run_workflow
        return run_workflow(profile)
    import fcntl
    if os.geteuid() != 0:
        raise PermissionError('batch isolation requires root; no unguarded fallback')
    controllers = Path('/sys/fs/cgroup/cgroup.controllers').read_text().split()
    if not {'memory', 'cpu'}.issubset(controllers):
        raise RuntimeError('cgroup v2 memory/cpu controllers required; no unguarded fallback')
    with Path('/run/lock/hot-gap-batch-resource.lock').open('w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print(json.dumps({'event': 'batch_guard', 'profile': profile, 'status': 'already_running'}), flush=True)
            if alerts and profile in {'daily', 'daily_volume'}:
                notify(profile, 'another protected batch is running; daily report was not sent')
            return 75
        memory = available_mb(Path('/proc/meminfo').read_text())
        limits = stage_limits(profile, limits, memory)
        disk = shutil.disk_usage('/var/www/hot-gap').free
        reason = gate(memory, disk, limits)
        if reason or check_only:
            print(json.dumps({'event': 'batch_guard', 'profile': profile,
                'status': 'skipped' if reason else 'ready', 'reason': reason,
                'available_mb': memory, 'disk_free_gb': round(disk / GIB, 2), 'limits': asdict(limits)}), flush=True)
            if reason and alerts and not check_only:
                notify(profile, reason)
            return 75 if reason else 0
        unit = f'hot-gap-batch-{profile.replace("_", "-")}-{uuid.uuid4().hex[:12]}.service'
        print(json.dumps({'event': 'batch_guard_start', 'profile': profile, 'unit': unit,
            'available_mb': memory, 'limits': asdict(limits)}), flush=True)
        interrupted = False

        def request_stop(signum, frame):
            nonlocal interrupted
            interrupted = True

        old_handlers = {sig: signal.signal(sig, request_stop) for sig in (signal.SIGTERM, signal.SIGINT)}
        process = None
        min_available = memory
        peak_worker = 0
        started = time.monotonic()
        try:
            process = subprocess.Popen(unit_command(profile, unit, limits))
            low_samples = 0
            while process.poll() is None:
                memory = available_mb(Path('/proc/meminfo').read_text())
                min_available = min(min_available, memory)
                disk = shutil.disk_usage('/var/www/hot-gap').free
                low = gate(memory, disk, limits, running=True)
                low_samples = low_samples + 1 if low else 0
                current = Path('/sys/fs/cgroup/system.slice') / unit / 'memory.current'
                try:
                    peak_worker = max(peak_worker, int(current.read_text()) // MIB)
                except (FileNotFoundError, ProcessLookupError):
                    pass
                if interrupted or low_samples >= 3 or time.monotonic() - started > limits.runtime_seconds + 10:
                    reason = 'interrupted' if interrupted else low or 'batch runtime limit exceeded'
                    # Only the UUID-named unit created above can be stopped here.
                    subprocess.run(['/usr/bin/systemctl', 'stop', unit], check=False, timeout=12)
                    break
                time.sleep(1)
            result = process.wait(timeout=15)
        finally:
            for sig, handler in old_handlers.items():
                signal.signal(sig, handler)
            if process is not None and process.poll() is None:
                subprocess.run(['/usr/bin/systemctl', 'stop', unit], check=False, timeout=12)
        # A user cancellation must end the workflow, not enter the resource
        # queue and restart the task fifteen seconds later.
        status = 130 if interrupted else 75 if reason else result
        print(json.dumps({'event': 'batch_guard_finished', 'profile': profile, 'unit': unit,
            'returncode': status, 'reason': reason, 'min_available_mb': min_available,
            'peak_worker_mb_sampled': peak_worker, 'elapsed_seconds': round(time.monotonic() - started, 1)}), flush=True)
        if status and alerts and profile != 'containment_test':
            notify(profile, reason or f'isolated batch exited {status}; memory/runtime limit or task failure')
        return status


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('profile', choices=['refresh', 'talent', 'export_qiuzhao', 'export_gongkao',
        'enrich_gongkao', 'sync_internal', 'sync_public', 'daily_volume', 'daily', 'smoke', 'containment_test',
        'prepare', 'collect_xiaozhaoya', 'collect_gongkao', 'capture_codefather', 'talent_refresh', 'portals', 'digest', 'publish'])
    parser.add_argument('--check-only', action='store_true')
    args = parser.parse_args()
    # Acceptance test uses a smaller cgroup; production cannot raise these limits via CLI/env.
    limits = Limits(memory_mb=64, runtime_seconds=15) if args.profile == 'containment_test' else Limits()
    return execute(args.profile, limits, check_only=args.check_only)


if __name__ == '__main__':
    raise SystemExit(main())
