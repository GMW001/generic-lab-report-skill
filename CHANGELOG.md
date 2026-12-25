# 更新记录

## 0.1.0（2026-12-25）

- 新建通用实验报告 Skill 仓库骨架；迁入[设计共识](docs/通用实验报告Skill设计方案.md)。
- 新增通用核心原型：
  - `core/template_parser.py`：模板候选区域、结构指纹、字体行距线索；
  - `core/settings_resolver.py`：默认设置与汇总说明；
  - `core/fill_planner.py`：按已确认编号/名称解析本次填充范围；
  - `core/profile_store.py`：本地档案、索引、原子写 JSON；
  - `core/cli.py`：`inspect` / `defaults` / `plan` 原型命令；
  - `tests/test_core.py`：5 个核心单元测试。
- 迁入原 v1.3.41 `pdsu-data-structures` 领域包，原自动填充、流程图、截图与防雷同能力保留。
- 通用 Word 渲染、首次学习向导完整状态机、领域适配仍未实现。
