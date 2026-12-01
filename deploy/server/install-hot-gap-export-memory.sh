#!/usr/bin/env bash
set -Eeuo pipefail
project=/opt/hot-gap-aggregator
[[ -x /usr/local/sbin/hot-gap-resource-guard ]] || { echo 'Install the resource guard first' >&2; exit 1; }
exec 9>/run/lock/hot-gap-batch-resource.lock
flock -w 5 9
stage=$(mktemp -d /tmp/hot-gap-export-memory.XXXXXX)
backup="$project/.deploy-backups/$(date +%Y%m%d-%H%M%S)-before-export-memory"
installed=0
files=(app/export_qiuzhao.py app/pipeline/qiuzhao_dedup.py)
trap '[[ "$stage" == /tmp/hot-gap-export-memory.* ]] && rm -rf -- "$stage"' EXIT
tar -xzf /home/deploy/hot-gap-export-memory.tar.gz -C "$stage"
source_root="$stage/hot-gap-aggregator"
cd "$source_root"
sha256sum -c deploy/server/export-memory.sha256
cd "$project"
STAGED_EXPORT_ROOT="$source_root" .venv/bin/python - <<'PY'
import hashlib,os
from pathlib import Path
expected={'app/export_qiuzhao.py':'c25e01408988de5e49c8d145e9cdb23321a03ab4cc06201005e20aecb9649f41',
          'app/pipeline/qiuzhao_dedup.py':'4e578ab727867992bc6d33ec6810933e2292cbe386120e8f195e448aec1bb6f4'}
for relative,digest in expected.items():
    actual=Path(relative).read_text();staged=Path(os.environ['STAGED_EXPORT_ROOT'],relative).read_text()
    if hashlib.sha256(actual.encode()).hexdigest()!=digest and actual!=staged:
        raise SystemExit('Unexpected production file; refusing overwrite: '+relative)
PY
install -d -m 700 "$backup"
for path in "${files[@]}"; do install -D -p "$project/$path" "$backup/$path"; done
cleanup() {
  status=$?
  if (( installed == 0 )); then
    for path in "${files[@]}"; do install -D -m 644 "$backup/$path" "$project/$path"; done
    echo "Memory patch failed; restored $backup" >&2
  fi
  [[ "$stage" == /tmp/hot-gap-export-memory.* ]] && rm -rf -- "$stage"
  exit "$status"
}
trap cleanup EXIT
for path in "${files[@]}"; do install -D -m 644 "$source_root/$path" "$project/$path"; done
.venv/bin/python -m py_compile app/export_qiuzhao.py app/pipeline/qiuzhao_dedup.py
installed=1
echo 'Installed streaming export and bounded similarity cache; source fields and merge rules preserved'
echo 'No export, sync, service, cron, data file, or container was started or changed'
echo "Backup: $backup"
