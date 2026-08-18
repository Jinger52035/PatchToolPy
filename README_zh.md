# PatchTool

一款基于 PyQt6 的 Unreal Engine 桌面工具，提供三类能力：

- 普通文件夹比较与补丁管理
- UE MemReport 内存分析和多报告比较
- UAsset / UMap 只读查看、单资产结构化 Compare，以及 Bundle 目录扫描

界面采用自定义现代化桌面 UI 风格，支持可持久化的浅色/深色主题和中英文切换。UAsset 工具不会修改原始资产文件。

[English →](README.md)

---

## 目录

- [安装与运行](#安装与运行)
- [功能一：普通文件夹比较与补丁](#功能一普通文件夹比较与补丁)
- [功能二：MemReport 分析](#功能二memreport-分析)
- [功能三：UAsset 资产工具](#功能三uasset-资产工具)
  - [打开与浏览资产](#打开与浏览资产)
  - [Raw Binary 查看](#raw-binary-查看)
  - [资产对比](#资产对比)
  - [Bundle 目录对比](#bundle-目录对比)
  - [差异统计与日志](#差异统计与日志)
- [外观、语言与更新](#外观语言与更新)
- [打包为 exe](#打包为-exe)
- [项目结构](#项目结构)

---

## 安装与运行

### 环境要求

- Python 3.11+
- Windows 10/11

### 安装依赖

```bash
pip install -r requirements.txt
```

主要依赖：

- `PyQt6>=6.6`：桌面界面
- `matplotlib>=3.8`：MemReport 图表
- `Cython>=3.0`：可选，用于重新编译加速解析器（仓库中已包含预编译 pyd）

### 启动

```bash
python main.py
```

启动后会在脚本同级目录（或打包 exe 旁）自动创建 `cache/` 目录，用于存放设置和运行时缓存。

---

## 功能一：普通文件夹比较与补丁

普通文件夹比较用于通用文件和补丁流程，与 UAsset Bundle 目录扫描是两套独立功能。

### 比较文件夹

1. 选择源文件夹和目标文件夹。
2. 点击比较，工具递归扫描文件并使用 MD5 判断内容是否一致。
3. 使用状态过滤、交换左右目录、展开/折叠和底部统计查看结果。

支持的状态包括相同、修改、仅目标侧新增和仅源侧删除。双击文件可以打开文本 Diff 或二进制 Hex Diff。

### 生成和应用补丁

补丁为 ZIP 格式，包含变更清单 `manifest.json` 以及新增/修改后的完整文件。应用补丁前会显示新增、修改、删除操作摘要，并在确认后执行。

---

## 功能二：MemReport 分析

用于解析 Unreal Engine `memreport -full` 导出的 `.memreport`、`.txt` 或 `.log` 文件。

### 导入、缓存和浏览

导入时会自动生成或复用 `cache/` 目录下的 JSON 中间缓存，文件名包含原始文件名和路径哈希，不会写入原报告目录。缓存按源文件状态判断是否有效。通过 **导出 JSON** 可将数据保存到用户选择的路径。

左侧分区树支持总览、表格、键值和原始文本视图。表格支持关键字过滤、数值对齐、千分位格式化、列宽调整和只读浏览。多文件导入后可切换报告，并可使用多报告比较视图查看汇总指标、公共键值/表格分区以及柱状图和折线图。

### JSON 数据结构

JSON 分区主要包含以下类型：

| type | 说明 | 字段 |
|------|------|------|
| `table` | 表格数据 | `headers` 和 `rows` |
| `kv` | 键值对 | `data` |
| `raw` | 原始文本 | `lines` |

---

## 功能三：UAsset 资产工具

UAsset 工具支持 `.uasset` 和 `.umap` 主资产。解析时会自动查找相关外置数据；Bundle 目录扫描还会关联 `.uexp`、`.ubulk` 和 `.uptnl` sidecar。

### 解析器后端

UAsset 解析器支持两种后端，优先使用 Cython 编译版：

| 后端 | 文件 | 说明 |
|------|------|------|
| Cython | `app/uasset/parser/*.pyd` | 预编译，性能更好，仓库中已包含 |
| 纯 Python | `app/uasset/uasset_parser.py` | 回退方案，无需编译 |

如需重新编译 pyd，运行 `build_cython.bat`（需要已安装 Cython）。

### 打开与浏览资产

可通过工具栏、空状态按钮或拖放打开资产。左侧内容树按资产实际内容动态显示：

- General Information、Name Map、Imports、Export Information
- Soft Object Paths、Depends Map、Soft Package References、Data Resources
- Custom Versions、Export Properties、Extra Data
- 单个 Export 的 Raw Binary，以及整个文件的 Raw Binary (All)

表格为只读视图，支持选择、列宽调整、复制和查找；对象引用可以在 Import/Export 节点间跳转，也可以导出解析结果 JSON。

### Raw Binary 查看

Raw Binary 使用虚拟化十六进制表格显示大文件，包含 `Offset`、`Hex`、`ASCII` 和 `Region` 列，可标识 Header、Export、属性和 Extra Data 等区域。

### 资产对比

点击 **对比资产** 加载左右两个资产。Compare 页面使用后台加载和差异计算，支持：

- General、Name Map、Imports、Export Information、Properties、Extra Data 和 Raw Binary
- Name Map、Imports、Exports 和属性行的结构化对齐
- Added、Removed、Changed、Binary、Offset Noise、Heuristic Cascade 等差异分类
- 仅显示差异、上一处/下一处/首尾差异导航和精确结构化定位
- 左右表格同步滚动、Hex/ASCII 差异高亮和区域/字节对齐

### Bundle 目录对比

目录对比以 Asset Bundle 为单位扫描主文件和附属文件：

- 主文件：`.uasset`、`.umap`
- sidecar：`.uexp`、`.ubulk`、`.uptnl`
- 结果显示相同、差异、仅左侧、仅右侧和错误，并显示 Changed Parts、Bundle 大小和扫描问题
- 支持递归扫描、进度、取消、路径历史、状态过滤和每页最多 500 条结果
- 可导出 JSON Schema v3，包含 roots、entries、parts、issues 和 orphan sidecars
- 双击成对文件进入单资产 Compare；双击单侧文件打开资产查看器

### 差异统计与日志

差异统计分为扫描统计和按需结构化统计两部分，统计页包含五个区域：

- 概览：全部、`.umap`、总文件数、差异、仅左、仅右、相同、错误、左右大小和 Delta
- 文件类型分布：主文件与 sidecar 的差异、独有文件、大小和 Delta
- 变更原因分析：基于 `DiffEntry.reason` 的次数、涉及文件和字节影响
- Section 频率：基于 `DiffLocation.section` 的次数、涉及文件和字节影响
- 字段频率：基于 `DiffLocation.field` 的次数、涉及文件和字节影响

---

## 外观、语言与更新

- 在设置中切换浅色/深色主题，选择会持久化保存到 `cache/` 目录。
- 在设置中切换中文/英文；主要页面、表格和工具栏会同步更新文案。
- 帮助菜单提供版本信息、更新检查和发布历史；启动时静默检查新版本，同一版本只提示一次。

---

## 打包为 exe

双击 `build.bat` 即可，脚本会自动完成以下步骤：

1. 安装 `requirements.txt` 依赖和 PyInstaller
2. 尝试编译 Cython 扩展（失败则静默回退到纯 Python）
3. 使用 `build.spec` 打包为 `dist/PatchTool.exe`

也可以单独重新编译 pyd：

```bat
build_cython.bat
```

---

## 项目结构

```text
PatchTool/
├── main.py
├── requirements.txt
├── build.bat               # 一键打包
├── build_cython.bat        # 单独重编译 Cython 扩展
├── build.py / build.spec
├── gui/                    # Cython pyd 兼容垫片（property_parser_loader）
├── app/
│   ├── main_window.py              # 主窗口、菜单、工作区、更新入口
│   ├── i18n.py                     # 中英文文案
│   ├── theme.py / styles.py        # 主题、调色板和 QSS
│   ├── update_checker.py           # 版本检查
│   ├── release_dialog.py           # 发布历史
│   ├── compare/                    # 普通文件夹比较、Diff 和补丁
│   ├── memreport/
│   │   ├── memreport_parser.py     # MemReport 解析
│   │   ├── memreport_widget.py     # MemReport 页面和 JSON 导入导出
│   │   ├── cache.py                # JSON 缓存
│   │   ├── compare_view.py         # 多报告比较
│   │   └── chart_widgets.py        # 统计图表
│   └── uasset/
│       ├── uasset_widget.py        # Viewer 和 UAsset workspace
│       ├── uasset_parser.py        # UAsset / UMap 解析器（纯 Python）
│       ├── property_parser.py      # Export 属性解析（纯 Python）
│       ├── table_handler.py        # 表格和虚拟 Raw Binary
│       ├── compare_dialog.py       # 单资产结构化 Compare
│       ├── folder_compare_dialog.py# Bundle 目录扫描、过滤、分页、导出
│       ├── diff_stats_dialog.py    # 五区域扫描/按需结构化统计和文件下钻
│       ├── workers.py              # 加载、扫描、Compare、统计分析 worker
│       ├── models/                 # AssetBundle、DiffReport 等模型
│       ├── services/               # Bundle 扫描、单资产 diff、扫描/结构化统计
│       └── parser/
│           ├── uasset_parser_cy.pyd    # 预编译 Cython 解析器
│           ├── property_parser_cy.pyd  # 预编译 Cython 属性解析器
│           ├── backend.py              # 后端选择（Cython / 纯 Python）
│           └── setup.py               # Cython 编译配置
└── tests/
    └── uasset/                     # UAsset worker、服务和页面测试
```
