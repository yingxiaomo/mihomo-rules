#!/bin/sh
# GitHub Actions 发布：先保全并读回上一版资产，再覆盖当前模型；失败尝试恢复。
set -eu

LATEST_TAG="${LATEST_TAG:-smart-model}"
: "${GITHUB_REPOSITORY:?}" "${GITHUB_SHA:?}"
sha256sum -c Model.bin.sha256
WORK=$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/model-publish.XXXXXX")
RESTORE=0
finish() {
    STATUS=$?
    trap - EXIT
    if [ "$RESTORE" -eq 1 ]; then
        echo "[publish-model] 发布失败，尝试恢复旧模型；远端 previous 备份仍保留" >&2
        mkdir "$WORK/restore-check"
        if gh release upload "$LATEST_TAG" "$WORK/old/Model.bin.sha256" "$WORK/old/Model.bin" --clobber \
            && gh release download "$LATEST_TAG" --pattern Model.bin --pattern Model.bin.sha256 --dir "$WORK/restore-check" \
            && cmp "$WORK/old/Model.bin" "$WORK/restore-check/Model.bin" \
            && cmp "$WORK/old/Model.bin.sha256" "$WORK/restore-check/Model.bin.sha256"; then
            echo "[publish-model] 旧资产已恢复并读回验证" >&2
        else
            echo "[publish-model] 自动恢复失败，请从 previous 资产手动恢复" >&2
        fi
    fi
    rm -rf "$WORK"
    exit "$STATUS"
}
trap finish EXIT
trap 'exit 1' HUP INT TERM
NOTES="模型训练完成。Commit: $GITHUB_SHA；Run: ${GITHUB_RUN_ID:-local}"

if gh release view "$LATEST_TAG" >/dev/null 2>&1; then
    mkdir "$WORK/old" "$WORK/backup-check" "$WORK/new-check"
    gh release download "$LATEST_TAG" --pattern Model.bin --dir "$WORK/old"
    # 首次升级的旧 Release 可能没有校验文件，为实际下载的旧模型生成备份校验。
    (cd "$WORK/old" && sha256sum -t Model.bin > Model.bin.sha256)
    cp "$WORK/old/Model.bin" "$WORK/Model.previous.bin"
    cp "$WORK/old/Model.bin.sha256" "$WORK/Model.previous.bin.sha256"
    # --clobber 会先删除同名资产：这里失败也只影响更早的备份，不触碰当前模型。
    gh release upload "$LATEST_TAG" "$WORK/Model.previous.bin" "$WORK/Model.previous.bin.sha256" --clobber
    gh release download "$LATEST_TAG" --pattern Model.previous.bin --pattern Model.previous.bin.sha256 \
        --dir "$WORK/backup-check"
    cmp "$WORK/Model.previous.bin" "$WORK/backup-check/Model.previous.bin"
    cmp "$WORK/Model.previous.bin.sha256" "$WORK/backup-check/Model.previous.bin.sha256"
    RESTORE=1
    gh release upload "$LATEST_TAG" Model.bin.sha256 Model.bin --clobber
    gh release download "$LATEST_TAG" --pattern Model.bin --pattern Model.bin.sha256 --dir "$WORK/new-check"
    cmp Model.bin "$WORK/new-check/Model.bin"
    cmp Model.bin.sha256 "$WORK/new-check/Model.bin.sha256"
    RESTORE=0
    gh api --method PATCH "repos/$GITHUB_REPOSITORY/git/refs/tags/$LATEST_TAG" -f sha="$GITHUB_SHA" -F force=true
    gh release edit "$LATEST_TAG" --title 'Smart Model' --notes "$NOTES" --latest
else
    gh release create "$LATEST_TAG" Model.bin.sha256 Model.bin \
        --title 'Smart Model' --notes "$NOTES" --target "$GITHUB_SHA" --latest
    mkdir "$WORK/new-check"
    gh release download "$LATEST_TAG" --pattern Model.bin --pattern Model.bin.sha256 --dir "$WORK/new-check"
    cmp Model.bin "$WORK/new-check/Model.bin"
    cmp Model.bin.sha256 "$WORK/new-check/Model.bin.sha256"
fi
echo "[publish-model] 模型发布并读回验证完成"
