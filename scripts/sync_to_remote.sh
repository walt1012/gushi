#!/usr/bin/env bash
# scripts/sync_to_remote.sh
#
# 强制将本地代码同步到远程，以远程为准。
# 会：
#   1. 获取远程最新分支信息
#   2. 将当前分支硬重置到远程同名分支（丢弃本地所有未提交更改）
#   3. 清理本地多余文件（未跟踪文件 + 被 .gitignore 排除的缓存/临时文件）
#
# 脚本自身会被排除在清理之外，避免自删除。
#
# 用法：
#   bash scripts/sync_to_remote.sh                    # 同步当前分支
#   bash scripts/sync_to_remote.sh main               # 指定分支
#   bash scripts/sync_to_remote.sh --keep-ignored     # 只清未跟踪，保留 .gitignore 的缓存文件
#
# ⚠️ 警告：本地未提交的更改和未跟踪文件将被永久删除，请在执行前确认无重要数据。

set -euo pipefail

KEEP_IGNORED=0
TARGET_BRANCH=""
SELF_REL="scripts/sync_to_remote.sh"

for arg in "$@"; do
  case "$arg" in
    --keep-ignored) KEEP_IGNORED=1 ;;
    --help|-h)
      sed -n '1,45p' "$0"
      exit 0
      ;;
    *)
      TARGET_BRANCH="$arg"
      ;;
  esac
done

# 确定当前所在分支（若未指定）
if [[ -z "$TARGET_BRANCH" ]]; then
  TARGET_BRANCH="$(git symbolic-ref --short HEAD 2>/dev/null || git rev-parse --abbrev-ref HEAD)"
fi

REMOTE="origin"
REMOTE_BRANCH="${REMOTE}/${TARGET_BRANCH}"

echo "==> 当前分支: ${TARGET_BRANCH}"
echo "==> 远程分支: ${REMOTE_BRANCH}"

# 1. 获取远程最新（包括删除的分支/标签 prune）
git fetch --prune "${REMOTE}"

# 2. 检查远程是否存在该分支
if ! git rev-parse --verify --quiet "${REMOTE_BRANCH}" >/dev/null; then
  echo "❌ 远程不存在分支 ${REMOTE_BRANCH}，中止。" >&2
  exit 1
fi

# 3. 硬重置本地到远程（以远程为准，丢弃本地所有更改）
echo "==> 执行 git reset --hard ${REMOTE_BRANCH}"
git reset --hard "${REMOTE_BRANCH}"

# 4. 清理本地多余文件（排除脚本自身，防止自删除）
if [[ "${KEEP_IGNORED}" -eq 1 ]]; then
  echo "==> 清理未跟踪文件（保留 .gitignore 的缓存文件）"
  git clean -fd --exclude="${SELF_REL}"
else
  echo "==> 清理未跟踪文件 + 被 .gitignore 排除的缓存/临时文件（__pycache__, .pytest_cache, .ruff_cache, dist 等）"
  git clean -fdx --exclude="${SELF_REL}"
fi

echo "✅ 已同步到远程 ${REMOTE_BRANCH}，本地多余文件已清理。"
git status --short --branch