#!/bin/bash
# macOS / Bash 3.2. Runs from Downloads, Finder or any working directory.
set -euo pipefail
umask 077
export PATH="$HOME/.local/bin:$HOME/.cargo/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
base="$HOME/Project/FDE/DD"
target="$base/SealCode"
old="$base/Seal0.8.0"
remote="https://github.com/DQ-king/DD.git"
fail() { printf '%s\n' "$*" >&2; exit 1; }

command -v git >/dev/null || fail "请先安装 Git（在 Mac 终端执行 xcode-select --install）。"
[ ! -L "$target" ] && [ ! -L "$target/.git" ] || fail "SealCode 或 .git 是符号链接，已停止。"
mkdir -p "$target"
cd "$target"
if [ -d .git ]; then
  [ "$(git rev-parse --show-toplevel)" = "$(pwd -P)" ] || fail "无法确认 SealCode 是仓库根目录。"
  case "$(git remote get-url origin || true)" in
    "$remote"|"${remote%.git}"|git@github.com:DQ-king/DD.git|git@github.com:DQ-king/DD) ;;
    *) fail "SealCode 的 origin 与 DQ-king/DD 不符，已停止。" ;;
  esac
  [ "$(git symbolic-ref --short HEAD)" = main ] || fail "请先切回 main 分支。"
  changes=$(git status --porcelain --untracked-files=no)
  [ -z "$changes" ] || fail "SealCode 中有源码修改，已停止更新并保留本机文件。"
  printf '正在检查 Seal 更新…\n'
  if git fetch --no-tags origin main; then
    git merge --ff-only --no-overwrite-ignore FETCH_HEAD || fail "版本分叉或文件冲突，保留本机文件。"
  else
    printf '暂时无法连接 GitHub，使用本机已有版本。\n' >&2
  fi
else
  # Finder may create .DS_Store, and the user may have saved this script in SealCode.
  shopt -s dotglob nullglob
  for entry in ./*; do
    case "$entry" in
      ./.DS_Store|./SealCode.command|./Seal.command) continue ;;
      *) fail "SealCode 已有其他文件且不是 Git 仓库，未覆盖。请核对新目录。" ;;
    esac
  done
  stage=$(mktemp -d "$base/.seal-download.XXXXXXXX")
  printf '正在下载 Seal 至 %s…\n' "$target"
  git clone --branch main --single-branch "$remote" "$stage" || fail "下载失败，请检查网络和 GitHub 仓库读取权限。旧部署未改动。"
  for entry in "$stage"/*; do
    name=${entry##*/}
    [ ! -e "$name" ] && [ ! -L "$name" ] || fail "安装时出现同名文件，已停止。源码暂存在 $stage。"
  done
  for entry in "$stage"/*; do
    if [ "$entry" != "$stage/.git" ]; then mv -n "$entry" .; fi
  done
  mv -n "$stage/.git" .
  rmdir "$stage"
  shopt -u dotglob nullglob
fi
[ -f start.py ] && [ -f apps/web/dist/index.html ] && [ -f scripts/migrate_local.py ] || fail "代码或预构建页面不完整，请核对仓库版本。"
git check-ignore -q .env && git check-ignore -q .data/seal.db || fail "未确认本机配置和数据库受 Git 忽略规则保护，已停止。"

if ! command -v uv >/dev/null; then
  if [ ! -x .uv-bootstrap/bin/uv ]; then
    printf '正在为 Seal 单独安装 uv…\n'
    python3 -m venv .uv-bootstrap || fail "请先安装 Python 3 或 uv。"
    .uv-bootstrap/bin/python -m pip install --disable-pip-version-check --only-binary=:all: 'uv==0.13.9'
  fi
  export PATH="$PWD/.uv-bootstrap/bin:$PATH"
fi
if [ ! -f .git/seal-import-080 ]; then
  uv run --frozen --no-dev python -I scripts/migrate_local.py "$old"
fi
printf 'Seal · %s · %s\n' "$PWD" "$(git rev-parse --short HEAD)"
exec uv run --frozen --no-dev start.py
