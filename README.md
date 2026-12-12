# Cloud file manage 云端文件管理

## 注意：
这是一个AI项目，大部分代码都是AI生成的。

## 项目介绍
该项目主要解决需要将大量压缩加密文件上传网盘时，难以管理的问题。
- 功能是什么？
批量压缩文件，并加密，将文件名替换为特殊编号，方便用户后续上传网盘。
用户可通过“编号-文件名对照表”，来查找你需要的文件对应的编号，方便后续按需从网盘中下载对应文件。
编号中包含了分类信息，是的你还可以模糊搜索。
- 比如：用户想下载一个“[记录][游戏]MVP集锦视频”，通过“编号-文件名对照表”查到“[记录][游戏]MVP集锦视频”对应编号“[Log][Gam]a3f9k2”，那么用户就可以从网盘中下载“[Log][Gam]a3f9k2_20261205.7z”这个文件。

## 开发环境&技术栈
- Python 3.13.12
- 压缩加密：7z 头加密（py7zr），兼容旧版 ZIP + AES-256（pyzipper）
- 图形界面：tkinter + tkinterdnd2（支持把文件夹/文件直接拖入窗口）
- 测试与检查：pytest、ruff

## 运行与构建

纯 Python 项目，开发时无需编译，安装后即可运行。

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e .[dev]

cfm --help        # 命令行入口
python -m gui     # 图形界面入口
```

### 构建可执行程序（可选）

如需分发给没有 Python 环境的用户，可用 PyInstaller 打包成 exe：

```powershell
pip install -e .[dev]     # 开发依赖已包含 pyinstaller
python build.py           # 交互式选择构建目标与打包形式
```

也可以直接指定参数，适合自动化构建：

```powershell
python build.py --gui                 # 只构建图形界面
python build.py --cli                 # 只构建命令行
python build.py --all                 # 两者都构建
python build.py --gui --onedir        # 目录形式，启动更快
python build.py --gui --icon app.ico  # 指定程序图标
```

- 构建目标：图形界面 `CloudFileManage.exe`、命令行 `cfm.exe`，按需选择。
- 打包形式：`--onefile`（默认，单文件便于分发）或 `--onedir`（目录形式，启动更快）。
- 产物位于 `dist/`，脚本会同时复制一份 `config.example.toml` 到产物目录；用户将其改名为 `config.toml` 即可自定义标签与并发配置。
- 单文件 exe 每次启动都要解压，速度略慢；未签名的 exe 可能被杀毒软件误报。

## 用户使用说明

### 1. 录入标签

标签由“明文标签 + 加密标签”组成，例如“游戏 → Gam”。编号和归档文件名只使用加密标签，对照表里会记录两者的对应关系。

- 图形界面：在“设置”页点击“标签管理…”添加，打包时在“打包”页勾选使用。
- 配置文件：也可直接编辑 `config.toml` 的 `[[tags.library]]` 条目。

### 2. 打包并上传

```powershell
# 标签使用明文名称；生成的归档形如 [Log][Gam]a3f9k2_20261205.7z
cfm pack D:\素材 -o E:\cloud --tags 记录,游戏 --password "你的主密码"

# 也可以直接指定一个或多个文件（需位于同一驱动器）
cfm pack D:\素材\a.mp4 D:\素材\b.mp4 -o E:\cloud --tags 记录 --password "你的主密码"

# 选择文件夹处理方式（默认为 recursive，递归逐文件打包）
cfm pack D:\素材 -o E:\cloud --mode skip_subdirs --password "你的主密码"
cfm pack D:\素材 -o E:\cloud --mode pack_subdirs --password "你的主密码"
cfm pack D:\素材 -o E:\cloud --mode whole --password "你的主密码"

