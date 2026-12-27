#!/bin/bash
# Seal for macOS. Run from the stopped 0.8 installation to migrate local data once.
set -euo pipefail
umask 077
export PATH="$HOME/.local/bin:$HOME/.cargo/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
target="$HOME/Project/FDE/DD"
remote=https://github.com/DQ-king/DD.git
old="$PWD"
fail() { printf '%s\n' "$*" >&2; exit 1; }
command -v git >/dev/null || fail "请先安装 Git（在 Mac 终端执行 xcode-select --install）。"
if [ -d "$target/.git" ]; then
  cd "$target"
  case "$(git remote get-url origin)" in
    "$remote"|"${remote%.git}"|git@github.com:DQ-king/DD.git|git@github.com:DQ-king/DD) ;;
    *) fail "DD 目录的 origin 不是 DQ-king/DD，已停止以保护现有文件。" ;;
  esac
  [ "$(git symbolic-ref --short HEAD)" = main ] || fail "请先切回 main 分支。"
  changes=$(git status --porcelain --untracked-files=normal)
  [ -z "$changes" ] || fail "DD 中有本地修改，已停止自动更新。可在 DD 中运行 uv run start.py 使用当前版本。"
  printf '正在检查 Seal 更新…\n'
  if git fetch --no-tags origin main; then
    git merge --ff-only FETCH_HEAD || fail "本机和远端提交已分叉，保留现状。"
  else
    printf '暂时无法连接 GitHub，使用本机已有版本。\n' >&2
  fi
else
  mkdir -p "$HOME/Project/FDE"
  if [ -e "$target" ] && [ -n "$(ls -A "$target")" ]; then
    fail "目标目录已有文件，未覆盖。请将原目录改名，在原目录里重新运行此脚本。"
  fi
  git clone --branch main --single-branch "$remote" "$target" || fail "下载失败，请检查网络及 GitHub 对 DQ-king/DD 的访问权限。"
  cd "$target"
fi
[ -f start.py ] && [ -f apps/web/dist/index.html ] || fail "当前版本缺少 Seal 启动文件或页面，请检查仓库。"
if [ "$old" != "$PWD" ] && [ -f "$old/start.py" ] && [ -f "$old/backend/local.py" ] &&
    [ ! -e .env ] && [ ! -e .data ] && [ ! -L .env ] && [ ! -L .data ]; then
  if [ -f "$old/.env" ] || [ -d "$old/.data" ]; then
    printf '从 %s 复制原有的本机配置和台账，保留原目录。\n' "$old"
    if [ -f "$old/.env" ]; then
      cp "$old/.env" .env
      chmod 600 .env
    fi
    if [ -d "$old/.data" ]; then
      cp -R "$old/.data" .data
      chmod 700 .data
    fi
  fi
fi
if ! command -v uv >/dev/null; then
  # Only install into this application's private virtual environment.
  if [ ! -x .uv-bootstrap/bin/uv ]; then
    printf '首次使用，正在为 Seal 单独安装 uv…\n'
    python3 -m venv .uv-bootstrap || fail "请安装 Python 3 或 uv 后再试。"
    .uv-bootstrap/bin/python -m pip install --disable-pip-version-check --only-binary=:all: 'uv==0.13.9'
  fi
  export PATH="$PWD/.uv-bootstrap/bin:$PATH"
fi
printf 'Seal · %s · %s\n' "$PWD" "$(git rev-parse --short HEAD)"
exec uv run --frozen --no-dev start.py
