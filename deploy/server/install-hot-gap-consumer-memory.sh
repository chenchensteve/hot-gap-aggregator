#!/usr/bin/env bash
set -Eeuo pipefail
project=/opt/hot-gap-aggregator
stage=$(mktemp -d /tmp/hot-gap-consumer-memory.XXXXXX)
backup="$project/.deploy-backups/$(date +%Y%m%d-%H%M%S)-before-consumer-memory"
installed=0
exec 8>/run/lock/hot-gap-batch-resource.lock
flock -w 5 8
# Reader first, then its consumers. Atomic renames keep in-flight jobs on their
# already-imported code; services and published JSON are never restarted/replaced.
files=(app/snapshot_reader.py app/resource_guard.py app/daily_volume.py app/pipeline/qiuzhao_capacity.py app/sync_feishu.py app/sync_feishu_public.py)
trap '[[ "$stage" == /tmp/hot-gap-consumer-memory.* ]] && rm -rf -- "$stage"' EXIT
tar -xzf /home/deploy/hot-gap-consumer-memory.tar.gz -C "$stage"
source_root="$stage/hot-gap-aggregator"
cd "$source_root"
sha256sum -c deploy/server/consumer-memory.sha256
cd "$project"
STAGED_CONSUMER_ROOT="$source_root" .venv/bin/python - <<'PY'
import hashlib,os
from pathlib import Path
expected={'app/pipeline/qiuzhao_capacity.py':'2212065f3ffb6e77523854c68f507239c0159f9fa9e2324c65766c8b879443e9',
          'app/snapshot_reader.py':'8502b846cf90c9b911056ed49f0135e320f8af46074531eba95f1e8604c7b488',
          'app/resource_guard.py':'e0568658faef0b2227b89390af886fa51b0433e1d5767c76adb480b2cd6644ee',
          'app/daily_volume.py':'6bae31ff8940d1057e6e3c995b7f6ea7b260bf8ba88a13c90fa3b46526464e38',
          'app/sync_feishu.py':'3eb8734d039b06bb3a9dd2af65b83513b9c0146909b2489897a6033d32cec126',
          'app/sync_feishu_public.py':'7b7b77b9764e9ba547822fec857cb2c5a4d8f7b8cccb6948e8b0ab5bce6ea030',
          '/etc/cron.d/hot-gap-daily-volume':'738c2dd161ab736e3235fdc4b6f3d718319193cf150fa9f51fdbb71285e87049'}
for name,digest in expected.items():
    actual=Path(name).read_text()
    relative='deploy/server/hot-gap-daily-volume.cron' if name.startswith('/etc/') else name
    staged=Path(os.environ['STAGED_CONSUMER_ROOT'],relative).read_text()
    accepted_previous_consumer = {
        'app/sync_feishu.py': 'e9c2cb2434ebd40ffed3962482108ead5ecb30f1a6a5a1af5e6340d24b603bb7',
        'app/sync_feishu_public.py': '30d09510a5fda0b649271446a70f9a6b7ae6cf9749669d1c1de6563645ac964f',
    }
    if hashlib.sha256(actual.encode()).hexdigest() not in {digest, accepted_previous_consumer.get(name)} and actual!=staged:
        raise SystemExit('Unexpected production file; refusing overwrite: '+name)
PY
install -d -m 700 "$backup"
for path in "${files[@]}"; do [[ ! -f "$project/$path" ]] || install -D -p "$project/$path" "$backup/$path"; done
install -p /etc/cron.d/hot-gap-daily-volume "$backup/daily-cron"
[[ ! -f /usr/local/sbin/hot-gap-daily-volume ]] || install -p /usr/local/sbin/hot-gap-daily-volume "$backup/daily-script"
cleanup() {
  status=$?
  if (( installed == 0 )); then
    for path in "${files[@]}"; do
      if [[ -f "$backup/$path" ]]; then install -D -m 644 "$backup/$path" "$project/$path"; else rm -f -- "$project/$path"; fi
    done
    install -m 644 "$backup/daily-cron" /etc/cron.d/hot-gap-daily-volume
    if [[ -f "$backup/daily-script" ]]; then install -m 755 "$backup/daily-script" /usr/local/sbin/hot-gap-daily-volume; else rm -f /usr/local/sbin/hot-gap-daily-volume; fi
  fi
  [[ "$stage" == /tmp/hot-gap-consumer-memory.* ]] && rm -rf -- "$stage"
  exit "$status"
}
trap cleanup EXIT
for path in "${files[@]}"; do .venv/bin/python -m py_compile "$source_root/$path"; done
for path in "${files[@]}"; do install -D -m 644 "$source_root/$path" "$project/$path.consumer-next"; mv -f -- "$project/$path.consumer-next" "$project/$path"; done
install -m 755 "$source_root/deploy/server/hot-gap-daily-volume" /usr/local/sbin/hot-gap-daily-volume
install -m 644 "$source_root/deploy/server/hot-gap-daily-volume.cron" /etc/cron.d/hot-gap-daily-volume
sed -i 's/\r$//' /usr/local/sbin/hot-gap-daily-volume /etc/cron.d/hot-gap-daily-volume
bash -n /usr/local/sbin/hot-gap-daily-volume
installed=1
echo 'Installed streaming consumers and guarded 07:00 daily broadcast; hard budget remains 256MiB'
echo 'No batch, service, refresh, database, published snapshot, or container was started/changed'
echo "Backup: $backup"
