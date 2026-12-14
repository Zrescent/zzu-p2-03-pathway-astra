---
name: biological-mechanism-pathway
description: >
  从已发表文献（论文 PDF、正文、图注、表格）抽取生物机制/信号通路中的实体与关系，
  生成按区室布局、分图层的可编辑 SVG 通路图，并导出真实 PNG/PDF 预览与可核验的
  result.json。触发场景：需要依据原始文献绘制或修订“生物机制图 / 通路图 / 信号通路
  示意图 / 分子互作图”，且必须区分基因、蛋白、家族、复合物、物种与区室、核对激活/
  抑制/结合/修饰/转运的方向与不确定性。不触发：统计图表与数据绘图、实验流程图、
  Graphical Abstract 海报、科普插画，也不得推演文献未明确给出的新机制、实验步骤或
  优化干预。
---

# 生物机制图与通路图（biological-mechanism-pathway）

本 Skill 把“读原始文献 → 抽取实体关系 → 布局绘图 → 导出 → 校验”做成一条可复核的
链路。核心承诺：**图上每个节点、每条边都能回到原始文献的某页/某图/某句；交付物同时
包含可继续编辑的分层 SVG 与真实 PNG/PDF 预览；不补造机制。**

## 1. 输入发现（在 /input 内读真实文件）

1. 读 `/input/case.json`：取 `case_id`、`output_contract`（**逐字段完整保留到
   result.json**）及任务约束。
2. 读 `/input/task.md`：确认题目要求、目标格式、画布/分辨率/字体等硬约束。
3. 列出并读取 `/input` 下全部实际材料（PDF、图片、文本、表格）。PDF 用 `pdftotext`
   或已解析的文本层读取；只依据真实文件内容，不凭文件名、领域标签或预设答案补造。
4. 建立检查表：原始材料清单、可编辑范围、禁止改动项、目标格式、output_contract 逐项。

## 2. 抽取（LLM 判断，规则见 references/）

按 `references/entity_typing.md` 抽取实体：区分 **gene / protein / family / complex /
rna / compound / species / compartment**，保留 `original_name`、`synonyms`、物种、
区室与 `source{locator, verbatim}`。同名不同类/不同物种必须拆成不同 `id`。

按 `references/relation_mapping.md` 抽取关系：只取原文**明确给出**的 **activation /
inhibition / binding / modification / transport**，归一被动句（`from`=作用者、
`to`=被作用者），记录 `asserted_regulator`/`asserted_target` 供方向复核，登记
`uncertainty` 与反馈环。**不得**推演新机制、补中间步骤、画未明说的因果边。

## 3. 写模型

把抽取结果写成 `<work>/model.json`（`work` 默认 `/app/work`）。schema 见
`scripts/schema.py` 顶部注释；字段：`title`、`canvas`、`compartments`、
`entities`、`relations`、`feedback_loops`、`uncertainty_notes`、`source`。
不确定项放进 `uncertainty_notes`，缺材料/无法判定单独记录，不硬画。

## 4. 执行脚本（确定性步骤，脚本在 scripts/ 下）

脚本只接受显式输入输出路径，失败返回非零。顺序执行：

```
python scripts/pipeline.py --input /input --work /app/work --output /app/output
```

`pipeline.py` 会依次：读 model.json → 生成分层 `figure.svg` → 渲染 `figure.png`/
`figure.pdf` → 写 `check.json` → 写 `result.json`。也可分步运行：

- `python scripts/svg_builder.py model.json --out figure.svg`
- `python scripts/render.py figure.svg --png figure.png --pdf figure.pdf --dpi 300`
- `python scripts/check_svg.py model.json figure.svg --out check.json`
- `python scripts/write_result.py --case case.json --model model.json --check check.json \
   --artifact figure.svg --artifact figure.png --artifact figure.pdf --backend cairosvg --out result.json`

## 5. 依赖

- Python ≥ 3.8，标准库即可生成 SVG 与校验。
- 渲染 PNG/PDF：优先 `cairosvg`，回退 `svglib`+`reportlab`（见 `references/export_fonts.md`）。
  还可用 resvg-py + Pillow（栅格 PDF）。全部缺失时仍交付 SVG/model/check，`result.json.status=partial` 并如实说明未渲染原因。

## 6. 失败分支与异常处理

