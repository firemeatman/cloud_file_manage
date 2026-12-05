# Cloud file manage 云端文件管理

## 项目介绍
该项目主要解决需要将大量压缩加密文件上传网盘时，难以管理的问题。
- 功能是什么？
批量压缩文件，并加密，将文件名替换为特殊编号，方便用户后续上传网盘。
用户可通过“编号-文件名对照表”，来查找你需要的文件对应的编号，方便后续按需从网盘中下载对应文件。
编号中包含了分类信息，是的你还可以模糊搜索。
- 比如：用户想下载一个“[记录][游戏]MVP集锦视频”，通过“编号-文件名对照表”查到“[记录][游戏]MVP集锦视频”对应编号“[Log][Gam]1792”，那么用户就可以从网盘中下载“[Log][Gam]1792.zip”这个文件。

## 开发环境&技术栈
- Python 3.13.12
- 压缩加密：zip + AES-256（pyzipper、cryptography）
- 图形界面：tkinter（标准库，无 Qt 依赖）
- 测试与检查：pytest、ruff

## 编译流程

纯 Python 项目，无需编译，安装后即可运行。

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e .

cfm --help        # 命令行入口
python -m gui     # 图形界面入口
```

## 用户使用说明

### 1. 录入标签

标签由“明文标签 + 加密标签”组成，例如“游戏 → Gam”。编号和归档文件名只使用加密标签，对照表里会记录两者的对应关系。

- 图形界面：在“设置”页点击“标签管理…”添加，打包时在“打包”页勾选使用。
- 配置文件：也可直接编辑 `config.toml` 的 `[[tags.library]]` 条目。

### 2. 打包并上传

```powershell
# 标签使用明文名称；生成的归档形如 [Log][Gam]1437.zip
cfm pack D:\素材 -o E:\cloud --tags 记录,游戏 --password "你的主密码"

cfm list E:\cloud --password "你的主密码"
```

- 归档文件名由“加密标签 + 序号”组成，例如 `[Gam]1437.zip`；压缩包内部保留原始文件名。
- 标签留空时按 `config.toml` 的目录映射推断，仍无匹配则使用默认标签。
- 只上传生成的 `*.zip`，**不要上传 `manifest.json` 和导出的 CSV**。
- 多次打包到同一目录会持续分配新编号，不会冲突。

### 3. 查找与还原

```powershell
cfm search E:\cloud 集锦 --password "你的主密码"
cfm list E:\cloud --tag 游戏 --password "你的主密码"

# 从网盘下载归档后按编号还原
cfm restore E:\cloud "[Log][Gam]1792" -d D:\restore --password "你的主密码"
```

还原只需要“含 `manifest.json` 的库存目录 + 密码”，**不需要先执行打包**。图形界面请先在“导入”页导入 `manifest.json` 编号表，再到“还原”页检索还原。

若手边没有本工具：用 7-Zip / WinRAR 打开归档并输入同一密码即可看到原始文件名，再通过 `cfm list` 或导出的 CSV 按编号查对应关系。

### 4. 校验、导出与续跑

```powershell
cfm verify E:\cloud --deep --password "你的主密码"
cfm export E:\cloud -o D:\对照表.csv --password "你的主密码"
cfm resume E:\cloud --batch 20261205-193000 --password "你的主密码"
```

导出的 CSV 包含两部分：标签对照表（明文标签 ↔ 加密标签）和编号表。CSV 为明文，请勿上传网盘。

### 5. 图形界面

运行 `python -m gui`，页签包括：

- 打包：选择源目录、输出目录、勾选标签并输入密码后开始打包；完成后会自动导入生成的编号表
- 任务：查看进度与日志，可取消
- 导入：导入 `manifest.json` 编号表，浏览、过滤、导出 CSV；可将多个编号表合并到当前编号表
- 还原：使用已导入的编号表检索编号并还原；未导入时会提示先到“导入”页导入
- 设置：并发数、默认标签、是否加密清单；点击“标签管理…”打开标签管理对话框

注意：密码丢失后无法恢复；`manifest.json` 与主密码必须单独备份。合并编号表后，被合并条目的归档仍需保留在原目录，或与当前编号表放在同一目录；不同编号表应使用相同主密码，否则对应归档无法用当前密码还原。
