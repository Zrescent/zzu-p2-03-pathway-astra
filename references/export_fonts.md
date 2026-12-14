# 导出与字体规范（export & fonts）

## 交付格式

| 文件 | 角色 | 参数 |
| --- | --- | --- |
| `figure.svg` | 分层可编辑源文件 | 顶层 `<g id="layer-...">` 分层；文字为 `<text>`，不转曲；节点/边带 `data-id`、`data-source-*` |
| `figure.png` | 栅格预览 | ≥ 300 dpi，白色背景，尺寸与画布一致 |
| `figure.pdf` | 矢量预览 | 矢量输出，字体嵌入，页面尺寸与画布一致 |
| `model.json` | 可追溯模型 | 实体/关系/区室/证据的完整 JSON，与图一一对应 |
| `check.json` | 校验报告 | 方向、端点、图例、重叠、同名消歧检查结果 |
| `result.json` | 运行结果 | 保留 `case_id` 与 `output_contract` 全字段，附来源/状态/不确定项/局限/变更 |

## SVG 要求

- 使用 `<?xml version="1.0" encoding="UTF-8"?>`，`width`/`height`/`viewBox` 明确。
- 图层顺序：`layer-compartments` → `layer-relations` → `layer-entities` → `layer-legend` → `layer-annotations`。
- font-family 回退链：`Arial, Helvetica, 'Noto Sans', 'Noto Sans CJK SC', 'Source Han Sans SC', sans-serif`，避免中文乱码/方框。
- 颜色同时用形状/线型/端点区分，不单独依赖颜色；优先选用对色觉障碍友好的配色（已内置）。

## PNG 要求

- 300 dpi（默认），白色不透明背景，长宽与 SVG 画布一致。
- 渲染后端优先 `cairosvg`；不可用时回退 `svglib` + `reportlab`，并在 `result.json.render_backend` 记录实际后端。

## PDF 要求

- 矢量 PDF，文字可选（不转曲）、字体尽量嵌入。
- `cairosvg` 生成的 PDF 嵌入字体；回退 `svglib`+`reportlab` 时为矢量绘图对象。

## 字体缺失与导出失败的处置

- 渲染后端都不可用时：仍交付 SVG 与 model.json/check.json，`result.json.status=partial`，在 `limitations` 写明 “PNG/PDF 未渲染” 及原因，不伪造空白占位图。
- 中文方框/乱码：先检查 font-family 回退链与系统 CJK 字体；仍失败则用英文标签并在 `limitations` 记录。
- 重叠/溢出：调整 `position`、`bounds`、画布尺寸或减字号，重跑 `check_svg.py` 直至无硬错误。