- 材料缺失 → `status=partial`/`incomplete`，`limitations` 写明缺什么，不伪造。
- 方向/端点颠倒、图例不符 → `check_svg.py` 报 `fail`，先修复 model 再重跑。同名异类会发出警告，核对后在显示名中明确区分。
- 渲染后端缺失 → 保留 SVG 与校验报告，PNG/PDF 缺失在 result.json 中说明。
- 描述矛盾 → 保留冲突证据与限定词，列入 `uncertainty_notes`，不擅自选一边。
- 预算紧张 → 尽早落盘首版 SVG 与 result.json，再增量完善。

## 7. 输出与复核

`/app/output` 交付：`figure.svg`、`figure.png`、`figure.pdf`、`model.json`、
`check.json`、`result.json`。result.json 必须含：`case_id`（原样）、
`output_contract`（全字段原样）、`status`、`sources`、`uncertainty`、`changes`、
`limitations`、`render_backend`、产物清单。

- **原稿与修改**：`model.json` 是保留的原始抽取稿（可编辑事实来源），随输出一并
  交付；若在起始稿或上一版模型上修改，逐条写入 `result.json.changes`
  （before/after/理由/未改内容/回退方式），不得静默覆盖。
- **来源**：每个实体/关系在 `result.json.evidence` 中携带 `locator` 与 `verbatim`，
  可回到原文。
- **导出检查**：`check.json` 记录方向、端点、图例、重叠、同名消歧的逐项结果，
  `render_backend` 记录 PNG/PDF 实际渲染后端。

## 8. Astra 1.1 操作补充

先区分编辑和新绘。以下命令从 /skills/weekly-skill 运行。每次使用空目录，将前版存入 work 后再重跑，避免引用旧预览。以原文和任务为准，只表达既有结论。对照原始图版检查视角、区室边界、上下游顺序、反馈转折和每一处限定词。无法证实的关系不画。需要数值编码时单独保留原表行列、变换、单位、阈值和缺失值规则，并用同一函数生成图例与对象样式。默认配色仅编码关系类型，不暗示定量变化。

### 起始 SVG 编辑

先核实可编辑范围。以下仅为抽象语法示例。已有静态 SVG 内独立 text 或 tspan 有唯一 ID 时，将补丁写入 /app/work/patch.json。

    {"file":"draft.svg","edits":[{"id":"a","before":"C","after":"C2","locator":"task.md:1","reason":"按任务指定更名"}]}

    python scripts/edit.py /input /app/work/patch.json /app/output

交付 original.svg 原始字节、figure.svg、PNG、PDF 和含哈希与回退说明的 result.json。只对可信静态稿运行。XML 重新序列化可能改变前缀和注释，需比对未改区域。旧值冲突、无 ID、外链、样式表等会中止。其他稿件应在工作副本上使用适配源格式的编辑器，保留原件和对象级差异，重新导出并检查。无法保持语义或格式时标 partial。不得把新绘图当原稿修改。若修改本工具的模型，优先改 model.json，加入 changes 数组，重跑 pipeline 保持标签与证据一致。

### 新绘最小模型与对照复核

假设合成材料 source.txt 第一行为 A activates B.。将下列 JSON 写入 /app/work/model.json，使用第 4 节命令。支持 show_title，开启时需预留顶部 50 px。右上方为图例预留至少 210 px 宽，逐项检视实际高度。

    {"schema_version":"1.0","title":"Example","canvas":{"width":950,"height":520},"compartments":[],"entities":[{"id":"A","label":"A","molecule_type":"protein","position":{"x":120,"y":220},"source":{"locator":"source.txt:1","verbatim":"A activates B."}},{"id":"B","label":"B","molecule_type":"protein","position":{"x":340,"y":220},"source":{"locator":"source.txt:1","verbatim":"A activates B."}}],"relations":[{"id":"r","type":"activation","from":"A","to":"B","sign":"positive","asserted_regulator":"A","asserted_target":"B","source":{"locator":"source.txt:1","verbatim":"A activates B."}}]}

预期 SVG 包含 A→B 和绿色箭头图例。分别删除 A.source、把 sign 改为 negative、交换 from/to，逐次恢复原模型并查看 check.json。检查器仅核对来源字段和模型一致性，仍须亲自回查原句。材料完全嵌在任务文件中时，核实后可设 embedded_evidence 为 true。将未解决问题写入 limitations 数组。

优先 CairoSVG（pip install cairosvg，需系统 Cairo）。安装受限时使用已有后端。可选 pip install resvg-py Pillow。矢量 PDF 有硬性要求时栅格回退须标 partial。导出头尾及像素尺寸只作初筛，需打开 PDF 和 PNG 核对箭头、字体、图例、裁切、重叠、分辨率和原稿差异。若失败，修复后重跑，未修复问题写回 result.json 并降级状态。逐项填写原契约要求的结果字段，保留原 output_contract。