cfm list E:\cloud --password "你的主密码"
```

- 图形界面可选择“一个文件夹”或“同一文件夹下的多个文件”；命令行可传一个文件夹，或一个/多个文件路径。
- 文件夹处理方式：
  - `skip_subdirs` / 跳过子目录：只打包当前层文件，遇到子目录直接跳过。
  - `pack_subdirs` / 子目录直接打包：当前层文件逐个打包，每个直接子目录整体打成一个包。
  - `whole` / 整体打包：所选文件夹整体打成一个包。
  - `recursive` / 递归：逐个文件打包（命令行默认，兼容旧行为）。
- 归档文件名由“加密标签 + 6 位随机编号 + 打包日期”组成，例如 `[Gam]a3f9k2_20261205.7z`；编号为 6 位小写字母/数字（如 `a3f9k2`），随机生成且在当前编号表内唯一，避免与历史归档冲突。7z 头加密会同时加密文件名、目录结构与内容，压缩包内部保留原始文件名或目录相对路径。
- 压缩方式：默认“仅加密不压缩”，速度接近磁盘读写上限；视频等已压缩文件再压缩几乎不会变小。需要更小体积时可在图形界面打包页选择快速/标准/高压缩，或把 `config.toml` 的 `compress_level` 设为 `1`/`6`/`9`（`-1` 表示仅加密）。
- 并发数只对多个待打包文件生效；单个大文件始终单线程处理，瓶颈通常在压缩而非线程数。
- 旧版本生成的纯数字编号（如 `[Log][Gam]1792`）仍可正常检索、校验和还原。
- 旧版本生成的 `.zip` 归档仍可正常校验和还原。
- 标签留空时按 `config.toml` 的目录映射推断，仍无匹配则使用默认标签。
- 只上传生成的 `*.7z`（以及旧的 `*.zip`），**不要上传 `manifest.json` 和导出的 CSV**。
- 多次打包到同一目录会持续分配新编号，不会冲突。

### 3. 查找与还原

```powershell
cfm search E:\cloud 集锦 --password "你的主密码"
cfm list E:\cloud --tag 游戏 --password "你的主密码"

# 从网盘下载归档后按编号还原
cfm restore E:\cloud "[Log][Gam]a3f9k2" -d D:\restore --password "你的主密码"
```

还原只需要“含 `manifest.json` 的库存目录 + 密码”，**不需要先执行打包**。图形界面请先在“导入”页导入 `manifest.json` 编号表，再到“还原”页检索还原。

还原后的文件或文件夹名会自动加上明文标签前缀，例如 `[记录][游戏]MVP集锦.mp4`；同名文件不会覆盖，会自动追加 `(1)`。

若手边没有本工具：用 7-Zip / WinRAR 打开归档并输入同一密码即可还原。7z 归档在输入密码前不会暴露文件名列表；旧 ZIP 归档的文件名列表可见，但内容仍需密码。也可通过 `cfm list` 或导出的 CSV 按编号查对应关系。

### 4. 校验、导出与续跑

```powershell
cfm init E:\cloud --password "你的主密码"              # 可选：提前创建加密清单
cfm init E:\cloud --no-encrypt                        # 创建未加密清单

cfm verify E:\cloud --deep --password "你的主密码"
cfm export E:\cloud -o D:\对照表.csv --password "你的主密码"
cfm resume E:\cloud --batch 20261205-193000 --password "你的主密码"
```

导出的 CSV 包含两部分：标签对照表（明文标签 ↔ 加密标签）和编号表。CSV 为明文，请勿上传网盘。

### 5. 图形界面

运行 `python -m gui`，页签包括：

- 打包：选择文件夹或同一文件夹下的多个文件，设置文件夹处理方式、压缩方式、标签和密码后开始打包；完成后会自动导入生成的编号表。源列表和输出目录都支持直接把文件夹/文件拖入
- 任务：查看进度与日志，可取消
- 导入：导入 `manifest.json` 编号表，浏览、过滤、导出 CSV；可将多个编号表合并到当前编号表，也可删除选中记录（只删编号表记录，不删除归档文件）
- 还原：使用已导入的编号表检索编号并还原；未导入时会提示先到“导入”页导入
- 设置：并发数、默认标签、是否加密清单；点击“标签管理…”打开标签管理对话框

注意：密码丢失后无法恢复；`manifest.json` 与主密码必须单独备份。合并编号表后，被合并条目的归档仍需保留在原目录，或与当前编号表放在同一目录；不同编号表应使用相同主密码，否则对应归档无法用当前密码还原。
