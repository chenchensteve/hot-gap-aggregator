#!/usr/bin/env bash
set -Eeuo pipefail
project=/opt/hot-gap-aggregator
stage=$(mktemp -d /tmp/hot-gap-resource-guard.XXXXXX)
backup="$project/.deploy-backups/$(date +%Y%m%d-%H%M%S)-before-resource-guard"
installed=0
files=(app/resource_guard.py app/capture_talent_centers.py)
trap '[[ "$stage" == /tmp/hot-gap-resource-guard.* ]] && rm -rf -- "$stage"' EXIT
tar -xzf /home/deploy/hot-gap-resource-guard.tar.gz -C "$stage"
source_root="$stage/hot-gap-aggregator"
cd "$source_root"
sha256sum -c deploy/server/resource-guard.sha256
cd "$project"
STAGED_GUARD_ROOT="$source_root" .venv/bin/python - <<'PY'
import hashlib,os
from pathlib import Path
expected = {
    '/usr/local/sbin/hot-gap-feishu-refresh': ('bd8c9820537aef0402370122ba6ab66f8c71fa5424eb45301f23599d46e43af5', 'deploy/server/hot-gap-feishu-refresh'),
    '/opt/hot-gap-aggregator/app/capture_talent_centers.py': ('57f7d6ce36965dddc68d2d9b4f41b046d2c0086a6d309483b995c057d3614e42', 'app/capture_talent_centers.py'),
}
for name,(digest,relative) in expected.items():
    actual=Path(name).read_text()
    staged=Path(os.environ['STAGED_GUARD_ROOT'],relative).read_text()
    if hashlib.sha256(actual.encode()).hexdigest()!=digest and actual!=staged:
        raise SystemExit('Unexpected production refresh; refusing overwrite')
PY
install -d -m 700 "$backup"
for path in "${files[@]}"; do
  [[ ! -f "$project/$path" ]] || install -D -p "$project/$path" "$backup/project/$path"
done
install -D -p /usr/local/sbin/hot-gap-feishu-refresh "$backup/refresh"
[[ ! -f /usr/local/sbin/hot-gap-resource-guard ]] || install -p /usr/local/sbin/hot-gap-resource-guard "$backup/guard"
[[ ! -f /etc/cron.d/hot-gap-talent-centers ]] || install -p /etc/cron.d/hot-gap-talent-centers "$backup/cron"
rollback() {
  status=$?
  if (( installed == 0 )); then
    for path in "${files[@]}"; do
      if [[ -f "$backup/project/$path" ]]; then
        install -D -m 644 "$backup/project/$path" "$project/$path"
      else
        rm -f -- "$project/$path"
      fi
    done
    install -m 755 "$backup/refresh" /usr/local/sbin/hot-gap-feishu-refresh
    if [[ -f "$backup/guard" ]]; then install -m 755 "$backup/guard" /usr/local/sbin/hot-gap-resource-guard; else rm -f /usr/local/sbin/hot-gap-resource-guard; fi
    if [[ -f "$backup/cron" ]]; then install -m 644 "$backup/cron" /etc/cron.d/hot-gap-talent-centers; fi
    echo "Guard installation failed; restored $backup" >&2
  fi
  [[ "$stage" == /tmp/hot-gap-resource-guard.* ]] && rm -rf -- "$stage"
  exit "$status"
}
trap rollback EXIT
for path in "${files[@]}"; do install -D -m 644 "$source_root/$path" "$project/$path"; done
.venv/bin/python -m py_compile app/resource_guard.py app/capture_talent_centers.py
install -m 755 "$source_root/deploy/server/hot-gap-resource-guard" /usr/local/sbin/hot-gap-resource-guard
install -m 755 "$source_root/deploy/server/hot-gap-feishu-refresh" /usr/local/sbin/hot-gap-feishu-refresh
install -m 644 "$source_root/deploy/server/hot-gap-talent-centers.cron" /etc/cron.d/hot-gap-talent-centers
sed -i 's/\r$//' /usr/local/sbin/hot-gap-resource-guard /usr/local/sbin/hot-gap-feishu-refresh /etc/cron.d/hot-gap-talent-centers
bash -n /usr/local/sbin/hot-gap-resource-guard /usr/local/sbin/hot-gap-feishu-refresh
installed=1
echo "Installed fail-closed batch isolation; no batch or service was started"
echo "256MiB memory, zero swap, 20% CPU; start requires 1.5GiB available RAM and 10GiB disk"
echo "Existing refresh schedule and 07:00 broadcast preserved"
echo "Backup: $backup"
