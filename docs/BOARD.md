# 分子画板（client 半）

DSH 里的极简 2D 分子画板：侧栏图标 → 中央面板；骨架编辑 → V2000 molblock → 粘进对话，
交给 `parse_structure` 用 RDKit 重新规范化。整个画板活在浏览器里，不碰 Host、不读文件。

## 为什么不用 Ketcher / JSME

- **Ketcher**：Apache-2.0，但编辑器是 Indigo WASM，`ketcher-standalone` 解包 ~105 MB；
  而且 DSH 客户端插件只允许**一份 bundle + 四站表 require**，塞不进 WASM 静态资源目录。
- **JSME**：BSD-3，GWT 产物是 200+ 个文件（`jsme.nocache.js` 再拉一堆片段），同样不适合单文件分发。
- **SmilesDrawer** 只负责渲染，不能编辑。
- **自写极简画板**：三个 ESM 源文件（~33 KB）→ 一个 `lib/client.js`，零依赖、零构建链，够"把难以描述的分子画出来"。

## 结构

```
client/
├── build.mjs              把 src/*.js 拼成 ../lib/client.js，并做顶层重名检查
├── src/
│   ├── molecule.js        数据模型 + toMolblock（V2000 手写导出）—— 零依赖纯函数
│   ├── editor.js          命中测试 / 接原子 / 放环 / 稠合环 / 删原子 —— 纯函数
│   └── board.js           React 视图层（事件 → editor 调用；mol → SVG）
└── test/
    ├── test_molecule.mjs    夹具生成器：手搓 7 个结构写成 .mol + cases.json（本身不断言）
    ├── test_editor.mjs      26 条断言：命中测试、接原子的几何、稠合环往哪边长
    └── check_molblocks.py   32 条断言：把生成的 .mol 用 RDKit 读回来验证化学正确
```

构建产物是仓库根的 `lib/client.js`（唯一交给浏览器的文件，**勿手改**）。

## 构建与测试

```powershell
node client\build.mjs                       # → lib/client.js（并 node --check）
node client\test\test_molecule.mjs          # 生成夹具：7 molblocks → client/test/_out/
node client\test\test_editor.mjs            # RESULT ok=26 bad=0
python client\test\check_molblocks.py       # RESULT ok=32 bad=0（RDKit 读回验证）
```

三层刻意分开：**前两层不碰 RDKit**（纯几何/数据模型，秒跑），第三层才把生成的 molblock
交给 RDKit 判"化学上对不对"。

`check_molblocks.py` 覆盖的关键断言：

- 苯 → `c1ccccc1`；吡啶 → `c1ccncc1`；苯酚 → `Oc1ccccc1`；乙酸根 → `CC(=O)[O-]`
- **实楔 vs 虚楔 → `[H][C@](F)(Cl)Br` vs `[H][C@@](F)(Cl)Br`（CIP 相反）** —— 证明楔形键真被读到了
- 苯上稠合一个六元环 → `c1ccc2ccccc2c1`（**萘**，C10H8）—— 稠合环的几何是对的

## 装进 profile

画板已随 `dsh-chemclaw` bundle 一起声明（`cordis.patch.yml` 的 `chemclaw-board` 行），
`install_bundle` 后无需单独安装。装完可在 client 侧 Inspect 验证：

```
cordis_inspect_query(platform=client, provider=Slots, method=listSubTree, input={root:"main"})
  → occupants 里应有 {key:"chem-board", active:true}
cordis_inspect_query(platform=client, provider=Slots, method=listSubTree, input={root:"sidebar.panellist"})
  → occupants 里应有 {id:"chem-board", order:60, active:true}
```

开发改 src 后重跑 `node client\build.mjs` 即可；客户端插件由 HMR 重新加载（未开 `dev:web` 时刷新页面）。

## 怎么用

1. 点侧栏的**六元环分子图标**，中央区换成画板。
2. 画：点空白放原子；从一个原子上按下拖拽 → 按方向接新原子；「环」工具点空白放环、点已有键则**稠合**一个环；
   「连键」工具点第一个原子再点第二个原子 → 在两原子之间成键（已存在则提示）；
   选中原子后点元素按钮换元素；「键」工具点键套用级数/楔形；橡皮点击删除。
3. **复制 molblock** → 粘进对话（或把 `.mol` 存到文件后给路径）。
4. Agent 用 `parse_structure`（粘贴文本 / 路径统一入口）读回，RDKit 重新规范化、判芳香性/立体化学、
   给出**带原子编号的标准结构式**。之后就能说"**第 8 号氮**"——编号是 canonical 的，跨写法稳定。

## 踩过的坑（改代码前先看）

- 客户端 bundle 是 **classic script**，唯一动作是 `window.__ModuleLoader__.load({ id, factory(require) {...} })`；
  `id` 必须精确等于 `package.json` 的 `name`（本包为 `dsh-chemclaw`）。
- 浏览器侧 `require` 只认四站表，**相对 import 解析不了** → `build.mjs` 把三个 ESM 源文件拼成一个 factory 作用域；
  **顶层标识符不能重名**（构建期会报）。
- **不要** require 任何 `@deepseek-ai/dsh-client-*` 包，也**不要**自带 React（`require('react')` 从浏览器模块表取）。
- 样式只用主题令牌 `--dsw-alias-*`，字面色只用于原子字（CPK 配色）。
- `main` 是 **keyed** 槽 → 必须给 `key`；`sidebar.panellist` 是 **list** 槽 → 必须给 `id`；两者必须同名。
- **不要把 `dsh.client` 写进 `cordis.patch.yml`** —— 浏览器 roster 是 host 侧扫描"已启用的 Loader 行"得到的。

## 已知限制

- 只能导出 molblock（molblock → SMILES 要 RDKit，属 host 侧，由 `parse_structure` 完成）。
- 没有撤销/重做、选择框、自由旋转、3D；氢原子需显式画（不自动补氢）。
- 复杂立体化学（桥环 endo/exo 等）建议直接给 SMILES 或文件。
- 复制走 `navigator.clipboard`；被拒绝时面板退化成"手动全选文本框"。
