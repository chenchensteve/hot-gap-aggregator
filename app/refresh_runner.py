"""Serialize independently bounded production stages; never run data work here."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

ROOT = Path('/opt/hot-gap-aggregator')
QUEUE_TIMEOUT = 1800


def run_stage(profile: str, *, on_wait=None) -> int:
    from app.resource_guard import Limits, execute, notify
    started = time.monotonic()
    print(json.dumps({'event': 'workflow_stage_start', 'profile': profile}), flush=True)
    while True:
        try:
            status = execute(profile, Limits(), alerts=False)
        except Exception as exc:
            # Preflight/Popen failures also need an alert; do not log secret
            # environment values or retry an unknown exception as contention.
            print(json.dumps({'event': 'workflow_stage_exception', 'profile': profile,
                              'error_type': type(exc).__name__}), flush=True)
            notify(profile, f'guard exception {type(exc).__name__}; stage did not complete')
            return 1
        if status != 75:
            break
        if on_wait is not None:
            if on_wait() == 130:
                return 130
            on_wait = None
        if time.monotonic() - started >= QUEUE_TIMEOUT:
            break
        time.sleep(15)
    print(json.dumps({'event': 'workflow_stage_finished', 'profile': profile,
                      'returncode': status, 'elapsed_seconds': round(time.monotonic()-started, 1)}), flush=True)
    if status:
        notify(profile, f'workflow stage exited {status}; see per-stage batch log')
    return status


def run_sequence(profiles: list[str]) -> int:
    # Only statistics are optional for the group card. Never bypass a
    # failed import/export/sync, or resume a cancelled workflow.
    with_digest = profiles[-2:] == ['daily_volume', 'digest']
    for profile in (profiles[:-2] if with_digest else profiles):
        status = run_stage(profile)
        if status:
            return status
    if with_digest:
        sent = False

        def try_digest():
            nonlocal sent
            # A single guarded attempt. If the resource lock is busy, the
            # usual queued attempt after statistics remains available.
            from app.resource_guard import Limits, execute
            try:
                result = execute('digest', Limits(), alerts=False)
                sent = result == 0
                return result
            except Exception as exc:
                print(json.dumps({'event': 'digest_deferred', 'error_type': type(exc).__name__}), flush=True)

        volume = run_stage('daily_volume', on_wait=try_digest)
        if volume == 130 or sent:
            return volume
        digest = run_stage('digest')
        return volume or digest
    return 0


def refresh_profiles() -> list[str]:
    profiles = ['prepare']
    if Path(os.getenv('SITE_DATA_DIR', '/var/www/hot-gap/data'), 'xiaozhaoya.json').exists():
        profiles.append('collect_xiaozhaoya')
    return profiles + [
        'collect_gongkao', 'capture_codefather', 'talent_refresh',
        'export_qiuzhao', 'export_gongkao', 'portals', 'enrich_gongkao',
        'sync_internal', 'sync_public', 'daily_volume', 'digest',
    ]


def publish_profiles() -> list[str]:
    """Retry captured inputs without starting government/browser collection."""
    profiles = refresh_profiles()
    return profiles[:profiles.index('collect_gongkao')] + profiles[profiles.index('export_qiuzhao'):]


def run_workflow(profile: str) -> int:
    import fcntl
    from dotenv import load_dotenv
    load_dotenv(ROOT / '.env')
    os.chdir(ROOT)
    if profile == 'daily':
        # Existing cron owns the daily lock. Heavy phases still share the
        # global resource lock individually, and each gets a fresh cgroup.
        return run_sequence(['daily_volume', 'digest'])
    with Path('/run/lock/hot-gap-feishu-sync.lock').open('w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print(json.dumps({'event': 'workflow_busy', 'profile': profile}), flush=True)
            return 75
        return run_sequence(publish_profiles() if profile == 'publish' else refresh_profiles())
