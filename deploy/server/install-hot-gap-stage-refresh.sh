#!/usr/bin/env bash
set -Eeuo pipefail
project=/opt/hot-gap-aggregator
stage=$(mktemp -d /tmp/hot-gap-stage-refresh.XXXXXX)
backup="$project/.deploy-backups/$(date +%Y%m%d-%H%M%S)-before-stage-refresh"
installed=0
files=(app/refresh_runner.py app/resource_guard.py app/daily_volume.py app/pipeline/qiuzhao_dedup.py)
trap '[[ "$stage" == /tmp/hot-gap-stage-refresh.* ]] && rm -rf -- "$stage"' EXIT
exec 9>/run/lock/hot-gap-feishu-sync.lock
flock -w 5 9
exec 8>/run/lock/hot-gap-batch-resource.lock
flock -w 5 8
tar -xzf /home/deploy/hot-gap-stage-refresh.tar.gz -C "$stage"
source_root="$stage/hot-gap-aggregator"
cd "$source_root"
sha256sum -c deploy/server/stage-refresh.sha256
cd "$project"
STAGED_ROOT="$source_root" .venv/bin/python - <<'PY'
import hashlib,os,json
from pathlib import Path
source=Path(os.environ['STAGED_ROOT'])
expected=json.loads((source/'deploy/server/stage-refresh-baseline.json').read_text())
for name,digest in expected.items():
    target=Path(name) if name.startswith('/') else Path(name)
    staged=source/('deploy/server/hot-gap-feishu-refresh' if name.startswith('/') else name)
    if target.exists():
        actual=target.read_text()
        accepted=digest if isinstance(digest,list) else [digest]
        if hashlib.sha256(actual.encode()).hexdigest() not in accepted and actual!=staged.read_text():
            raise SystemExit('Unrecognized production change; refused overwrite: '+name)
    elif digest is not None:
        raise SystemExit('Missing production baseline: '+name)
PY
for relative in "${files[@]}"; do .venv/bin/python -m py_compile "$source_root/$relative"; done
bash -n "$source_root/deploy/server/hot-gap-feishu-refresh"
install -d -m 700 "$backup"
for relative in "${files[@]}"; do [[ ! -f "$project/$relative" ]] || install -D -p "$project/$relative" "$backup/$relative"; done
install -p /usr/local/sbin/hot-gap-feishu-refresh "$backup/refresh"
rollback() {
  status=$?
  if (( installed == 0 )); then
    for relative in "${files[@]}"; do
      if [[ -f "$backup/$relative" ]]; then install -D -m 644 "$backup/$relative" "$project/$relative"; else rm -f -- "$project/$relative"; fi
    done
    install -m 755 "$backup/refresh" /usr/local/sbin/hot-gap-feishu-refresh
    echo "Deployment failed; restored $backup" >&2
  fi
  [[ "$stage" == /tmp/hot-gap-stage-refresh.* ]] && rm -rf -- "$stage"
  exit "$status"
}
trap rollback EXIT
for relative in "${files[@]}"; do
  install -D -m 644 "$source_root/$relative" "$project/$relative.stage-next"
  mv -f -- "$project/$relative.stage-next" "$project/$relative"
done
install -m 755 "$source_root/deploy/server/hot-gap-feishu-refresh" /usr/local/sbin/hot-gap-feishu-refresh
sed -i 's/\r$//' /usr/local/sbin/hot-gap-feishu-refresh
installed=1
echo 'Installed per-stage guarded refresh and compact daily statistics'
echo '256MiB / zero swap / CPU20% / 1800s per heavy stage; headroom floors unchanged'
echo 'No cron time, service, database, container, or batch was changed/started'
echo "Backup: $backup"
