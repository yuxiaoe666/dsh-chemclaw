# chem-mcp — 自建化学 MCP server

给 DeepSeek Harness 用的化学工具：**PubChem 负责"事实"，RDKit 负责"计算和画图"**。
MIT 许可，全部代码在本仓库内（`server.py`，单文件 ~430 行），不依赖任何第三方 MCP 服务器。

## 为什么自己写（而不是装现成的）

| 选项 | 结论 |
|---|---|
| cyanheads/pubchem-mcp-server、tandemai-inc/rdkit-mcp-server | 都可用（Apache-2.0 / MIT），但要 npx、要联网画图、工具集远多于 MVP 所需 |
| Augmented-Nature/ChEMBL-MCP-Server | **不可用**：非商业许可，禁止再分发 |
| chemdraw-mcp | 需要 playwright + chromium，且底层是商业 ChemDraw 生态 |
| **自己写（本目录）** | RDKit 已装在 Windows 本机，画图零网络；工具面窄、行为可控；许可干净 |

## 工具（13 个注册，注册后名字形如 `mcp__chem__<tool>`；另有 2 个 ChEMBL 工具默认关闭）

| 工具 | 作用 |
|---|---|
| `resolve_name` | 化合物名称 → 结构。**强制走 PubChem**；解析顺序：本地别名表（中文名约 75 条 + 歧义缩写拦截）→ **中文名机器翻译成英文再查（MyMemory，结果标注「请核对」）** → 原样去查 → 查不到直接报错 |
| `calculate_properties` | RDKit 计算：分子式、MW、精确质量、LogP、TPSA、HBD/HBA、可旋转键、环、立体中心 + **`chirality`（分子整体是否手性）** + **`anomalies`（形式电荷/自由基/同位素/未定义立体中心）** + `canonical_smiles` + `diagnostics` + `origin` 出处；`cross_check=True` 时附带与 PubChem 的分子式/MW 对账（原 `canonicalize_smiles`、`cross_check` 已并入） |
| `draw_structure` | 画 2D 结构式（楔形键 + (R)/(S) 标注 + SMARTS 高亮 + `annotate_indices` 印原子编号），返回图片并落盘 |
| `parse_structure` | **统一结构入口**：带结构扩展名（`.mol/.mdl/.sdf/.sd/.mol2/.pdb/.inchi/.smi/.smiles/.txt`）的字符串当文件路径读，否则当粘贴的文本（SMILES / molblock V2000、V3000 / InChI）→ 规范 SMILES + 物性 + 原子编号表 + 带编号的结构图（原 `read_structure_file` 已并入） |
| `compound_overview` | **「概览型」一站式档案**：身份 / 计算描述符（PubChem+RDKit 并列）/ 实验物性 / GHS / 毒性 / 用途 + 数据完整度与缺口，直接产出 Markdown 报告 + 结构图；对标 ChemicalBook 的信息密度，但每条带口径，查不到写「无数据」而不是 0 |
| `draw_reaction` | 画反应式（Reaction SMARTS） |
| `chembl_profile` ⚠️ 默认关闭 | **ChEMBL 药物档案**（Markdown）：身份/最高研发阶段/首次批准、结构 + ChEMBL 理化（ALogP、QED、Lipinski 违反数）、靶点分布、适应症。查"这个药是干什么的、打到哪些靶点" |
| `chembl_activities` ⚠️ 默认关闭 | **ChEMBL 活性表**：靶点 / 类型（IC50、Ki…）/ 关系 / 数值 / 单位 / pChEMBL / 文献；可按类型与效力下限过滤 |
| `wiki_summary` | **Wikipedia 摘要**（背景/历史/用途，不是物理数据来源）。直连不通自动走代理；返回 CC BY-SA 署名 |
| `property_lookup` | **本地物性库**（77 条常用溶剂/试剂，**离线秒回**）：沸点/熔点/密度/折光率/蒸气压/溶解度/性状 + GHS；中英文名与缩写都能搜 |
| `plan_stoichiometry` | **投料量计算**（离线）：给反应式 + 限量 mmol + 当量 → 各试剂质量/体积（按密度）、产物理论产量 |
| `search_similar` | **相似结构检索**（PubChem `fastsimilarity_2d`，实测 ~8 s）：按 Tanimoto 阈值找类似物，返回 CID/名称/分子式/MW；接口只给排序不给分值 |
| `search_substructure` | **子结构检索**（PubChem `fastsubstructure`，实测 ~3 s）：查含某片段/骨架的化合物，SMARTS 也行 |
| `analyze_reaction` | **反应中心识别**（离线）：由原子映射反应式算出断键/成键/键级变化 + 元素配平核对；无映射号直接拒答。**不做**反应类型/人名反应归类 |
| `name_reaction` | **人名反应识别**（离线，不要原子映射）：528 条人工 SMIRKS 匹配 + RXNO 标准编号（686 个本体类）。匹配不上会明说「词库没收录」，通用转化名不会硬套人名反应 |

