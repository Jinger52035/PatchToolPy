from PyQt6.QtCore import QObject, pyqtSignal

TRANSLATIONS = {
    "zh_CN": {
        # Main Window
        "app_title": "PatchTool - 补丁工具",
        "menu_file": "文件(&F)",
        "menu_tools": "工具(&T)",
        "menu_settings": "设置(&S)",
        "menu_help": "帮助(&H)",
        "menu_exit": "退出",
        "menu_language": "语言",
        "menu_about": "关于",
        "menu_theme": "主题",
        "lang_chinese": "中文",
        "lang_english": "English",
        "tab_compare": "文件夹比较",
        "status_ready": "就绪",

        # Folder Selector
        "source_folder": "源文件夹",
        "target_folder": "目标文件夹",
        "browse": "浏览...",
        "select_folder": "选择文件夹",

        # Compare Widget
        "btn_compare": "比较",
        "btn_generate_patch": "生成补丁",
        "btn_apply_patch": "应用补丁",
        "btn_swap": "交换",
        "col_name": "文件名",
        "col_size_left": "大小",
        "col_mtime_left": "修改时间",
        "col_status": "",
        "col_name_right": "文件名",
        "col_size_right": "大小",
        "col_mtime_right": "修改时间",
        "status_added": "新增",
        "status_deleted": "删除",
        "status_modified": "修改",
        "status_same": "相同",
        "compare_progress": "正在比较...",
        "compare_done": "比较完成: {} 个文件中有 {} 个差异",
        "compare_no_diff": "两个文件夹完全一致 ({} 个文件)",
        "please_select_folders": "请先选择两个文件夹",
        "folder_not_exist": "文件夹不存在: {}",

        # Filter toggles
        "filter_same": "相同",
        "filter_modified": "修改",
        "filter_added": "仅右侧",
        "filter_deleted": "仅左侧",
        "filter_expand_all": "全部展开",
        "filter_collapse_all": "全部折叠",

        # Statistics
        "stats_total": "总计: {}",
        "stats_same": "相同: {}",
        "stats_modified": "修改: {}",
        "stats_added": "新增: {}",
        "stats_deleted": "删除: {}",

        # Patch
        "save_patch": "保存补丁文件",
        "patch_file": "补丁文件 (*.patch)",
        "patch_generated": "补丁已生成: {}",
        "patch_generate_error": "生成补丁失败: {}",
        "select_patch_file": "选择补丁文件",
        "select_target_folder": "选择要应用补丁的目标文件夹",
        "patch_applied": "补丁已成功应用到: {}",
        "patch_apply_error": "应用补丁失败: {}",
        "no_diff_to_patch": "没有差异可生成补丁",
        "confirm_apply_patch": "确认应用补丁",
        "apply_patch_warning": "即将对文件夹执行以下操作:\n\n新增 {} 个文件\n修改 {} 个文件\n删除 {} 个文件\n\n是否继续?",

        # Diff Viewer
        "diff_title": "文件对比 - {}",
        "left_file": "源文件",
        "right_file": "目标文件",
        "binary_file": "二进制文件",
        "file_not_exist": "(文件不存在)",
        "line": "行",
        "md5_label": "MD5",
        "md5_match": "一致",
        "md5_mismatch": "不一致",
        "hex_view": "Hex 对比",
        "text_view": "文本对比",
        "offset_col": "偏移",
        "hex_col": "十六进制",
        "ascii_col": "ASCII",
        "file_size": "大小: {}",
        "binary_identical": "二进制内容完全一致",
        "binary_diff_at": "首个差异位于偏移 0x{:X}",
        "showing_hex": "显示前 {} 字节",
        "diff_view_split": "双栏",
        "diff_view_unified": "单栏",

        # MemReport
        "tab_memreport": "MemReport 分析",

        # UAsset
        "tab_uasset": "UAsset 查看器",
        "mr_import": "导入文件",
        "mr_clear": "清空",
        "mr_import_title": "导入 MemReport 文件",
        "mr_file_filter": "MemReport 文件 (*.memreport *.txt *.log);;所有文件 (*)",
        "mr_loaded": "已加载 {} 个文件",
        "mr_sections": "数据分区",
        "mr_overview": "总览",
        "mr_empty_hint": "请点击「导入文件」加载 UE MemReport",
        "mr_file_path": "路径: {}",
        "mr_sections_count": "共 {} 个数据分区",
        "mr_section_name": "分区名称",
        "mr_section_type": "类型",
        "mr_section_detail": "详情",
        "mr_type_table": "表格",
        "mr_type_kv": "键值",
        "mr_type_raw": "原始文本",
        "mr_table_info": "{} 行 x {} 列",
        "mr_kv_info": "{} 个条目",
        "mr_raw_info": "{} 行",
        "mr_key": "键",
        "mr_value": "值",
        "mr_search": "搜索:",
        "mr_search_placeholder": "输入关键字筛选...",
        "mr_rows_total": "共 {} 行",
        "mr_rows_filtered": "显示 {} / {} 行",
        "mr_export_json": "导出 JSON",
        "mr_export_json_title": "导出 JSON 文件",
        "mr_json_filter": "JSON 文件 (*.json);;所有文件 (*)",
        "mr_json_exported": "JSON 已导出: {}",
        "mr_json_auto_saved": "JSON 中间数据已保存: {}",
        "mr_import_json": "导入 JSON",
        "mr_import_json_title": "导入 MemReport JSON 缓存",
        "mr_cache_loaded": "从缓存加载: {}",
        "mr_view_table": "表格",
        "mr_view_chart": "图表",
        "mr_view_pie": "饼图",

        # Comparison
        "cmp_title": "多报告对比分析",
        "cmp_info": "共加载 {} 个报告",
        "cmp_section": "对比分区:",
        "cmp_chart_type": "图表类型:",
        "cmp_chart_bar": "柱状图",
        "cmp_chart_line": "趋势图",
        "cmp_overview_summary": "整体指标概览",
        "cmp_col_metric": "指标",
        "cmp_no_summary": "未找到可汇总的整体指标",
        "cmp_no_numeric": "该分区无数值列可对比",
        "cmp_node": "多报告对比",

        # About
        "about_title": "关于 PatchTool",
        "about_text": "PatchTool v{version}\n\n一款可视化的文件夹比较与补丁工具。\n\n功能:\n- 文件夹差异比较\n- 生成/应用补丁\n- 文本文件 Diff 对比\n- UE MemReport 分析\n\n本软件完全基于 AI 书写，有少部分人工介入。",

        # Update
        "menu_check_update": "检查更新",
        "menu_release_history": "版本历史",
        "update_available_title": "发现新版本",
        "update_available_text": "发现新版本 {}，当前版本 {}。\n\n是否打开下载页面？",
        "update_up_to_date": "当前已是最新版本。",
        "update_check_failed": "检查更新失败: {}\n\n如无法连接 GitHub，请加 QQ 群 696021624 获取最新版本。",
        "release_history_empty": "暂无版本发布记录。",
        "release_loading": "正在加载...",
        "release_latest": "最新",
        "release_prerelease": "预发布",
        "release_view_on_github": "在 GitHub 上查看",
        "release_prev_page": "< 上一页",
        "release_next_page": "下一页 >",
        "release_page_label": "第 {} 页",
    },
    "en_US": {
        # Main Window
        "app_title": "PatchTool",
        "menu_file": "&File",
        "menu_tools": "&Tools",
        "menu_settings": "&Settings",
        "menu_help": "&Help",
        "menu_exit": "Exit",
        "menu_language": "Language",
        "menu_about": "About",
        "menu_theme": "Theme",
        "lang_chinese": "中文",
        "lang_english": "English",
        "tab_compare": "Folder Compare",
        "status_ready": "Ready",

        # Folder Selector
        "source_folder": "Source",
        "target_folder": "Target",
        "browse": "Browse...",
        "select_folder": "Select Folder",

        # Compare Widget
        "btn_compare": "Compare",
        "btn_generate_patch": "Generate Patch",
        "btn_apply_patch": "Apply Patch",
        "btn_swap": "Swap",
        "col_name": "Name",
        "col_size_left": "Size",
        "col_mtime_left": "Modified",
        "col_status": "",
        "col_name_right": "Name",
        "col_size_right": "Size",
        "col_mtime_right": "Modified",
        "status_added": "Added",
        "status_deleted": "Deleted",
        "status_modified": "Modified",
        "status_same": "Same",
        "compare_progress": "Comparing...",
        "compare_done": "Done: {} differences in {} files",
        "compare_no_diff": "Folders are identical ({} files)",
        "please_select_folders": "Please select two folders first",
        "folder_not_exist": "Folder does not exist: {}",

        # Filter toggles
        "filter_same": "Same",
        "filter_modified": "Modified",
        "filter_added": "Right Only",
        "filter_deleted": "Left Only",
        "filter_expand_all": "Expand All",
        "filter_collapse_all": "Collapse All",

        # Statistics
        "stats_total": "Total: {}",
        "stats_same": "Same: {}",
        "stats_modified": "Modified: {}",
        "stats_added": "Added: {}",
        "stats_deleted": "Deleted: {}",

        # Patch
        "save_patch": "Save Patch File",
        "patch_file": "Patch File (*.patch)",
        "patch_generated": "Patch generated: {}",
        "patch_generate_error": "Failed to generate patch: {}",
        "select_patch_file": "Select Patch File",
        "select_target_folder": "Select target folder to apply patch",
        "patch_applied": "Patch applied successfully to: {}",
        "patch_apply_error": "Failed to apply patch: {}",
        "no_diff_to_patch": "No differences to generate patch",
        "confirm_apply_patch": "Confirm Apply Patch",
        "apply_patch_warning": "The following operations will be performed:\n\nAdd {} files\nModify {} files\nDelete {} files\n\nContinue?",

        # Diff Viewer
        "diff_title": "File Diff - {}",
        "left_file": "Source File",
        "right_file": "Target File",
        "binary_file": "Binary file",
        "file_not_exist": "(File not found)",
        "line": "Line",
        "md5_label": "MD5",
        "md5_match": "Match",
        "md5_mismatch": "Mismatch",
        "hex_view": "Hex View",
        "text_view": "Text Diff",
        "offset_col": "Offset",
        "hex_col": "Hex",
        "ascii_col": "ASCII",
        "file_size": "Size: {}",
        "binary_identical": "Binary content is identical",
        "binary_diff_at": "First difference at offset 0x{:X}",
        "showing_hex": "Showing first {} bytes",
        "diff_view_split": "Split",
        "diff_view_unified": "Unified",

        # MemReport
        "tab_memreport": "MemReport Analyzer",

        # UAsset
        "tab_uasset": "UAsset Viewer",
        "mr_import": "Import Files",
        "mr_clear": "Clear",
        "mr_import_title": "Import MemReport Files",
        "mr_file_filter": "MemReport Files (*.memreport *.txt *.log);;All Files (*)",
        "mr_loaded": "{} file(s) loaded",
        "mr_sections": "Sections",
        "mr_overview": "Overview",
        "mr_empty_hint": "Click \"Import Files\" to load UE MemReport",
        "mr_file_path": "Path: {}",
        "mr_sections_count": "{} sections found",
        "mr_section_name": "Section",
        "mr_section_type": "Type",
        "mr_section_detail": "Detail",
        "mr_type_table": "Table",
        "mr_type_kv": "Key-Value",
        "mr_type_raw": "Raw Text",
        "mr_table_info": "{} rows x {} columns",
        "mr_kv_info": "{} entries",
        "mr_raw_info": "{} lines",
        "mr_key": "Key",
        "mr_value": "Value",
        "mr_search": "Search:",
        "mr_search_placeholder": "Filter by keyword...",
        "mr_rows_total": "{} rows",
        "mr_rows_filtered": "Showing {} / {} rows",
        "mr_export_json": "Export JSON",
        "mr_export_json_title": "Export JSON File",
        "mr_json_filter": "JSON Files (*.json);;All Files (*)",
        "mr_json_exported": "JSON exported: {}",
        "mr_json_auto_saved": "JSON intermediate data saved: {}",
        "mr_import_json": "Import JSON",
        "mr_import_json_title": "Import MemReport JSON Cache",
        "mr_cache_loaded": "Loaded from cache: {}",
        "mr_view_table": "Table",
        "mr_view_chart": "Chart",
        "mr_view_pie": "Pie",

        # Comparison
        "cmp_title": "Multi-Report Comparison",
        "cmp_info": "{} reports loaded",
        "cmp_section": "Section:",
        "cmp_chart_type": "Chart type:",
        "cmp_chart_bar": "Bar Chart",
        "cmp_chart_line": "Trend Line",
        "cmp_overview_summary": "Overview Metrics",
        "cmp_col_metric": "Metric",
        "cmp_no_summary": "No summary metrics found",
        "cmp_no_numeric": "No numeric columns in this section",
        "cmp_node": "Multi-Report Compare",

        # About
        "about_title": "About PatchTool",
        "about_text": "PatchTool v{version}\n\nA visual folder comparison and patching tool.\n\nFeatures:\n- Folder diff comparison\n- Generate/Apply patches\n- Text file diff viewer\n- UE MemReport analyzer\n\nThis software is entirely written by AI, with minimal human intervention.",

        # Update
        "menu_check_update": "Check for Updates",
        "menu_release_history": "Release History",
        "update_available_title": "Update Available",
        "update_available_text": "New version {} is available (current: {}).\n\nOpen download page?",
        "update_up_to_date": "You are using the latest version.",
        "update_check_failed": "Failed to check for updates: {}\n\nIf you cannot connect to GitHub, join QQ group 696021624 for the latest version.",
        "release_history_empty": "No releases found.",
        "release_loading": "Loading...",
        "release_latest": "Latest",
        "release_prerelease": "Pre-release",
        "release_view_on_github": "View on GitHub",
        "release_prev_page": "< Prev",
        "release_next_page": "Next >",
        "release_page_label": "Page {}",
    },
}


class I18n(QObject):
    language_changed = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self._language = "zh_CN"

    @property
    def language(self):
        return self._language

    def set_language(self, lang: str):
        if lang in TRANSLATIONS and lang != self._language:
            self._language = lang
            self.language_changed.emit(lang)

    def tr(self, key: str) -> str:
        text = TRANSLATIONS.get(self._language, {}).get(key, key)
        if "{version}" in text:
            from .version import __version__
            text = text.replace("{version}", __version__)
        return text


# Global singleton
i18n = I18n()


def tr(key: str) -> str:
    return i18n.tr(key)
