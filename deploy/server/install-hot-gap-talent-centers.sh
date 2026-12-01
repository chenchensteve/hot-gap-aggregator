#!/usr/bin/env bash
set -Eeuo pipefail
project=/opt/hot-gap-aggregator
archive=/home/deploy/hot-gap-talent-centers.tar.gz
stage=$(mktemp -d /tmp/hot-gap-talent-centers.XXXXXX)
backup="$project/.deploy-backups/$(date +%Y%m%d-%H%M%S)-before-talent-centers"
installed=0
files=(app/resource_guard.py app/snapshot_reader.py app/capture_talent_centers.py app/export_qiuzhao.py app/export_gongkao.py app/daily_volume.py app/pipeline/gongkao_filter.py app/pipeline/qiuzhao_dedup.py app/pipeline/qiuzhao_capacity.py app/sync_feishu.py app/sync_feishu_public.py config/talent_centers.yaml)
snapshots=(server-talent-gongkao.json server-talent-jobs.json server-talent-status.json)
exec 8>/run/lock/hot-gap-batch-resource.lock
flock -w 5 8
exec 9>/run/lock/hot-gap-feishu-sync.lock
flock -w 5 9
install -d -m 700 "$backup"
tar -xzf "$archive" -C "$stage"
source_root="$stage/hot-gap-aggregator"
cd "$source_root"
sha256sum -c deploy/server/talent-centers.sha256
cd "$project"
# Refuse to overwrite any unrelated newer production fix.
STAGED_TALENT_ROOT="$source_root" .venv/bin/python - <<'PY'
import hashlib, os
from pathlib import Path
expected = {
    'app/pipeline/qiuzhao_capacity.py': '2212065f3ffb6e77523854c68f507239c0159f9fa9e2324c65766c8b879443e9',
    'app/export_qiuzhao.py': '2388de3f4a6ec40e081a3f4bffdc0306fb41fbfa5f0ac3426344366f7fdde381',
    'app/export_gongkao.py': 'e0615f293857bbbd20160b3778471479b26b0427b69bb011841404c08a65f287',
    'app/daily_volume.py': '813282174a0d8c552d38aa8099d243eb472062a342194d44b80f2beeca8b6e1c',
    'app/pipeline/gongkao_filter.py': '8f9f3d80b64dcd376e6579b55b339326eeef6bf03ff48e8444640f781769b52b',
    'app/sync_feishu.py': '4acf4e1197d5d220f74c5d6d73f9eb6510ff511bfd354a757d3ea2d54e14b949',
    'app/sync_feishu_public.py': '7b7b77b9764e9ba547822fec857cb2c5a4d8f7b8cccb6948e8b0ab5bce6ea030',
    'app/pipeline/qiuzhao_dedup.py': '4e578ab727867992bc6d33ec6810933e2292cbe386120e8f195e448aec1bb6f4',
}
for name, digest in expected.items():
    actual = Path(name).read_text()
    staged = Path(os.environ['STAGED_TALENT_ROOT'], name).read_text()
    allowed = {digest}
    if name == 'app/export_qiuzhao.py':
        allowed.add('c25e01408988de5e49c8d145e9cdb23321a03ab4cc06201005e20aecb9649f41')
    if name == 'app/daily_volume.py':
        allowed.add('6bae31ff8940d1057e6e3c995b7f6ea7b260bf8ba88a13c90fa3b46526464e38')
    if name == 'app/sync_feishu.py':
        allowed.add('3eb8734d039b06bb3a9dd2af65b83513b9c0146909b2489897a6033d32cec126')
    if name == 'app/pipeline/gongkao_filter.py':
        allowed.add('80bb87e033726c887d352b36627e5e6a9d5e760b992aefd375454631a036d809')
        allowed.add('44a0bc95ad7f634f08a9a1e5429f1339e63c0dd0cb590ea3edbb8d66b8b84790')
        allowed.add('293f7717cd9bcb88862b153baab2670d33a754295979c6fcd7458341f819ad57')
    if hashlib.sha256(actual.encode()).hexdigest() not in allowed and actual != staged:
        raise SystemExit('Production file changed; refusing overwrite: ' + name)
PY
for relative in "${files[@]}"; do
  [[ ! -f "$project/$relative" ]] || install -D -p "$project/$relative" "$backup/project/$relative"
