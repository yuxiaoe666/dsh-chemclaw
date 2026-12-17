---
name: molecule-report
description: 用 chem MCP 工具（PubChem + RDKit）查证化合物身份、物性与安全性并出结构图的标准流程——名称必须经 PubChem 解析、物性必须交叉验证、查不到就明确拒答，绝不凭记忆编造分子式或 SMILES。
whenToUse: 用户问到一个具体化合物/药物/分子时使用——问名称或身份、分子式、分子量、LogP/TPSA 等性质、GHS 危害与安全性、要结构式或反应式图片、名称与 SMILES 互转、或要核对两个来源的数据。
---

# 化合物查证报告（molecule-report）

工具是**自建的 chem MCP server**（`mcp__chem__*`，stdio，底层 PubChem PUG-REST + 本地 RDKit）。
它存在的唯一理由是：让"化合物的事实"来自数据库和计算，而不是来自模型的记忆。

## 一、三条铁律

1. **名称 → 结构只有一条通道**：`mcp__chem__resolve_name`。
   绝不凭记忆写分子式、分子量或 SMILES —— 记忆里的 SMILES 是幻觉，不是数据。
2. **每个数字都要带来源**（CID 或 URL）。
   工具**报错就是"查不到"**：这时正确回答是"PubChem 里查不到，我不做推测"，不是换一个近似名字再试、更不是编一个。
3. **要结构就给图**：用 `mcp__chem__draw_structure` / `mcp__chem__draw_reaction` 生成，
   并把返回的**本地文件路径**交给用户；不要用文字描述"它长什么样"来替代图。

## 二、标准流程（拿到一个化合物名）

```
1. mcp__chem__resolve_name(name=...)                    # 名字 → CID + SMILES + 分子式 + 分子量
2. mcp__chem__calculate_properties(smiles=..., cross_check=True)  # 用上一步返回的 SMILES；RDKit 算物性并与 PubChem 对账
3. mcp__chem__compound_overview(identifier="<cid>", id_type="cid")  # 要 GHS / 实验物性 / 毒性 / 用途的完整档案时
4. mcp__chem__draw_structure(name=...)                  # 出图（name= 会自己走 PubChem；也可直接给 smiles=）
5. 按第五节模板输出报告
```

问"这化合物是什么/给我详细资料"时，**第 3 步可以直接替代 1–2 步**（`compound_overview` 一次给全），
只有需要画图或做交叉验证时才再补 1/2/4 步。

只有一步就够时不要硬凑流程：只问"分子量多少"→ 第 1 步即可；只问"这结构合法吗"→ `calculate_properties` 即可。

## 三、工具速查

