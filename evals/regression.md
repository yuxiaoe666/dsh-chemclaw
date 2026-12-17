# chem-mcp 回归用例（evals/regression.md）

**规则：用户每纠正一次，就在下面加一条用例。** 这里记的是"已经问过、并且结论被确认过"的
真实问答 —— 是这套工具唯一的地面真值来源，不是我从记忆里编的题。

一条用例 = 提问 → 工具调用 → 期望结果（带出处）→ 它守住的是什么。

---

## C1 阿司匹林 / 乙酰水杨酸（2026-10-12）
- 调用：`resolve_name("acetylsalicylic acid")`、`get_compound_info`、`calculate_properties`、`cross_check`、`draw_structure`
- 期望：CID **2244**，C9H8O4，MW 180.16（PubChem）/ 180.159（RDKit），精确质量 180.04226，
  XLogP 1.2，TPSA 63.6，InChIKey `BSYNRYMUTXBXSQ-UHFFFAOYSA-N`，
  GHS 信号词 Warning（`signal_words` 同时含 Danger），象形图 GHS07+GHS08，14 条 H 码
- 守住：名称→结构只走数据库；每个数字带 CID；MW 双向对账

## C2 伊马替尼（2026-10-12）
- 期望：CID **5291**，C29H31N7O，MW 493.615
- 守住：大分子/多环结构能正确出图

## C3 咖啡因（2026-10-12）
- 期望：CID **2519**，C8H10N4O2，MW 194.194，logP −1.029，无手性
- 守住：稠合杂环（嘌呤）出图正确

## C4 (R)-2-丁醇 —— 立体楔形键（2026-10-12）
- 输入：`CC[C@@H](C)O`
- 期望：`stereo.chiral_centers=[{atom_index:2,label:"R"}]`，图上有楔形键与 (R) 标注
- 守住：立体化学必须画出来，不能只用文字描述

## C5 拒答路径（2026-10-12）
- `resolve_name("velaxopride")` → 报错 `PubChem 查不到 'velaxopride'（namespace=name）。拒绝猜测结构。`
- `draw_structure(smiles="C1CC")` → 报错 `无效 SMILES: 'C1CC' —— 拒绝继续。`
- 守住：查不到/不合法就拒答，不许拿训练记忆填空

## C6 降冰片烯 —— 有立体中心但分子非手性（2026-10-13，用户纠正）
- 输入：`norbornene`（英文通用名；中文"降冰片烯"未测）
- 期望：CID **638051**，C7H10，MW 94.15 / 94.157，IUPAC `(1R,4S)-bicyclo[2.2.1]hept-2-ene`，
  InChIKey `JFNLZVQOOSMTJK-KNVOCYPGSA-N`，2 环，TPSA/HBD/HBA 全 0
- **关键断言**：`stereocenters = 2`（桥头 C1/C4 是**真立体中心**），但
  `canonical(C1C[C@H]2C[C@@H]1C=C2) == canonical(C1C[C@@H]2C[C@H]1C=C2)`
  → **分子整体非手性**（镜面对称、内消旋式抵消）
- GHS：Danger；H228 易燃固体（100%）、H319、H361、H411；GHS02/07/08/09
- 守住：**"立体中心个数"与"分子是否手性"必须分开报**；有立体中心 ≠ 能拆对映体。
  报告里出现 (R)/(S) 不等于该分子有对映体。

## C7 CBS 试剂（Corey–Bakshi–Shibata，2026-10-13）
- 调用：`resolve_name("CBS catalyst")` → **查不到**；改查系统名后命中
- 期望：
  - (S)-CBS = CID **2734713**，C18H20BNO，MW 277.2，InChIKey `VMKAFJQFKBASMU-KRWDZBQOSA-N`，
    IUPAC `(3aS)-1-methyl-3,3-diphenyl-3a,4,5,6-tetrahydropyrrolo[1,2-c][1,3,2]oxazaborole`，
    规范 SMILES `CB1OC(c2ccccc2)(c2ccccc2)[C@@H]2CCCN12`，1 个立体中心 (S)
  - (R)-CBS = CID **9838490**，InChIKey `VMKAFJQFKBASMU-QGZVFWFLSA-N`
  - **两个对映体规范式不同 → 手性**（与 C6 形成对照）
  - GHS：Danger，GHS05+GHS07，H318 严重眼损伤
- 守住：(1) 缩写查不到时**展开成系统名**再查，不许换化合物；(2) 手性判据在真手性分子上必须给"手性"；
  (3) 含硼杂环（B 上空 p 轨道）能正确出图

