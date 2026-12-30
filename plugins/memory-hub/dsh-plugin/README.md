# memory-hub（DSH Cordis 插件子目录）

- **全局 home 级安装（推荐）**：回到包根目录执行 `python3 install.py --target dsh`，脚本会把整个包复制到 `$DSH_HOME/plugins/memory-hub/`，并往 `$DSH_HOME/cordis.patch.yml` 写入指向 `.../plugins/memory-hub/dsh-plugin/index.js` 绝对路径的条目（自动去重旧条目、保留其他插件，写前生成一份 `.bak` 备份）。卸载用 `python3 install.py --target dsh --uninstall`。
- **Profile bundle 安装**：在 shell 执行 `dsh plugin --profile <你的profile名> add <包根目录绝对路径>/dsh-plugin`。
- **桥接脚本定位**：`index.js` 通过 `execFileSync`（`shell: false`）调用 Python 脚本 `hook_bridge.py --bridge`，按顺序查找 `../scripts/engine/hook_bridge.py`（相对 `dsh-plugin/` 上级目录）、`./scripts/engine/hook_bridge.py`、`./engine/hook_bridge.py`，并支持 `python3` / `python`（Windows 也会尝试 `py`）自动切换。单独拷走 `dsh-plugin/` 时请按上述任一相对位置带上 `scripts/engine/`。
