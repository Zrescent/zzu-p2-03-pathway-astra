# 关系类型与视觉映射（relation mapping）

只画原文**明确给出**的关系。激活、抑制、结合、修饰、转运五类关系映射到不同线型、端点与图例；方向、分支、反馈环与不确定性分别处理。

## 五类关系的判定与视觉映射

| 类型 | 原文典型动词 | sign | 线型 | 端点 | 颜色 |
| --- | --- | --- | --- | --- | --- |
| `activation` | activate / stimulate / promote / induce / up-regulate / 激活 / 促进 / 上调 | positive | 实线 | 实心箭头 → | 绿 #1B7837 |
| `inhibition` | inhibit / suppress / block / repress / down-regulate / antagonize / 抑制 / 阻断 | negative | 实线 | 短垂直线 ⊣ | 红 #B2182B |
| `modification` | phosphorylate / dephosphorylate / ubiquitinate / methylate / acetylate / 磷酸化 / 泛素化 | unknown（无明确效应时） | 虚线 | 实心箭头 → | 蓝 #2166AC |
| `binding` | bind / interact / associate / form a complex / 结合 / 相互作用 | neutral | 虚线 | 无箭头（连接线） | 灰 #4D4D4D |
| `transport` | transport / translocate / import / export / secrete / 转运 / 转位 / 入核 | neutral | 实线 | 空心箭头 ⇥ | 紫 #762A83 |

## 方向（from / to）

- `from` 永远是**作用者（regulator / 来源）**，`to` 永远是**被作用者（target / 去向）**，箭头/短线端点画在 `to` 端。
- 被动句先归一为主动：原文 “MEK is activated by RAF” → `from=RAF, to=MEK`。
- 修饰关系 `from`=酶/修饰源，`to`=底物；转运关系 `from`=起始区室节点，`to`=目标区室节点（跨区室时允许一端为区室）。
- 每条关系记录 `asserted_regulator` / `asserted_target`（原文中命名的作用者与被作用者），供 check_svg.py 检查端点是否颠倒。

## 分支

- 一个作用者作用于多个靶点，拆成多条独立关系，不合并成一条“一分多”的粗线；每条关系各自保留证据。
- 分支处不加方向性推断：原文只写 “A 激活 B 和 C” 时，画两条 A→B、A→C。

## 反馈环

- 若若干关系构成闭环（如 A→B→C→A），在 `feedback_loops` 中登记 `kind`（`negative_feedback` / `positive_feedback` / `feedback`）与组成该环的 `relation_ids`，并在图上标注。
- 反馈环只有在原文明说“反馈/负反馈/正反馈”或由多条明说关系闭合时才算；不得为凑成闭环补一条未明说的边。

## 不确定性

- 原文含 “may / possibly / suggested / might / unclear / controversial / 可能 / 提示 / 尚不明确” 时，该关系 `uncertainty=stated`，图上以点线加 “?” 标注，并写进 `uncertainty_notes`。
- 完全由多条间接证据拼出、原文未直接陈述的关系，`uncertainty=inferred` 且**默认不画为实边**，只在不确定项中记录，避免把推测画成事实。
- 不得把 “possibly” 升级成确定箭头，也不得把确定关系降级为推测。

## 禁止项

- 不得推演新机制、补中间步骤、预测下游效应，不得添加文献未给出的因果链。
- 不得把 “binding（结合）” 画成 “activation（激活）”，把 “phosphorylation（修饰）” 画成 “inhibition（抑制）”。
- 不得只靠颜色区分关系类型：线型与端点必须同时区分（图例逐项对应）。
