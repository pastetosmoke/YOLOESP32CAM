#!/bin/bash
# ドアスコープ死活監視: カメラcapture + 必須コンテナを確認し、状態変化時にのみDiscord通知
set -u

BASE_DIR=${BASE_DIR:-$(cd "$(dirname "$0")" && pwd)}
STATE_FILE=${STATE_FILE:-$BASE_DIR/doorscope_watch.state}
LOG_FILE=${LOG_FILE:-$BASE_DIR/doorscope_watch.log}
ENV_FILE=${ENV_FILE:-$BASE_DIR/.env}
ALERT_REPEAT_SEC=${ALERT_REPEAT_SEC:-3600}
CAM_MIN_BYTES=${CAM_MIN_BYTES:-3000}

TS=$(date '+%Y-%m-%d %H:%M:%S')
NOW=$(date +%s)
WEBHOOK=$(grep -m1 '^DISCORD_WEBHOOK=' "$ENV_FILE" 2>/dev/null | cut -d= -f2-)

env_value() { grep -m1 "^$1=" "$ENV_FILE" 2>/dev/null | cut -d= -f2-; }

# 監視対象: 環境変数CAM_URL > .envのCAMERAS(複数台) > .envのSNAP_URL
targets=()
CAMERAS=${CAMERAS:-$(env_value CAMERAS)}
if [ -n "${CAM_URL:-}" ]; then
  targets=("camera=$CAM_URL")
elif [ -n "$CAMERAS" ]; then
  IFS=, read -ra items <<< "${CAMERAS// /}"
  for item in "${items[@]}"; do
    [ -n "$item" ] || continue
    url=${item#*=}
    targets+=("${item%%=*}=${url%/}/capture")
  done
else
  url=$(env_value SNAP_URL)
  targets=("camera=${url:-http://192.168.1.151/capture}")
fi

fail=()
hint=()
keys=""
for target in "${targets[@]}"; do
  name=${target%%=*}
  url=${target#*=}
  cap=$(curl -s -m 10 -o /dev/null -w '%{http_code} %{size_download}' "$url")
  code=${cap% *}
  size=${cap##* }
  if [ "$code" != 200 ]; then
    fail+=("カメラ $name から応答なし (HTTP ${code:-000}、10秒タイムアウト)")
    hint+=("$name の電源とWi-Fiを確認 → ping と $url を試す")
    keys+="cam:$name,"
  elif [ "${size:-0}" -lt "$CAM_MIN_BYTES" ]; then
    fail+=("カメラ $name の画像が基準未満 (${size}B < ${CAM_MIN_BYTES}B。正常画は昼10KB前後・夜4〜5KB)")
    hint+=("$name の画像が異常に小さい → カメラ再起動/再給電を試す (HTTP200だがフレームが壊れている可能性)")
    keys+="cam:$name,"
  fi
done

for c in ${WATCH_CONTAINERS:-doorscope-subscriber doorscope-discord}; do
  st=$(docker inspect -f '{{.State.Status}}' "$c" 2>/dev/null)
  st=${st:-none}
  if [ "$st" != running ]; then
    fail+=("コンテナ $c が ${st} (正常基準: running)")
    hint+=("docker start $c ／原因確認は docker logs --tail 50 $c")
    keys+="ct:$c,"
  fi
done

notify() {
  # $1=見出し行 $2=本文
  if [ -z "$WEBHOOK" ]; then
    echo "$TS WARN DISCORD_WEBHOOK未設定のため通知スキップ" | tee -a "$LOG_FILE"
    return 1
  fi
  local json http
  json=$(jq -cn --arg c "$1" --arg m "$2" '{content: ($c + "\n" + $m)}')
  if [ "${DRY_RUN:-0}" = 1 ]; then
    echo "$TS DRY_RUN payload: $json" | tee -a "$LOG_FILE"
    return 0
  fi
  http=$(curl -s -m 15 -o /dev/null -w '%{http_code}' \
    -H 'Content-Type: application/json' -d "$json" "$WEBHOOK")
  echo "$TS notify http=$http" | tee -a "$LOG_FILE"
}

prev=$(cat "$STATE_FILE" 2>/dev/null || echo "OK 0")

if [ ${#fail[@]} -eq 0 ]; then
  echo "OK $NOW" > "$STATE_FILE"
  echo "$TS OK" | tee -a "$LOG_FILE"
  case "$prev" in
    NG\ *)
      prev_time=$(echo "$prev" | awk '{print $2}')
      prev_detail=$(echo "$prev" | cut -d' ' -f4-)
      notify "【復旧】ドアスコープ監視" \
        "すべて正常に戻りました (検知時刻: $(date -d "@$prev_time" '+%Y-%m-%d %H:%M:%S'))"$'\n'"前回の異常理由: $prev_detail"
      ;;
  esac
else
  detail=$(printf '%s; ' "${fail[@]}")
  detail=${detail%; }
  hints=$(printf '%s; ' "${hint[@]}")
  hints=${hints%; }
  case "$prev" in
    NG\ *)
      prev_time=$(echo "$prev" | awk '{print $2}')
      prev_keys=$(echo "$prev" | awk '{print $3}')
      # 異常の対象が増減したときは、抑止時間内でも通知する
      if [ "$prev_keys" = "$keys" ] && [ $((NOW - prev_time)) -lt "$ALERT_REPEAT_SEC" ]; then
        echo "$TS NG 継続中 (前回通知から$((ALERT_REPEAT_SEC / 60))分以内のため抑止): $detail" | tee -a "$LOG_FILE"
        exit 0
      fi
      ;;
  esac
  echo "NG $NOW $keys $detail" > "$STATE_FILE"
  echo "$TS NG 理由: $detail" | tee -a "$LOG_FILE"
  notify "【異常】ドアスコープ監視" \
    "$TS ($(hostname))"$'\n'"理由: $detail"$'\n'"対処: $hints"
fi

tail -n 2000 "$LOG_FILE" > "$LOG_FILE.tmp" && mv "$LOG_FILE.tmp" "$LOG_FILE"
