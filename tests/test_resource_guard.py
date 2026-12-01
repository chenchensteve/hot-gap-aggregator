from dataclasses import replace

import pytest

from app.resource_guard import GIB, Limits, available_mb, gate, unit_command


def test_missing_or_insufficient_resource_evidence_stops_batch():
    with pytest.raises(ValueError):
        available_mb('MemFree: 2048000 kB')
    limits = Limits()
    assert available_mb('MemAvailable: 1572864 kB') == 1536
    assert gate(1535, 20 * GIB, limits)
    assert gate(2000, 10 * GIB - 1, limits)
    assert gate(1536, 10 * GIB, limits) == ''


def test_live_guard_reserves_a_gib_and_does_not_wait_for_swap_exhaustion():
    limits = Limits()
    assert gate(1023, 20 * GIB, limits, running=True)
    assert gate(1200, 8 * GIB - 1, limits, running=True)
    assert gate(1024, 8 * GIB, limits, running=True) == ''


def test_every_worker_uses_one_cgroup_with_hard_memory_swap_cpu_and_time_limits():
    command = unit_command('export_qiuzhao', 'hot-gap-batch-test-123.service', Limits())
    for flag in ['--property=MemoryMax=256M', '--property=MemoryHigh=192M',
                 '--property=MemorySwapMax=0', '--property=CPUQuota=20%',
                 '--property=KillMode=control-group', '--property=OOMPolicy=kill',
                 '--property=RuntimeMaxSec=1800s', '--property=TasksMax=64']:
        assert flag in command
    assert command[-2:] == ['-m', 'app.export_qiuzhao']
    assert '--setenv=HOT_GAP_RESOURCE_GUARDED=1' in command
    with pytest.raises(ValueError):
        unit_command('refresh', 'nginx.service', Limits())


def test_containment_acceptance_can_only_shrink_the_worker_budget():
    command = unit_command('containment_test', 'hot-gap-batch-test-456.service', replace(Limits(), memory_mb=64))
    assert '--property=MemoryMax=64M' in command
    assert command[-1] == 'bytearray(96 * 1024 * 1024)'


def test_direct_production_cli_cannot_fall_back_to_unrestricted_work(monkeypatch):
    from pathlib import Path
    import app.resource_guard as module
    monkeypatch.setattr(module, 'ROOT', Path(module.__file__).resolve().parents[1])
    monkeypatch.delenv('HOT_GAP_RESOURCE_GUARDED', raising=False)
    monkeypatch.setattr(module.sys, 'argv', ['export_qiuzhao'])
    monkeypatch.setattr(module, 'execute', lambda profile, limits: 75)
    assert module.production_cli_guard('export_qiuzhao') == 75
    monkeypatch.setattr(module.sys, 'argv', ['export_qiuzhao', '--data-dir', '/tmp/test'])
    with pytest.raises(SystemExit):
        module.production_cli_guard('export_qiuzhao')
    monkeypatch.setenv('HOT_GAP_RESOURCE_GUARDED', '1')
    assert module.production_cli_guard('export_qiuzhao') is None