## C8 缩写直查（2026-10-13）
- `AIBN` → CID **6547**（C8H12N4，偶氮二异丁腈）
- `TsCl` → CID **7397**（C7H7ClO2S，对甲苯磺酰氯）
- `t-BuOK` → CID **23665647**（C4H9KO，叔丁醇钾，`CC(C)(C)[O-].[K+]`）
- 守住：PubChem 同义词索引能吃缩写；回答也**继续用缩写**，不擅自展开结构式

## C9 结构文件入口（2026-10-14，M2a 新增）
- `parse_structure(source="<...>/_tmp_struct/camphor.mol")` → `records=1`，规范 SMILES 与输入一致，
  `atom_table.atoms` 列出全部重原子、`notable` 标出立体中心（未指定时如实报 `?`），图上印编号
- `parse_structure(source="<...>/_tmp_struct/mix.smi")` → **`records=3`**（`#` 开头的注释行被跳过）
- 同一条路径用**工作区相对路径** `python\_tmp_struct\camphor.mol` + `fmt="svg"` → 成功
- `draw_structure(smiles=..., annotate_indices=True)` → 图上每个重原子带编号（已目视确认）
- 拒答三条：文件不存在 / 扩展名 `.xyz` 不支持 / `garbage.mol` 内容不是 molblock → **全部报错**
- 守住：**用户画好的结构不许逼他用语言描述**；解析不出就直接拒答、绝不给占位图；
  原子编号一律以本工具出的图为准（RDKit canonical rank），不与其他软件的编号混用

---

## C10 手性原子 ≠ 手性分子（2026-10-14，M1）
- 调用：`calculate_properties(smiles)["chirality"]`
- 期望：
  - 降冰片烯 `C1C[C@H]2C[C@@H]1C=C2` → `is_chiral=False`，`evidence` 说明"有 2 个真立体中心，但反转 [2,4] 得到同一分子"
  - `CC[C@@H](C)O`（(R)-2-丁醇）→ `True`
  - meso-(2S,3R)-丁二醇 `C[C@H](O)[C@H](O)C` → `False`；(2S,3S) `C[C@H](O)[C@@H](O)C` → `True`
  - meso-(2S,3R)-酒石酸 `O[C@@H]([C@@H](O)C(=O)O)C(=O)O` → `False`；(2S,3S) `O[C@@H]([C@H](O)C(=O)O)C(=O)O` → `True`
  - `CCC(C)O`（立体未定义）→ `None`（**必须报"无法判定"，不许猜**）
  - 胆固醇（8 个立体中心）→ `True`，且 < 1 s
- 守住：不许把"有立体中心"说成"能拆对映体"；不许把桥头碳叫假手性中心。

## C11 别名表自检（2026-10-14，M1）
- 调用：遍历 `server.ZH_ALIASES` 每一条 → `resolve_name(中文名)`；再 `resolve_name("CBS catalyst")`
- 期望：**每一条**都能查到（CID 由 PubChem 给），`alias.kind == "本地别名表：中文名→英文通用名"`；
  `CBS catalyst` 抛 `ValueError` 且文本含"歧义"并列 (S)/(R) 两个候选。
- 守住：别名表只换名不换结构；歧义必须交回用户。**表里写错一条就会被这条用例打回。**

## C12 结构异常汇总（2026-10-14，M1）
- 调用：`calculate_properties("[13CH3][NH3+].[O-]C(=O)C")["anomalies"]`
- 期望：`isotopes == [{"atom":0,"symbol":"C","isotope":13}]`；`formal_charges` 2 条；`radicals == []`。
- 守住：计划第 1 条"形式电荷/同位素/自由基要对"，报性质前先报结构异常。

## C13 结构文本入口 parse_structure（2026-10-14，M2b 前置）
- 调用：`parse_structure(text)`，三种形态 + 五条拒答
- 期望：
  - SMILES `Cn1c(=O)c2c(ncn2C)n(C)c1=O` → `input_format="SMILES"`，规范式原样返回
  - `Chem.MolToMolBlock(CC[C@@H](C)O)` → `input_format="molblock"`，规范式仍是 `CC[C@@H](C)O`（**立体保持**），
    `atom_table` 齐全且 `notable` 含 `stereo=R`
  - `InChI=1S/C6H6O/c7-6-4-2-1-3-5-6/h1-5,7H` → `input_format="InChI"`，规范式 `Oc1ccccc1`
  - 拒答五条：空文本 / `this is not a molecule at all` / `InChI=1S/garbage` / 坏 molblock / **`aspirin`（名字当 SMILES）**
    → 全部抛 `ValueError`，且最后一条提示"请先用 resolve_name"
- 守住：molblock 的**前三行是标题/程序/注释**，解析前按计数行反推起点（`strip()` 会吃掉空标题行导致整块错位）；
  粘进来的结构不许猜，解析不出就拒答。
- 实现：`python/smoke_parse_structure.py`（10 例，全绿 exit 0）

---

