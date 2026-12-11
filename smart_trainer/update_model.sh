#!/bin/sh
# 官方 Smart 模型：校验 Release 的 SHA-256 后原子换装，重启失败时恢复旧模型。
set -eu

REPO="${REPO:-yingxiaomo/mihomo-rules}"
TAG=smart-model
MODEL_PATH="${MODEL_PATH:-/etc/nikki/run/Model.bin}"
RESTART_BIN="${RESTART_BIN:-/etc/init.d/nikki}"
PROXY="${PROXY-http://127.0.0.1:7890}"
TG_BOT_TOKEN="${TG_BOT_TOKEN:-}"
TG_CHAT_ID="${TG_CHAT_ID:-}"

send_telegram() {
    [ -n "$TG_BOT_TOKEN" ] && [ -n "$TG_CHAT_ID" ] || return 0
    curl -fsS --proxy "$PROXY" -X POST "https://api.telegram.org/bot${TG_BOT_TOKEN}/sendMessage" \
        -d "chat_id=${TG_CHAT_ID}" -d "parse_mode=HTML" \
        --data-urlencode "text=$1" --connect-timeout 5 --max-time 15 \
        >/dev/null 2>&1 || echo "[update-model] Telegram 通知失败" >&2
}

fail() {
    echo "[update-model] $1" >&2
    send_telegram "❌ <b>[update-model] $1</b>"
    exit 1
}

for tool in curl sha256sum mktemp cmp grep head tr sed; do
    command -v "$tool" >/dev/null 2>&1 || fail "缺少依赖：$tool"
done
[ -x "$RESTART_BIN" ] || fail "找不到可执行的 Nikki 服务脚本"
MODEL_DIR=$(dirname "$MODEL_PATH")
[ -d "$MODEL_DIR" ] || fail "模型目录不存在"
LOCK="${MODEL_PATH}.lock"
mkdir "$LOCK" 2>/dev/null || fail "已有更新运行或无法创建更新锁"
WORK=""
cleanup() {
    [ -z "$WORK" ] || rm -rf "$WORK"
    rmdir "$LOCK"
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
WORK=$(mktemp -d "$MODEL_DIR/.model-update.XXXXXX")
BASE_URL="https://github.com/${REPO}/releases/download/${TAG}"
for asset in Model.bin Model.bin.sha256; do
    curl -fsSL --connect-timeout 10 --max-time 120 --proxy "$PROXY" \
        -o "$WORK/$asset" "$BASE_URL/$asset" 2>/dev/null || fail "模型或校验文件下载失败"
done

# 只允许校验本次下载的 Model.bin，不能让远端校验文件引用其他路径。
CHECKSUM=$(cat "$WORK/Model.bin.sha256")
HASH=${CHECKSUM%% *}
[ "${#HASH}" -eq 64 ] || fail "SHA-256 校验文件格式错误"
case "$HASH" in *[!0-9a-fA-F]*) fail "SHA-256 校验文件格式错误" ;; esac
[ "$CHECKSUM" = "$HASH  Model.bin" ] || fail "SHA-256 校验文件格式错误"
printf '%s  %s\n' "$HASH" "$WORK/Model.bin" | sha256sum -c - >/dev/null 2>&1 || fail "模型 SHA-256 校验失败"
[ "$(head -n 1 "$WORK/Model.bin" | tr -d '\r')" = tree ] || fail "不是 LightGBM 模型"
sed 's/\r$//' "$WORK/Model.bin" > "$WORK/structure.txt"
for marker in 'Tree=0' '[transforms]' '[order]' 'transform=true' '[/transforms]'; do
    grep -Fxq "$marker" "$WORK/structure.txt" || fail "模型缺少必要结构"
done

if [ -f "$MODEL_PATH" ] && cmp -s "$WORK/Model.bin" "$MODEL_PATH"; then
    echo "[update-model] 模型无变化，跳过"
    exit 0
fi
if [ -f "$MODEL_PATH" ]; then
    cp -p "$MODEL_PATH" "$WORK/Model.old"
fi
mv -f "$WORK/Model.bin" "$MODEL_PATH"
if ! "$RESTART_BIN" restart >/dev/null 2>&1; then
    if [ -f "$WORK/Model.old" ]; then
        mv -f "$WORK/Model.old" "$MODEL_PATH"
    else
        rm -f "$MODEL_PATH"
    fi
    if "$RESTART_BIN" restart >/dev/null 2>&1; then
        fail "重启失败，已恢复更新前状态"
    else
        fail "已恢复模型文件，但 Nikki 仍无法启动，请检查服务"
    fi
fi
echo "[update-model] 模型已校验、更新并重启 Nikki"
send_telegram "🔄 <b>[update-model] 官方 Smart 模型已更新</b>"
