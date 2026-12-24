from pathlib import Path

from app import refresh_runner as runner
from app import resource_guard as guard


def test_pipeline_uses_separate_budgets_and_sync_precedes_statistics(monkeypatch):
    calls=[]
    monkeypatch.setattr(guard,'execute',lambda profile, limits, **kw: calls.append((profile,limits,kw)) or 0)
    monkeypatch.setattr(Path,'exists',lambda self: False)
    profiles=runner.refresh_profiles()
    assert runner.run_sequence(profiles)==0
    assert [p for p,_,_ in calls]==profiles
    assert profiles.index('sync_public') < profiles.index('daily_volume')
    assert all(limits.memory_mb==256 and limits.runtime_seconds==1800 for _,limits,_ in calls)
    assert 'refresh' not in profiles
    assert profiles[0]=='prepare'


def test_failed_export_cannot_sync_partial_output(monkeypatch):
    calls=[];alerts=[]
    def execute(profile, limits, **kwargs):
        calls.append(profile)
        return 1 if profile=='export_qiuzhao' else 0
    monkeypatch.setattr(guard,'execute',execute)
    monkeypatch.setattr(guard,'notify',lambda *args:alerts.append(args))
    assert runner.run_sequence(['export_qiuzhao','export_gongkao','sync_public'])==1
    assert calls==['export_qiuzhao']
    assert len(alerts)==1


def test_queue_retries_contention_without_claiming_success_or_raising_limits(monkeypatch):
    attempts=iter([75,75,0]);sleeps=[]
    monkeypatch.setattr(guard,'execute',lambda *a,**kw:next(attempts))
    monkeypatch.setattr(runner.time,'sleep',lambda seconds:sleeps.append(seconds))
    assert runner.run_stage('daily_volume')==0
    assert sleeps==[15,15]


def test_stats_timeout_still_attempts_guarded_digest(monkeypatch):
    calls=[];alerts=[]
    monkeypatch.setattr(runner,'QUEUE_TIMEOUT',0)
    monkeypatch.setattr(guard,'execute',lambda p,*a,**kw:calls.append(p) or 75)
    monkeypatch.setattr(guard,'notify',lambda *a:alerts.append(a))
    assert runner.run_sequence(['daily_volume','digest'])==75
    assert calls==['daily_volume','digest','digest'] and len(alerts)==2


def test_cancelled_stage_is_not_retried(monkeypatch):
    monkeypatch.setattr(guard,'execute',lambda *a,**kw:130)
    monkeypatch.setattr(guard,'notify',lambda *a:None)
    monkeypatch.setattr(runner.time,'sleep',lambda *a:(_ for _ in ()).throw(AssertionError('cancel must not retry')))
    assert runner.run_stage('export_qiuzhao')==130


def test_guard_exception_alerts_and_stops_without_sync(monkeypatch):
    alerts=[]
    def broken(*args,**kwargs):
        raise OSError('preflight unavailable')
    monkeypatch.setattr(guard,'execute',broken)
    monkeypatch.setattr(guard,'notify',lambda *a:alerts.append(a))
    assert runner.run_sequence(['export_qiuzhao','sync_public'])==1
    assert len(alerts)==1 and 'OSError' in alerts[0][1]


def test_statistics_failure_occurs_after_both_syncs(monkeypatch):
    calls=[]
    monkeypatch.setattr(guard,'execute',lambda p,*a,**kw:calls.append(p) or (1 if p=='daily_volume' else 0))
    monkeypatch.setattr(guard,'notify',lambda *a:None)
    assert runner.run_sequence(['sync_internal','sync_public','daily_volume','digest'])==1
    assert calls==['sync_internal','sync_public','daily_volume','digest']


def test_digest_does_not_wait_for_stats_headroom(monkeypatch):
    calls = []
    results = iter([75, 0, 0])
    monkeypatch.setattr(guard, 'execute', lambda p,*a,**kw: calls.append(p) or next(results))
    monkeypatch.setattr(runner.time, 'sleep', lambda seconds: None)
    assert runner.run_sequence(['daily_volume','digest']) == 0
    assert calls == ['daily_volume','digest','daily_volume']


def test_smaller_workers_preserve_host_reserve():
    for profile in runner.refresh_profiles() + ['talent']:
        limits = guard.stage_limits(profile, guard.Limits())
        assert limits.start_available_mb - limits.memory_mb >= 1280
        assert limits.memory_mb <= 256
        assert limits.stop_available_mb == 1024
    assert guard.stage_limits('digest', guard.Limits()).memory_mb == 96
    assert guard.stage_limits('sync_public', guard.Limits()) == guard.Limits()


def test_prepare_only_handles_incoming_and_all_worker_commands_are_explicit():
    script=(Path(__file__).parents[1]/'deploy/server/hot-gap-feishu-refresh').read_text(encoding='utf-8')
    assert '-m app.export_qiuzhao' not in script
    assert '-m app.sync_feishu' not in script
    assert 'exit 0' not in script.split('if [[ -f "$alert_incoming" ]]')[1].split('if [[ -f "$shasha_incoming" ]]')[0]
    for profile in runner.refresh_profiles()+['digest']:
        command=guard.unit_command(profile,'hot-gap-batch-test-123.service',guard.Limits())
        assert '--property=MemoryMax=256M' in command
        assert '--property=CPUQuota=20%' in command
        assert '--property=RuntimeMaxSec=1800s' in command


def test_captured_input_retry_preserves_export_dependencies_without_browsers():
    profiles=runner.publish_profiles()
    assert profiles[0]=='prepare'
    assert 'collect_gongkao' not in profiles and 'talent_refresh' not in profiles
    assert profiles.index('export_qiuzhao') < profiles.index('export_gongkao') < profiles.index('sync_internal')
    assert profiles.index('sync_public') < profiles.index('daily_volume')
