#!/usr/bin/env bash
set -Eeuo pipefail
project=/opt/hot-gap-aggregator
archive=/home/deploy/hot-gap-talent-centers.tar.gz
stage=$(mktemp -d /tmp/hot-gap-talent-centers.XXXXXX)
backup="$project/.deploy-backups/$(date +%Y%m%d-%H%M%S)-before-talent-centers"
installed=0
files=(app/capture_talent_centers.py app/export_qiuzhao.py app/export_gongkao.py app/daily_volume.py app/pipeline/gongkao_filter.py app/sync_feishu.py config/talent_centers.yaml)
snapshots=(server-talent-gongkao.json server-talent-jobs.json server-talent-status.json)
exec 9>/run/lock/hot-gap-feishu-sync.lock
flock -w 300 9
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
    'app/export_qiuzhao.py': '2388de3f4a6ec40e081a3f4bffdc0306fb41fbfa5f0ac3426344366f7fdde381',
    'app/export_gongkao.py': 'e0615f293857bbbd20160b3778471479b26b0427b69bb011841404c08a65f287',
    'app/daily_volume.py': '813282174a0d8c552d38aa8099d243eb472062a342194d44b80f2beeca8b6e1c',
    'app/pipeline/gongkao_filter.py': '8f9f3d80b64dcd376e6579b55b339326eeef6bf03ff48e8444640f781769b52b',
    'app/sync_feishu.py': '4acf4e1197d5d220f74c5d6d73f9eb6510ff511bfd354a757d3ea2d54e14b949',
}
for name, digest in expected.items():
    actual = Path(name).read_text()
    staged = Path(os.environ['STAGED_TALENT_ROOT'], name).read_text()
    allowed = {digest}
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
[[ ! -f /etc/cron.d/hot-gap-talent-centers ]] || install -p /etc/cron.d/hot-gap-talent-centers "$backup/cron"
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
    if [[ -f "$backup/cron" ]]; then
      install -o root -g root -m 644 "$backup/cron" /etc/cron.d/hot-gap-talent-centers
    else
      rm -f -- /etc/cron.d/hot-gap-talent-centers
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
.venv/bin/python -c 'import app.capture_talent_centers, app.export_gongkao, app.export_qiuzhao, app.daily_volume'
.venv/bin/python -m app.capture_talent_centers --notify-failures
install -o root -g root -m 755 "$source_root/deploy/server/hot-gap-feishu-refresh" /usr/local/sbin/hot-gap-feishu-refresh
install -o root -g root -m 644 "$source_root/deploy/server/hot-gap-talent-centers.cron" /etc/cron.d/hot-gap-talent-centers
sed -i 's/\r$//' /usr/local/sbin/hot-gap-feishu-refresh /etc/cron.d/hot-gap-talent-centers
bash -n /usr/local/sbin/hot-gap-feishu-refresh
installed=1
echo "Installed verified talent-centre collectors and shared cross-source export intake"
echo "Daily capture: 04:15 Asia/Shanghai; existing refresh exports/syncs and 07:00 broadcast preserved"
echo "No browser, service, private mailbox, public schema, or container was changed"
echo "Backup: $backup"