| 工具 | 签名要点 | 什么时候用 |
|---|---|---|
| `resolve_name` | `(name)` → cid/smiles/formula/mw/inchi_key/iupac_name/source，外加 `resolved_name`/`alias`/`origin` | 任何"名字 → 数据"的起点。**中文名三级解析**：本地别名表 → 机器翻译（MyMemory，`alias.kind` 会写明「请核对译名」）→ 原样查 → 报错；歧义缩写直接拒答 |
| `calculate_properties` | `(smiles, cross_check=False)` → RDKit 描述符（含 `is_chiral`/`origin`）+ `canonical_smiles` + **`diagnostics`**（电荷/自由基/同位素/芳香环）+ `stereo` + **`chirality`**（整体手性判定）+ **`anomalies`**；`cross_check=True` 时另附 `cross_check`（与 PubChem 对分子式/MW） | 要 MW/精确质量/LogP/TPSA/HBD/HBA/环/可旋转键；校验用户给的 SMILES；判定**手性原子 ≠ 手性分子**；出报告前对一遍库 |
| `draw_structure` | `(smiles="", name="", fmt="png", width=520, height=420, annotate_stereo=True, highlight_smarts="", annotate_indices=False)` | 出单个结构图；`highlight_smarts` 可高亮官能团/骨架；`annotate_indices=True` 在图上印原子编号 |
| `parse_structure` | `(source, fmt="png", width=560, height=440, annotate_indices=True)` —— 带结构扩展名（.mol/.sdf/.smi/.mol2/.pdb/.inchi/…）的单行字符串当**文件路径**，否则当**粘贴的文本**（SMILES / molblock V2000、V3000 / InChI） | **结构入口**（详见第九节）：用户画好导出的文件、或直接粘 molblock/InChI 时用。返回规范 SMILES、物性、立体化学、原子编号表 + 带编号的结构图 |
| `compound_overview` | `(identifier, id_type="auto", top_synonyms=8, width=560, height=440)` | **「概览型」一站式档案**：问"这个化合物是什么/给我详细资料"时**优先用它**。一次返回身份、计算描述符（PubChem + RDKit 并列）、实验物性、GHS、毒性、用途、数据完整度与缺口，已是 Markdown 可直接转述 |
| `draw_reaction` | `(reaction_smarts, fmt="png", width=900, height=320)`，形如 `CC(=O)O.CCN>>CC(=O)NCC` | 出反应式图（注意参数名是 `reaction_smarts`，不是 `smiles`） |
| `chembl_profile` | `(identifier, max_targets=10)` — **默认不注册**，需 `CHEM_MCP_ENABLE_CHEMBL=1` | 药物档案：问"这药干什么的/靶点/适应症/到哪一期"时用（试剂、无机物 ChEMBL 没有，会明确拒答） |
| `chembl_activities` | `(identifier, activity_type="", min_pchembl=0, limit=20)` — 同上，默认不注册 | 具体活性数据：IC50/Ki 数值、pChEMBL、文献。pChEMBL 6≈1µM、7≈100nM |
| `wiki_summary` | `(name, lang="auto")` | **背景资料**（历史/用途/发现经过）。直连不通会自动切代理；数值一律以 PubChem/ChEMBL 为准 |
| `property_lookup` | `(query, limit=5)` | **先查这个**：溶剂/试剂的沸点、密度、折光率、GHS——本地库离线秒回，别为这些去调 `compound_overview`。中英文名/缩写都行（DCM、tBuOK、四氢呋喃） |
| `plan_stoichiometry` | `(reaction, limiting_mmol, equivalents="", limiting="0", yield_percent=100)` | 投料量：质量（mg）和液体体积（µL），**不用先查理化性质**——MW 由结构算，密度来自本地库 |
| `search_similar` | `(smiles, threshold=90, max_records=15)` | 相似结构：找类似物、看 SAR。**接口只给排序不给分值，绝不要自己编相似度数字** |
| `search_substructure` | `(smiles, max_records=15)` | 子结构/骨架检索：查"哪些化合物含这个片段" |
| `analyze_reaction` | `(reaction)` → 断键/成键/键级变化 + 元素配平核对 | 需要**带原子映射号**的反应式（无映射直接拒答）；只做图差，**不做**人名反应/机理判断 |
| `name_reaction` | `(reaction)` → 识别名称 + RXNO 标准编号 | **人名反应识别**：普通反应式即可（不要映射），528 条 SMIRKS + 686 个 RXNO 类；没匹配上就说词库没收录，别自己补一个名字 |

## 四、容易踩的坑

