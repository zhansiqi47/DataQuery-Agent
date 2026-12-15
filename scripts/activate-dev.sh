# Source this file from bash: source scripts/activate-dev.sh
# 本机复现环境说明见 docs/local-environment.md。
# 仅修改当前终端，不修改 Conda、全局 PATH 或 shell 启动配置。
# .venv 引用 .tools/python-managed 中的解释器，不要单独移动这些目录。
SHOPKEEPER_PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
export UV_CACHE_DIR="$SHOPKEEPER_PROJECT_DIR/.tools/uv-cache"
export UV_PYTHON_INSTALL_DIR="$SHOPKEEPER_PROJECT_DIR/.tools/python-managed"
# 先激活虚拟环境：若当前已激活，activate 会先恢复旧 PATH。
source "$SHOPKEEPER_PROJECT_DIR/.venv/bin/activate"
# Node 和 pnpm 使用本项目安装版本；升级后需同步更新此处路径。
export PATH="$SHOPKEEPER_PROJECT_DIR/.tools/python/bin:$SHOPKEEPER_PROJECT_DIR/.tools/node-v22.16.0-linux-x64/bin:$SHOPKEEPER_PROJECT_DIR/.tools/pnpm/node_modules/.bin:$PATH"
