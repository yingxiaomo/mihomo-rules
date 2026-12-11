#!/bin/sh
# 上传官方 Smart CSV 的稳定快照；内容校验成功后仅清理过期的官方 CSV。
set -eu

CSV_FILE="${CSV_FILE:-/etc/nikki/run/smart_weight_data.csv}"
REMOTE_DIR="${REMOTE_DIR:-gdrive:smart_data/official}"
RCLONE_BIN="${RCLONE_BIN:-rclone}"
RCONF="${RCONF:-/root/.config/rclone/rclone.conf}"
RETENTION_DAYS=15
PROXY="${PROXY-http://127.0.0.1:7890}"
TG_BOT_TOKEN="${TG_BOT_TOKEN:-}"
TG_CHAT_ID="${TG_CHAT_ID:-}"

send_telegram() {
    [ -n "$TG_BOT_TOKEN" ] && [ -n "$TG_CHAT_ID" ] || return 0
    curl -fsS --proxy "$PROXY" -X POST "https://api.telegram.org/bot${TG_BOT_TOKEN}/sendMessage" \
        -d "chat_id=${TG_CHAT_ID}" -d "parse_mode=HTML" \
        --data-urlencode "text=$1" --connect-timeout 5 --max-time 15 \
        >/dev/null 2>&1 || echo "[upcsv] Telegram 通知失败" >&2
}

fail() {
    echo "[upcsv] $1；本地源文件未修改" >&2
    send_telegram "❌ <b>[upcsv] $1；本地源文件未修改</b>"
    exit 1
}

[ -f "$CSV_FILE" ] || fail "训练数据文件不存在"
command -v "$RCLONE_BIN" >/dev/null 2>&1 || fail "缺少 rclone"
[ -f "$RCONF" ] || fail "rclone 配置文件不存在"
case "$(basename "$CSV_FILE")" in smart_weight_data*.csv) ;; *) fail "只支持官方 smart_weight_data CSV" ;; esac
umask 077
WORK=$(mktemp -d "${TMPDIR:-/tmp}/smart-upload.XXXXXX")
trap 'rm -rf "$WORK"' EXIT
trap 'exit 1' HUP INT TERM
NAME=$(basename "$CSV_FILE")
BEFORE_SIZE=$(wc -c < "$CSV_FILE")
cp "$CSV_FILE" "$WORK/$NAME"
AFTER_SIZE=$(wc -c < "$CSV_FILE")
SIZE=$(wc -c < "$WORK/$NAME")
[ "$BEFORE_SIZE" -eq "$AFTER_SIZE" ] && [ "$SIZE" -eq "$BEFORE_SIZE" ] || fail "复制期间发生写入，请下次再上传"
[ "$(tail -c 1 "$WORK/$NAME" | wc -l)" -eq 1 ] || fail "CSV 最后一行尚未写完"
HEADER=$(head -n 1 "$WORK/$NAME" | tr -d '\r')
case ",$HEADER," in *,weight,*|*,\"weight\",*) ;; *) fail "CSV 缺少 weight 列" ;; esac
[ -n "$(sed -n '2p' "$WORK/$NAME")" ] || fail "CSV 没有训练样本"

"$RCLONE_BIN" copyto "$WORK/$NAME" "$REMOTE_DIR/$NAME" --ignore-times \
    --retries 1 --low-level-retries 1 --config "$RCONF" --log-level ERROR || fail "上传失败"
"$RCLONE_BIN" check "$WORK" "$REMOTE_DIR" --one-way --download --include "$NAME" \
    --retries 1 --low-level-retries 1 --config "$RCONF" --log-level ERROR || fail "远端内容校验失败"
"$RCLONE_BIN" delete "$REMOTE_DIR" --min-age "${RETENTION_DAYS}d" \
    --include 'smart_weight_data*.csv' --config "$RCONF" --log-level ERROR \
    || echo "[upcsv] 上传已验证，但过期 CSV 清理失败" >&2

echo "[upcsv] 官方 CSV 已上传并通过内容校验；本地源文件保留"
send_telegram "✅ <b>[upcsv] 官方 Smart CSV 已上传并校验</b>"