- **`draw_reaction` 的参数叫 `reaction_smarts`**，不是 `smiles`；写错了就是无效调用。
- `draw_structure` 的 `name=` 和 `smiles=` 二选一；**给 `name=` 时它内部仍然走 PubChem**，等于顺带做了一次溯源。
- PubChem 的字段已改名：请求 `CanonicalSMILES` 会被解析成 `ConnectivitySMILES`。**立体信息在 `SMILES` 字段里**，连通性在 `ConnectivitySMILES`。
- 立体化学：要区分对映体，SMILES 必须带 `@`/`@@`；`annotate_stereo=True` 会在图上画楔形键并标 (R)/(S)。
- **盐型/水合物陷阱**：名字命中的可能是盐酸盐或水合物，MW 与游离碱不同。报告里要写清命中的是哪个 CID、什么形式。
- 中文提问可以用中文答，但**化合物名优先用英文/通用名**去查，PubChem 对中文名的支持有限。
- 出图后本地文件在 `python\out\`（由 `CHEM_MCP_OUT_DIR` 决定），文件名带 CID 和时间戳。

## 五、报告模板

```markdown
### <化合物名>（PubChem CID <cid>）
- **分子式 / 分子量**：C9H8O4 / 180.16
- **规范 SMILES**：CC(=O)Oc1ccccc1C(=O)O
- **关键性质**：XLogP 1.2，TPSA 63.6，HBD 1 / HBA 4，可旋转键 3（RDKit 2026.03.3）
- **交叉验证**：RDKit 180.159 vs PubChem 180.16，Δ=0.001 → 一致
- **安全性（GHS）**：信号词 Warning；象形图 GHS07/GHS08；主要危害 H302 吞咽有害、H315 皮肤刺激 …
- **结构图**：`<本地 png 路径>`
- **来源**：https://pubchem.ncbi.nlm.nih.gov/compound/<cid>
```

## 六、现在做不到的事（要直说，别硬答）

- **生物活性 / 靶点 / IC50 / 适应症** → 还没有 ChEMBL 工具。明确告诉用户"当前工具查不到，需要接 ChEMBL"。
- **相似性检索、子结构检索、3D 构象、批量表格、谱图（NMR/IR/MS）解读** → 没有对应工具。
- 遇到这类问题，标准答法是：说明能力边界 + 给出目前能确定的部分（结构、物性、GHS），不要用训练记忆里的数字填空。

## 七、立体化学：手性原子 ≠ 手性分子（用户纠正，2026-10-13）

**立体中心是原子级的局部性质，分子手性是整体性质。两者必须分开报，不许互推。**

- **手性原子（立体中心）**：该原子连有 4 个互不相同的取代基。局部判据，满足就是满足。
- **手性分子**：整个分子**不含**镜面 / 对称中心 / S_n 这类反常对称元素。整体判据。
- **有立体中心 ≠ 分子有手性**。内消旋（meso）型分子有立体中心，但中心两两互为镜像而抵消，整体非手性。
  - 经典：meso-酒石酸 (2R,3S)-HOOC–CH(OH)–CH(OH)–COOH —— 两个立体中心，非手性。
  - 本会话实测：**降冰片烯** CID 638051，桥头 C1/C4 是**真立体中心**（RDKit 标 (1S,4R) 是对的），
    但分子有镜面 → 整体非手性。**不要把桥头碳说成"假手性中心 / para-stereocenter"，那个术语指另一回事**
    （本身不构成差异、只因分子另有手性中心才用小写 r/s 区分的原子）。

**可执行判据（2026-10-14 起已内置，不用再手算）**：直接读 `calculate_properties(smiles)["chirality"]`：

- `is_chiral: true/false` + `evidence` 一句话给出理由（如"有 2 个真立体中心，但把 [2, 4] 反构型后得到同一分子（镜面对称/内消旋）→ 原子有手性，分子整体非手性"）；
- `is_chiral: null` ⇒ **无法判定**（有未定义的立体中心，或中心数 > 8）→ 不许猜，先让用户补全立体化学；
- 立体中心个数在 `properties.stereocenters`，**两个数必须分别报**。
- 实现原理：按子集反转立体中心，只要**任一**反转能得到与原分子相同的规范 SMILES，就说明存在镜面对称 → 非手性。

| 化合物 | `chirality.is_chiral` | 结论 |
|---|---|---|
| 降冰片烯 `C1C[C@H]2C[C@@H]1C=C2` | `false` | **非手性**（有 2 个真立体中心） |
| meso-(2S,3R)-丁二醇 `C[C@H](O)[C@H](O)C` | `false` | **非手性**（内消旋） |
| (2S,3S)-丁二醇 `C[C@H](O)[C@@H](O)C` | `true` | 手性 |
| (R)-2-丁醇 `CC[C@@H](C)O` | `true` | 手性 |
| (S)-CBS `CB1OC(c2ccccc2)(c2ccccc2)[C@@H]2CCCN12` | `true` | 手性（PubChem 两个 CID：2734713 / 9838490） |
| `CCC(C)O`（立体未定义） | `null` | 无法判定 |

**报告口径**：写"立体中心 N 个"和"分子是否手性"两件事；只报前者会让读者误以为能拆对映体。

## 八、缩写与别名：用缩写说话，别擅自展开结构（用户要求，2026-10-13）

有机化学的日常语言是缩写。**用户用缩写提问，就用缩写回答，不要把结构式全写出来。**

PubChem 的同义词索引**能认相当多缩写**（本会话实测），但**不是全部**：

| 查询串 | 结果 | CID |
|---|---|---|
| `AIBN` | ✅ 偶氮二异丁腈 C8H12N4（PubChem 同义词索引直查） | 6547 |
| `TsCl` | ✅ 对甲苯磺酰氯 C7H7ClO2S | 7397 |
| `t-BuOK` | ✅ 叔丁醇钾 C4H9KO | 23665647 |
| `CBS catalyst` | ⚠️ **歧义拒答** —— 本地别名表测出 (S)/(R) 两个常见指代，工具直接报错让用户选 | — |
| `(S)-2-methyl-CBS-oxazaborolidine` | ✅ | 2734713 |
| `(R)-2-methyl-CBS-oxazaborolidine` | ✅ | 9838490 |
| `阿司匹林` / `乙酰水杨酸` | ✅ 中文名走本地别名表换成英文通用名再查 | 2244 |

**查不到时唯一允许的补救**：把缩写**展开成系统名 / IUPAC 名**再查一次（缩写 → 系统名是同一化合物的
两种写法）。**绝不能换成另一个"差不多"的化合物**；展开也失败就按铁律 2 拒答。
反过来也一样：回答时如果用户用的是缩写（tBuOK、AIBN、TsCl、CBS），正文就用缩写，别换成学名。

**2026-10-14 起的两条新机制**（都在 server.py 里，不靠模型记忆）：

- **中文名别名表**（`ZH_ALIASES`，40 条）：`resolve_name("阿司匹林")` 会先本地换名成 `aspirin` 再查 PubChem，
  返回里多两个字段 `resolved_name`（真正去查的名字）和 `alias`（换名记录）。**表里不存 SMILES、也不存 CID** ——
  CID 永远由 PubChem 给，所以这张表不可能变成幻觉源。查不到时会明确告诉你"已按别名表换成 X 后仍查不到"。
- **歧义缩写必须拒答**（`ABBREV_HINTS`）：`CBS catalyst` 这类一个缩写对应多个化合物的，工具直接抛错并列出
  候选（含该用哪串去查），**绝不替用户二选一**。遇到这个错，就把候选原样报给用户让他选。
- 新增缩写/中文名请改 server.py 里的这两张表（表里只写"名字"，不写结构）。

## 九、用户直接给结构：`parse_structure` 统一入口（2026-10-14 新增，12 月合并）

用户说"这个分子我画给你"时，**不要逼他用语言描述**。三条路，按优先级：

1. **他给文件路径**（工作区里的，或拖进对话产生的附件路径）→ 直接 `parse_structure(source="<路径>")`。
   支持 `.mol/.mdl/.sdf/.sd/.mol2/.pdb/.inchi/.smi/.smiles/.txt`（`.smi/.txt` 每行一条，`#` 开头是注释行）。
   返回：规范 SMILES、物性、立体信息、**原子编号表**，以及**图上印着编号**的结构图。
