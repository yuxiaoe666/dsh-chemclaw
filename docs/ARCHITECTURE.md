# 架构

```
用户 ⇄ DSH Agent（模型）
        │
        ├─ 工具调用：mcp__chem__*  ──stdio──▶  python/server.py
        │                                      ├─ PubChem PUG-REST / PUG-View   （身份、物性、GHS、搜索）
        │                                      ├─ ChEMBL REST（可选，默认关）    （药物档案/活性）
        │                                      ├─ RDKit                          （计算、画图、立体、反应中心）
        │                                      ├─ Wikipedia / MyMemory           （摘要、中文名翻译）
        │                                      └─ 本地：data/properties.json · data/rxno.json · vendor/ri/
        │
        ├─ skill：molecule-report（何时用、按什么顺序用）
        │
        └─ 浏览器半：lib/client.js（画板）
                 └─ 产出 V2000 molblock → 用户粘回对话 → parse_structure → RDKit 规范化
```

## 三个层次

| 层 | 位置 | 职责 | 为什么不合并 |
|---|---|---|---|
| MCP server | `python/server.py` | 事实与计算，每个返回值带来源；拒答规则 | 可单测、可被别的 MCP 客户端复用 |
| skill | `skills/molecule-report/SKILL.md` | 选择工具的顺序与报告口径 | 提示词级知识不该写进代码 |
| 客户端画板 | `client/` | 输入"难以言传"的结构 | 只有浏览器能自然地画图；不碰 Host |

## 关键设计决定

1. **名称 → 结构只走 PubChem**（`resolve_name`）。本地别名表只做"换名"，不存 SMILES/CID；换名后仍实查，
   表写错会被真实查询打回（回归 C11 逐条遍历 58 条别名）。
2. **离线优先**：本地物性库（77 条，CID+抓取日期）、RXNO 索引（686 类）、SMIRKS 词库（531 条）都固化在包里；
   联网只用于 PubChem/ChEMBL/Wikipedia。网络层自带直连 → 环境变量代理 → 本机常见端口探测。
3. **出处（provenance）是一等字段**：`cid` / `source` / `origin`（"PubChem 数据库实测" vs "RDKit 计算值"），
   GHS 另带 pug_view URL。模型必须按 `SKILL.md` §十 的五档措辞复述。
4. **手性分两个数**：`properties.stereocenters`（原子级立体中心数）与 `chirality.is_chiral`（分子整体手性，
   用对映体规范式对比判定；有未定义中心时返回 `null` 而不是猜）。降冰片烯是经典反例：有立体中心，非手性分子。
5. **结构入口统一**：`parse_structure(source)` 把"文件路径 or 粘贴文本（SMILES/molblock V2000/V3000/InChI）"
   收进一个工具；相对路径基准由 `CHEM_MCP_WORKSPACE` 决定。
6. **结构校验集中在 RDKit**：`anomalies` 报形式电荷/自由基/同位素/未定义立体中心；
   `diagnostics` 报芳香性、手性等；模型不得自行判定 CIP。
7. **bundle 三行**（`cordis.patch.yml`）：MCP client（`serverName: chem`）、画板（包自身）、skill provider
   （`@deepseek-ai/dsh-skill-filesystem`，`includeDefaultRoots: false`，只注册本包 skill）。
   路径用 `!!js` + `createRequire(baseUrl).resolve('dsh-chemclaw/package.json')` 解析，不写死本机路径。
8. **画板单文件**：DSH 客户端插件只接受一份 `lib/client.js`（classic script + `window.__ModuleLoader__.load`），
   所以 `client/build.mjs` 把三个 ESM 源文件拼成一个 factory 作用域；构建期检查顶层重名与 `export {}` 语法。
9. **工具面精简**：19 → 13（`get_compound_info` 删除；`canonicalize_smiles`+`cross_check` 并入 `calculate_properties`；
   `read_structure_file` 并入 `parse_structure`），减少模型选错工具的概率。

## 运行时依赖

- Python 包：`mcp`, `rdkit`, `pillow`, `requests`, `pandas`, `joblib`, `tqdm`（见 `python/requirements.txt`）。
- DSH 自带：`@deepseek-ai/dsh-mcp-client`、`@deepseek-ai/dsh-skill-filesystem`、客户端 slots/layout/sidebar 模块。

## 回归与验收

`python/regression_test.py` 起 stdio 子进程逐条断言 13 条用例（约 120 条子断言，约 10 分钟，含联网）；
`client/test/*` 三层（26 + 32 条）覆盖画板几何与 molblock 化学正确性。用例说明在 `evals/regression.md`。