## C14 画板 → molblock → RDKit 往返（2026-10-14，M2b 落地）
- 调用：`parse_structure(source="client/test/_out/naphthalene_fused.mol")`
  （这个文件不是手写的，是画板的 `toMolblock()` 在测试里生成的）
- 期望：
  - `records=1`，规范式 `c1ccc2ccccc2c1`（**稠合环被正确感知成芳香萘**），C10H8，`aromatic_rings=2`
  - `atom_table.notable` 里 10 个碳全部标 `aromatic`
- 守住：画板只负责**忠实导出几何与价键**，芳香性/立体化学一律由 RDKit 判读；
  稠合环的"往哪边长"由 `sideScore`（叉积符号）决定，不能用**沿键方向的投影**去判侧（这个 bug 修过一次）。
- 实现：`client/test/check_molblocks.py`（32 例，全绿）；上游还有 `test_editor.mjs`（26 条纯 JS 断言）
  与 `test_molecule.mjs`（夹具生成器，产出上面那些 .mol）。

---

## C15 人名反应 + RXNO 编号（2026-12，工具面精简同批）
- 调用：`name_reaction(reaction)`，六条正例 + 一条负例
- 期望：
  - Suzuki（`OB(O)c1ccccc1.Brc1ccccc1>>c1ccc(-c2ccccc2)cc1`）→ `RXNO_0000140`
  - Grignard（`CC(=O)C.C[Mg]Br>>CC(C)O`）→ `RXNO_0000014`
  - Fischer 酯化 → **不给编号**（通用词开头只接受完全一致，防止误配到 Yamaguchi 之类）
  - Aldol addition → `RXNO_0000016`；Aldol condensation → `RXNO_0000017`；Wittig（叶立德精确名）→ `RXNO_0000015`
  - 负例：`Diels-Alder 风格的乱写` → "词库里没有匹配"（而不是硬套一个名字）
- 守住：**匹配不上就说匹配不上**，绝不硬套；RXNO 编号是"按名称关键词对齐"，不是 SMARTS 级标准，
  所以措辞上永远写"识别为 X（本文凭）"，不写"这是官方定义"。
- 已知边界：`CH2=PPh3 + 醛` 会被识别成 **Wittig reaction with triphenylphosphorane** 并落到
  `RXNO_0000091（Wittig methylenation）` 而不是泛化的 `RXNO_0000015` —— 这在化学上更精确
  （甲基化 Wittig 就是 Ph3P=CH2 这一支），不是错配。

---

## 可执行版本
上述 C1–C12 与 C15 已合并实现为 **`python/regression_test.py`**（stdio 起 server、逐条 PASS/FAIL、全绿才 exit 0）；
C14 由 **`client/test/check_molblocks.py`** 覆盖（它先跑纯 JS 测试生成 .mol，再用 RDKit 读回）。
早期逐功能的 `smoke_*.py` 已全部删除 —— 它们测的东西都已并入 regression_test.py。
改完 `server.py` 就跑它们。Windows 上先设 `$env:PYTHONUTF8="1"; $env:PYTHONIOENCODING="utf-8"`。

## 工具面精简（2026-12）
注册工具 19 → **13**：删 `get_compound_info`；`canonicalize_smiles`/`cross_check` 并入
`calculate_properties(cross_check=…)`；`read_structure_file` 并入 `parse_structure(source=…)`
（带结构扩展名当路径，否则当粘贴文本）；`chembl_profile`/`chembl_activities` 改为
`CHEM_MCP_ENABLE_CHEMBL=1` 才注册（默认关）。
同时给`name_reaction` 补了 3 条实测缺口模板（`vendor/ri/data/smirks_extra.json`：
Aldol addition / Aldol condensation / Wittig），原库 528 条对这些最朴素写法反而匹配不上。

## 待办（工具侧，尚未实现）
- ~~`is_chiral`~~ ✅ 已实现（C10）。
- ~~中文名 → 英文名/系统名~~ ✅ 已工具化（`ZH_ALIASES` 40 条，C11）。
- ~~用户直接给结构：文件入口~~ ✅ `read_structure_file`（C9）；~~文本入口~~ ✅ `parse_structure`（C13）。
- 还没有 ChEMBL（生物活性/靶点/IC50）。
- ~~画板（M2b）~~ ✅ **已实现并装进 DSH**：`client/`（自写极简骨架画板 → V2000 molblock）。
  Ketcher 与 JSME 都不可行 —— DSH 的客户端插件**只有一份 bundle + source map、没有静态资源目录**
  （`clientModules.clientPath(id)` / `fetchBundle` 只服务该 bundle），装不下 Indigo WASM 与 GWT 多文件产物。
- 画板→会话目前走"复制 molblock 粘进对话"（已验证）；下一步可选 `conversation.composer` 插槽的 `inputActions` 直接塞输入框。
