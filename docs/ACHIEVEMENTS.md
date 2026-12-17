# 我们做到了什么 —— dsh-chemclaw 项目总结

从两份 MVP 文档（`chemistry-agent-feasibility.md` / `chemistry-agent-mvp.md`）起步，
到打包成可发布的 DSH 插件 `dsh-chemclaw` v0.1.0。下面是这条路上的产出、决定与教训。

## 一、成品清单

| 模块 | 内容 |
|---|---|
| **MCP server** | `python/server.py`（单文件，约 2470 行）。默认 13 个工具 + 2 个可选的 ChEMBL 工具 |
| **Skill** | `skills/molecule-report/SKILL.md`（10 节：铁律 / 流程 / 工具速查 / 坑 / 报告模板 / 边界 / 立体化学 / 缩写 / 结构入口 / 出处措辞） |
| **画板** | `client/`（3 个纯函数源文件 + 构建脚本 + 三层测试）→ `lib/client.js`（约 30 KB 单文件） |
| **数据** | 本地物性库 77 条（CID + 抓取日期）、RXNO 本体索引 686 类、人名反应 SMIRKS 531 条、中文别名 58+ 条、歧义缩写拦截 |
| **回归** | `python/regression_test.py` C1–C13（约 120 条子断言）；`client/test` 26 + 32 条；说明在 `evals/regression.md` |
| **DSH 集成** | `package.json` + `cordis.patch.yml`（三行：MCP / 画板 / skill）+ `index.js` + locale + icon |

## 二、时间线

### 1. MVP 落地（2026-10-12）
- 决定**自己写 RDKit MCP server**（路线 C）：第三方可选但许可/依赖不合适（Augmented-Nature ChEMBL 非商业禁止再分发；
  chemdraw-mcp 需要 playwright + 商业生态；RDKit 已在本机）。
- 7 个初始工具；PubChem API 字段 `CanonicalSMILES` 实际返回 `ConnectivitySMILES`，做兼容读取。
- MVP 四题通过：阿司匹林（CID 2244，C9H8O4，180.16，XLogP 1.2，GHS Warning）、伊马替尼（CID 5291）、
  咖啡因（CID 2519）、(R)-2-丁醇（楔形键 + `(R)` 标注）。交叉验证、拒答路径通过。
- 装进 DSH：profile patch 必须用 `- insert:` 行形式（裸行不生效）。

### 2. Skill 与会话前置（2026-10）
- 写 `molecule-report` skill：把"名称→resolve_name→calculate_properties(cross_check)→报告"固化为流程。
- 发现 DSH Web 在 host 层禁用了 `skill-filesystem`、由企图的 preset 方案在本机没有注册出任何 skill
  （连自带的 `agent-experience` 都取不到）→ 在 profile 打开 host 行后 skill 恢复可用。
- 之后打包时改为由 bundle 自带 provider 注册（`includeDefaultRoots: false`）。

### 3. M1 可信度补完（2026-10-14）
- 新增 `chirality.is_chiral`（对映体规范式对比；未定义立体中心返回 `null` 而不是猜）。
- 新增 `anomalies`（形式电荷 / 自由基 / 同位素 / 未定义立体中心）。
- 别名表只换名不存结构（不存 SMILES/CID），歧义缩写直接报候选（如 CBS catalyst → (S)/(R)）。
- 中文名支持：本地别名 → MyMemory 翻译英文再查（标注"请核对"）→ 原样查 → 拒答。
- 出处字段 `origin`（"PubChem 数据库实测" / "RDKit 计算值"）；报告采用五档措辞。
- 可执行回归 C1–C12；用户纠正后的关键结论：**有立体中心 ≠ 分子手性**（降冰片烯 2 个立体中心，分子非手性）。
- 途中模型记错两次 SMILES↔R/S 对应关系，被 RDKit CIP 纠正 → 形成原则：立体化学判定必须由工具做，不能让模型记。

### 4. 交流窗口 M2（2026-10-14 ~ 10-15）
- M2a：`read_structure_file`（.mol/.sdf/.pdb/.inchi/.smi …）与 `annotate_indices`（图上印 canonical 原子编号）。
- M2b：DSH 客户端画板。先实测客户端插件契约（单文件 classic script + `window.__ModuleLoader__.load`、React 来自模块表、
  slots 注册 main / sidebar.panellist），再手写编辑器（放原子 / 接链 / 放环 / 稠合环 / 键级 / 楔形 / 电荷 / 删除）与 V2000 导出。
- 放弃 Ketcher（Indigo WASM 解包 ~105 MB、无法在单文件 bundle 里带静态资源）与 JSME（GWT 200+ 文件）；
  自写 33 KB 源码单文件即可。
- 测试抓到两个真 bug：稠合环角度逻辑写反（原子挤在原键之间）、选边叉积用错量（选到环内侧）。
- 端到端验证：画板 molblock → RDKit 读回 → 萘 `c1ccc2ccccc2c1`；实楔/虚楔 CIP 相反。

### 5. compound_overview（"像 ChemicalBook 一样详细"）
- 新增概览型档案工具：7 章（身份 / 计算描述符 PubChem+RDKit 并列 / 实验物性 / GHS / 毒性 / 用途 / 缺口），
  直接产出 Markdown + 结构图。