2. **他给 SMILES / molblock / InChI 文本**（例如从画板里"复制 molblock"后直接粘进来）→ `parse_structure(source=...)`，
   自动识别格式，返回同一套字段（含原子编号表）。只想快速出图也可用 `draw_structure(smiles=...)`；
   要指代具体原子时加 `annotate_indices=True`。**别把 molblock 塞进 `draw_structure(smiles=)`** —— 那是 SMILES 专用参数，会直接报错。
3. **他说不清、也没文件** → 让他直接用 **DSH 侧栏的「分子画板」**（chem-board 插件）：画完点「复制 molblock」粘进对话，
   走第 2 条。也可以先用任何画图软件（KingDraw / ChemDraw / Ketcher）画完导出 `.mol` 再给路径。
   （画板只负责忠实导出 V2000 molblock，芳香性/立体化学/规范化都由 `parse_structure` 这边的 RDKit 判读。）

规矩：

- 拿到文件后**先把图连同编号回给他确认**（"图上 8 号是氮，你指的是它吗"）再往下讲；**不要自己认原子**。
- 编号一律以**本工具返回的图**为准（RDKit canonical rank，实测跨会话稳定）；不要拿别的软件的编号去对。
- `records > 1` = 多记录 SDF：**先问他要哪一条**，别默认取第一条。
- 解析不出分子就按铁律 2 拒答（工具本身会直接报错，不会给占位图）。
- 路径基准：绝对路径，或相对 `CHEM_MCP_WORKSPACE`（默认 = 本包根目录；可用 CHEM_MCP_WORKSPACE 覆盖）。

## 十、出处与措辞：五档说话方式（2026-10-14 新增）

**每个数字都必须能回答"这是查来的还是算来的"。** 工具现在直接给 `origin` 字段：

| origin 值 | 含义 |
|---|---|
| `PubChem 数据库实测（非计算）` | 库里的实验/汇编值，带 CID 与 URL |
| `RDKit 计算值（非实验值）` | 模型算出来的（logP 是 Crippen 碎片法、TPSA 是 Ertl 法…），**不是测出来的** |

报告里要按下面五档措辞，**不许把推断说成事实**：

1. **实测**（库里查到的、工具算出的确定值）→ 直接陈述 + 给 CID/URL。
2. **多来源分歧**（PubChem 内部就有多份报告，比如阿司匹林的 H302 出现带百分比和不带百分比两条）
   → 两个都列，说明是"同一字段的多个来源"，不替用户选。
3. **定义差异**（如 PubChem 报 HBA 4 / 可旋转键 3，RDKit 报 3 / 2）→ 明说"这是**定义差异**，不是谁错了"。
4. **推断**（没有库、没有工具，只能从结构规律推）→ 必须写"**推断**："开头，并给出依据与不确定性。
5. **不确定 / 查不到** → 直接说"查不到 / 无法判定"，**绝不用训练记忆填空**。典型：`is_chiral: null`、
   PubChem 无 GHS 记录、中文名不在别名表且 PubChem 不认。

另外：`calculate_properties` 现在还会返回 `anomalies`（`formal_charges` / `radicals` / `isotopes` /
`unassigned_stereocenters`）。**看到非空就先说结构上的异常**（比如"这是个带正负电荷的盐"或"这条 SMILES
里有未定义的立体中心"），再讲其他性质 —— 计划第 1 条要的就是这个。
