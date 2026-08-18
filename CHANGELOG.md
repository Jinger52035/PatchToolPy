# Changelog

## v1.3.0

- 双 Cython 解析器：新增 `property_parser_cy`，解析性能提升
- 新增 `build.bat` 一键打包，`build_cython.bat` 单独重编译 pyd
- 设置与缓存改为存放在 exe 同级 `cache/` 目录，不再写入注册表
- 新版本提示优化：同一版本只在启动时弹一次
- 同步 AssetGUI 列宽采样、渲染批量更新、NameMap tooltip 大表跳过等性能优化
- 差异统计页新增"导出选中行 JSON"功能