- 数据口径修正：`FormalCharge` 属性名应为 `Charge`；pug_view 整份 index 太大，改为 `?heading=` 定点取；
  pKa / LD50 有时是外部交互表格（`ExternalTableName`），只能如实标注。
- 缺口明示：PubChem 无中文同义词、GHS 无数据不等于无害、价格/供应商/上下游不在数据源内。

### 6. ChEMBL 与网络自适应
- `chembl_profile` / `chembl_activities`（靶点分布、适应症、活性 IC50/Ki/pChEMBL 过滤）。
- ChEMBL 接口慢（20–40 s/请求）、并行查询偶发超时 → server 端加缓存与 90 s 超时，client 侧 `toolCallTimeoutMs` 提到 300 s。
- 网络策略：每个请求先直连，失败按 `CHEM_MCP_HTTP_PROXY` → `HTTPS_PROXY`/`HTTP_PROXY` → 本机常见端口探测；
  返回体带 `via` 标明走直连还是哪个代理。Wikipedia 直连不通、走代理可用。

### 7. 扩工具（用户把药物线优先级下调后）
- 本地物性库 `property_lookup`（77 条常用溶剂/试剂，中英文/缩写可搜，带 CID 与抓取日期，离线秒回）。
- `plan_stoichiometry`（质量/体积/理论产量，用密度库，离线）。
- `search_similar` / `search_substructure`（PubChem fastsimilarity / fastsubstructure）。
- `analyze_reaction`（带原子映射反应式的断键/成键/键级变化 + 元素配平核对；无映射拒答）。
- `name_reaction`：vendor rxn-insight 0.1.3 的命名部分（MIT）+ 528→531 条 SMIRKS（补 Aldol 加成/缩合、Wittig）
  + RXNO CC BY 4.0 的 686 类名称对齐；发现并修复 RXNO 误配（generic-first 打分），
  "Esterification of Carboxylic Acids" 故意不给编号以防误配 Yamaguchi。
- `wiki_summary`（Wikipedia 摘要 + CC BY-SA 署名）。

### 8. 工具面精简与打包（2026-12-16）
- 19 → 13：删 `get_compound_info`；`canonicalize_smiles` + `cross_check` 并入 `calculate_properties(cross_check=)`；
  `read_structure_file` + `parse_structure` 合并为 `parse_structure(source)`；ChEMBL 两个工具默认关闭（环境变量打开）。
- 回归脚本按新工具面重写并重跑：13 项通过 / 0 失败。
- 打包为 `dsh-chemclaw`：package.json / cordis.patch.yml / index.js；`!!js` 解析包内路径；
  locale + icon；文档、许可证与第三方归属齐备。

## 三、关键的决定与教训

1. **事实 vs 计算分离**：PubChem 管"事实"，RDKit 管"计算和画图"，两者在报告里并列且标注口径；
   计算值绝不冒充实验值。
2. **拒答是一等能力**：假药名、非法 SMILES、无映射反应、词库外反应名、无数据字段都明确说"不知道/没有/拒绝"，不编。
3. **别名表只换名**：任何"省 token 的本地结构缓存"都可能凭空制造错误，一律走真实查询。
4. **手性两个数**（原子级立体中心 / 分子整体手性）必须分开报；这来自用户的一线纠正。
5. **模型记不住的规则就写进工具**：RDKit 的 CIP 判定、canonical 原子编号、反应中心都必须在工具侧计算。
6. **DSH 插件契约**：客户端插件是单文件 classic script，id 必须等于包名；bundle 三行用 `!!js` 定位包内资源；
   `serverName` 唯一，旧手写配置要迁移删除；同名 skill 勿重复注册。
7. **测试的期望值也要审**：回归首跑 5 个 FAIL 全是断言写错（PubChem MW 只保留 1 位、CBS 手性原子号、molblock 原子重排、
   乙酸根氧原子号），修正后全绿；另做了一次"故意改错期望值"的突变测试证明断言会真的报红。
8. **示例数据与真实数据的边界**：PubChem 记录经常缺实验物性，缺口要作为"数据完整度"显式报出，而不是留白。
9. **Windows 环境坑**：PowerShell 5.1 的 `>` 重定向会写 UTF-16 / 带 BOM，写 YAML 与文本要用 UTF-8（无 BOM）；
   控制台 cp936 会让中文乱码甚至退出码变 1，需 `PYTHONUTF8=1`。

## 四、尚未做 / 下一步候选

- **3D 构象 / 几何优化**（ETKDG / xTB 等）—— 用户判断"有 KingDraw/ChemDraw/AF3 够了"，暂缓。
- **逆合成规划**（AiZynthFinder，MIT；但与本机 rdkit 2026 版本/numpy 2 冲突，需独立 venv 与独立 MCP server）。
- **反应类型结构级归类**（RXNMapper 原子映射 200 MB、ORD 开放反应数据 1.1 GB）—— 曾评估，暂缓。
- **机理箭头** —— 无开源可靠方案，且用户明确不做。
- **实验物性/毒性补齐** —— 需商业或厂商 SDS 数据源；PubChem 未收录时工具如实报缺口。
- 画板：撤销/重做、3D、自动补氢。
- 评测集扩充（ChemBench 等）与更多回归用例（当前 C1–C15）。