done
install -D -p /usr/local/sbin/hot-gap-feishu-refresh "$backup/refresh"
[[ ! -f /usr/local/sbin/hot-gap-resource-guard ]] || install -p /usr/local/sbin/hot-gap-resource-guard "$backup/guard"
[[ ! -f /etc/cron.d/hot-gap-talent-centers ]] || install -p /etc/cron.d/hot-gap-talent-centers "$backup/cron"
install -p /etc/cron.d/hot-gap-daily-volume "$backup/daily-cron"
[[ ! -f /usr/local/sbin/hot-gap-daily-volume ]] || install -p /usr/local/sbin/hot-gap-daily-volume "$backup/daily-script"
for snapshot in "${snapshots[@]}"; do
  [[ ! -f "/var/www/hot-gap/data/$snapshot" ]] || install -D -p "/var/www/hot-gap/data/$snapshot" "$backup/snapshots/$snapshot"
done
cleanup() {
  status=$?
  if (( installed == 0 )); then
    for relative in "${files[@]}"; do
      if [[ -f "$backup/project/$relative" ]]; then
        install -D -o root -g root -m 644 "$backup/project/$relative" "$project/$relative"
      else
        rm -f -- "$project/$relative"
      fi
    done
    install -o root -g root -m 755 "$backup/refresh" /usr/local/sbin/hot-gap-feishu-refresh
    if [[ -f "$backup/guard" ]]; then
      install -o root -g root -m 755 "$backup/guard" /usr/local/sbin/hot-gap-resource-guard
    else
      rm -f -- /usr/local/sbin/hot-gap-resource-guard
    fi
    if [[ -f "$backup/cron" ]]; then
      install -o root -g root -m 644 "$backup/cron" /etc/cron.d/hot-gap-talent-centers
    else
      rm -f -- /etc/cron.d/hot-gap-talent-centers
    fi
    install -o root -g root -m 644 "$backup/daily-cron" /etc/cron.d/hot-gap-daily-volume
    if [[ -f "$backup/daily-script" ]]; then
      install -o root -g root -m 755 "$backup/daily-script" /usr/local/sbin/hot-gap-daily-volume
    else
      rm -f -- /usr/local/sbin/hot-gap-daily-volume
    fi
    for snapshot in "${snapshots[@]}"; do
      if [[ -f "$backup/snapshots/$snapshot" ]]; then
        install -o root -g root -m 644 "$backup/snapshots/$snapshot" "/var/www/hot-gap/data/$snapshot"
      else
        rm -f -- "/var/www/hot-gap/data/$snapshot"
      fi
    done
    echo "Deployment failed; restored $backup" >&2
  fi
  [[ "$stage" == /tmp/hot-gap-talent-centers.* ]] && rm -rf -- "$stage"
  exit "$status"
}
trap cleanup EXIT
for relative in "${files[@]}"; do
  install -D -o root -g root -m 644 "$source_root/$relative" "$project/$relative"
done
.venv/bin/python -m py_compile app/resource_guard.py app/snapshot_reader.py app/capture_talent_centers.py app/export_gongkao.py app/export_qiuzhao.py app/pipeline/qiuzhao_dedup.py app/daily_volume.py app/sync_feishu.py app/sync_feishu_public.py
install -o root -g root -m 755 "$source_root/deploy/server/hot-gap-resource-guard" /usr/local/sbin/hot-gap-resource-guard
install -o root -g root -m 755 "$source_root/deploy/server/hot-gap-feishu-refresh" /usr/local/sbin/hot-gap-feishu-refresh
install -o root -g root -m 644 "$source_root/deploy/server/hot-gap-talent-centers.cron" /etc/cron.d/hot-gap-talent-centers
install -o root -g root -m 755 "$source_root/deploy/server/hot-gap-daily-volume" /usr/local/sbin/hot-gap-daily-volume
install -o root -g root -m 644 "$source_root/deploy/server/hot-gap-daily-volume.cron" /etc/cron.d/hot-gap-daily-volume
sed -i 's/\r$//' /usr/local/sbin/hot-gap-feishu-refresh /usr/local/sbin/hot-gap-resource-guard /usr/local/sbin/hot-gap-daily-volume /etc/cron.d/hot-gap-talent-centers /etc/cron.d/hot-gap-daily-volume
bash -n /usr/local/sbin/hot-gap-feishu-refresh /usr/local/sbin/hot-gap-resource-guard /usr/local/sbin/hot-gap-daily-volume
installed=1
echo "Installed verified talent-centre collectors and shared cross-source export intake"
echo "Daily capture: 04:15 Asia/Shanghai; existing refresh exports/syncs and 07:00 broadcast preserved"
echo "No capture, export, sync, refresh, browser, service, private mailbox, public schema, or container was started"
echo "Backup: $backup"