## 第三方代码与数据（来源与许可）

| 内容 | 来源 | 许可 | 用途 |
| --- | --- | --- | --- |
| `vendor/ri/`（naming.py + 528 条 SMIRKS） | [rxn-insight](https://pypi.org/project/rxn-insight/) 0.1.3 | MIT | 人名反应 SMIRKS 匹配；只取 naming 部分，绕开其 rxnmapper/torch 依赖 |
| `data/rxno.json` | [RXNO](https://github.com/rsc-ontology/rxno)（2026-10-29 版，2.7 MB OWL） | CC BY 4.0 | 名称 → RXNO 标准编号；**名称对齐，不是结构反查** |
| `data/properties.json` | PubChem（逐条带 CID 与抓取日期） | 公有领域 | 本地物性库 |

Rebuild 脚本：`build_property_db.py`（物性库）。RXNO 索引与 SMIRKS 词库为一次性生成，已固化在仓库里。

## 设计铁律

1. **名称→结构只允许走 `resolve_name`。** 模型凭记忆写 SMILES 视为幻觉，一律拒绝。
2. **查不到就报错，不编。** `resolve_name("velaxopride")`（不存在的药名）返回
   `PubChem 查不到 'velaxopride'（namespace=name）。拒绝猜测结构。`
3. **每个事实都带来源。** 返回体里带 `cid` / `source`（PubChem URL）；GHS 数据还带 pug_view URL。
4. **非法结构直接拒。** `draw_structure(smiles="C1CC")` 报 `无效 SMILES ... 拒绝继续`。
5. **出图失败就报错**，不返回占位图。
6. **别名表只换名、不换结构**（2026-10-14）。`ZH_ALIASES` / `ABBREV_HINTS` 里**不存 SMILES、不存 CID**，
   换完的名字仍然走 PubChem —— 表写错会被真实查询打回（`regression_test.py` C11 逐条实查）。
7. **歧义必须交回用户**。一个缩写对应多个化合物（`CBS catalyst` → (S)/(R)）时直接抛错列候选，
   **绝不替用户二选一**。
8. **报手性要分两个数**：`properties.stereocenters`（原子级）与 `chirality.is_chiral`（分子整体）。
   判不了就返回 `null`，不猜（有未定义立体中心时）。
9. **网络自己找路**（2026-12-13）。PubChem / ChEMBL / 翻译 API 在国内可直连，Wikipedia 不行。
   每个请求先直连，失败再依次试代理：`CHEM_MCP_HTTP_PROXY` → `HTTPS_PROXY`/`HTTP_PROXY`
   → 本机常见端口（7890/10809/7897/1080/8080…，先探端口再试）。**不写死代理**，有代理没代理都能用；
   返回体里的 `via` 字段会写明这次走的是"直连"还是哪个代理。

## 网络策略（有代理 / 无代理都能用）

| 域名 | 直连 | 说明 |
| --- | --- | --- |
| `pubchem.ncbi.nlm.nih.gov` | ✅ | 主数据源 |
| `www.ebi.ac.uk`（ChEMBL） | ✅ | 药物/活性数据 |
| `api.mymemory.translated.net` | ✅ | 中文名 → 英文名的机器翻译 |
| `zh.wikipedia.org` / `en.wikipedia.org` | ❌ | **只在 fetch 类请求上被墙**，取摘要会自动切代理 |

代理不生效时的自检：`Write-Output $env:HTTPS_PROXY`；或看工具返回里的 `via`。

**ChEMBL 的延迟是真的慢**（2026-12-13 实测，从国内直连）：

| 端点 | 单次耗时 |
| --- | --- |
| `molecule/search.json` | ~30 s |
| `activity.json`（200 条） | ~30 s |
| `target/<id>.json` | ~20 s |
| `drug_indication.json` | ~20 s |

所以 `chembl_profile` 首次约 **2–3 分钟**，`chembl_activities` 首次约 **1 分钟**。
进程内有缓存（活性/适应症/靶点类型都缓存），**同一分子问第二次是秒级**。
DSH 里 `toolCallTimeoutMs` 已调到 300 s，别往下调。

## 在 DSH 里怎么挂上

本仓库是完整的 DSH bundle：安装后 `cordis.patch.yml` 会插入三行 —— `chemclaw-mcp`（MCP server）、
`chemclaw-board`（画板）、`chemclaw-skills`（本包自带的 molecule-report skill）：

```powershell
# 在 DSH 里用 plugin_manager 工具安装（不要手写 profile 的 package.json）
install_bundle target = "<本仓库绝对路径>"
```

前置条件：

- Python ≥ 3.10，并 `pip install -r python/requirements.txt`（rdkit / mcp / pillow / pandas …）。
- `cordis.patch.yml` 里默认用 PATH 上的 `python` 启动 server；若 DSH 进程看不到它，把 `command` 改成解释器绝对路径。
- 常用环境变量（在 `cordis.patch.yml` 的 `env:` 里加）：
  - `CHEM_MCP_OUT_DIR`：图片落盘目录（默认 `python/out`）
  - `CHEM_MCP_WORKSPACE`：`parse_structure` / `read_structure_file` 解析相对路径的基准（默认包根目录）
  - `CHEM_MCP_ENABLE_CHEMBL=1`：打开默认关闭的 `chembl_profile` / `chembl_activities` 两个药物工具
  - `CHEM_MCP_HTTP_PROXY`：强制指定代理；不设时 server 自己探测（直连 → 环境变量 → 本机常见端口）
- 若 profile 里之前手写过 `chem-mcp` 行（`serverName: chem`），请先删掉 —— 同一 `serverName` 不能注册两次。

开发时也可以不装进 DSH，直接单跑服务器（stdio）：

```powershell
$env:PYTHONUTF8="1"; $env:PYTHONIOENCODING="utf-8"
python python\server.py
```

## 配套 skill：molecule-report

工具是"能力"，skill 是"什么时候用、按什么顺序用"的说明书。`molecule-report` 把
「名称 → `resolve_name` → `calculate_properties(cross_check=True)` →（需要时 `compound_overview`）
→ `draw_structure` → 带出处的报告」固化成一条流水线，并写死了三条铁律和"现在做不到的事"。

文件随包发布在 `skills/molecule-report/SKILL.md`，由 `chemclaw-skills` 那行
（`@deepseek-ai/dsh-skill-filesystem`，`providerName: chemclaw`，`includeDefaultRoots: false`）
自动注册，不需要手动安装到 `~/.dsh/skills`。

## 本地自测（不经过 DSH）

```powershell
$env:PYTHONUTF8="1"; $env:PYTHONIOENCODING="utf-8"
python python\regression_test.py      # 回归断言 C1–C13，全绿才 exit 0（约 10 分钟，C11 要遍历中文别名表）
```

`regression_test.py` 是**唯一的可执行回归基线**（用例清单见 `evals/regression.md`）：
它自己起一个 stdio 子进程连 server，逐条 PASS/FAIL，覆盖 MVP 四题、GHS、手性判定、
别名表全量遍历、结构入口（文件/文本两条分支与拒答）、反应式分析、人名反应 + RXNO 编号。
其中 C11 会**遍历整张中文别名表**逐条实查，别名表写错一条就会被测出来。

> Windows 提示：控制台默认 cp936，直接跑会看到中文乱码、甚至退出码变成 1。
> 先设 `$env:PYTHONUTF8="1"; $env:PYTHONIOENCODING="utf-8"` 再跑。

## 已验证（2026-10-12）

| MVP 验收题 | 结果 |
|---|---|
| Q1 阿司匹林：CID / MW / LogP / GHS | ✅ CID 2244，C9H8O4，180.16，XLogP 1.2，GHS 信号词 Warning + GHS07/08 图形 + 14 条 H 码 |
| Q2 伊马替尼结构式 | ✅ CID 5291，C29H31N7O，MW 493.615 |
| Q3 咖啡因结构式 | ✅ CID 2519，C8H10N4O2，MW 194.194 |
| Q4 (R)-2-丁醇立体化学 | ✅ `CC[C@@H](C)O` 画出楔形键并标注 `(R)` |
| 交叉验证 | ✅ 阿司匹林 RDKit MW 180.159 vs PubChem 180.16，`mw_abs_delta≈0.001`，`consistent=true` |
| 拒答 | ✅ 假药名 / 非法 SMILES 均报错 |

## 已知限制 / 下一步

- ChEMBL 两个工具存在但**默认关闭**（药物线优先级下调）；需要时用 `CHEM_MCP_ENABLE_CHEMBL=1` 打开。
- GHS 文本是 PubChem 聚合多家报告的原文，未做 H 码归并（同一 H 码可能既有带百分比也有不带的条目）。
- 实验物性取决于 PubChem 是否收录（部分记录里 pKa / LD50 是外部交互表格，只能标注存在）。
- 立体化学只保证"标注正确"，不保证与教科书画法逐像素一致；不做 3D 构象、不做机理箭头。
- 没有逆合成规划；人名反应识别靠内置 SMIRKS 词库（531 条），词库外会明确报"没收录"。
