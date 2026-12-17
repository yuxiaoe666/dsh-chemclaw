/**
 * lib/client.js —— 由 client/build.mjs 生成，请勿手改；改 src/*.js 后重跑 build。
 *
 * 这是 DSH 客户端插件的浏览器半：一个普通 classic script，唯一动作是向 __ModuleLoader__
 * 注册一个懒工厂（id 必须等于 package.json 的 name）。React 从浏览器模块表 require，
 * 不打包、不 CDN、不引任何 @deepseek-ai/dsh-client-* 包。
 */
window.__ModuleLoader__.load({
  id: "dsh-chemclaw",
  factory(require) {
    const React = require("react");

// ── src/molecule.js ─────────────────────────────────────────────────
/**
 * molecule.js —— 极简骨架分子模型 + V2000 molblock 导出。
 *
 * 设计约束（2026-10-14 定案）：
 * - 零依赖、纯 ESM、浏览器与 Node 都能跑 —— DSH 的客户端插件条目**只有一份 bundle + source map**，
 *   没有静态资源目录，装不下 Ketcher 的 Indigo WASM（104 MB）或 JSME 的 GWT 多文件产物（221 个文件）。
 * - 前端**不判化学**：只负责把"用户画的那张图"忠实写成标准 V2000 molblock，
 *   芳香性、立体化学、价态、规范 SMILES 全部交给 RDKit（parse_structure / read_structure_file）。
 */

/** 侧栏元素按钮顺序（C/N/O 最常用，放最前）。 */
const ELEMENTS = ["C", "N", "O", "S", "P", "F", "Cl", "Br", "I", "B", "Si", "H"];

/** molblock 里的电荷字段是**代码**不是数值。 */
const CHARGE_CODE = { "-3": 7, "-2": 6, "-1": 5, 0: 0, 1: 3, 2: 2, 3: 1 };

/** 一个键长 = 1.5 Å（molblock 标准单位）。 */
const BOND_LENGTH = 1.5;

/** 键级 → 价数（芳香键 4 按 1.5 算）。 */
const BOND_VALENCE = { 1: 1, 2: 2, 3: 3, 4: 1.5 };

function emptyMolecule() {
  return { atoms: [], bonds: [], seq: 1 };
}

function addAtom(mol, el, x, y, charge = 0) {
  const atom = { id: mol.seq++, el, x, y, charge };
  mol.atoms.push(atom);
  return atom;
}

function addBond(mol, a, b, order = 1, stereo = 0) {
  if (a.id === b.id) throw new Error("不能把原子连到自己身上。");
  const bond = { a: a.id, b: b.id, order, stereo };
  mol.bonds.push(bond);
  return bond;
}

function atomById(mol, id) {
  return mol.atoms.find((a) => a.id === id) || null;
}

function bondBetween(mol, a, b) {
  return (
    mol.bonds.find(
      (x) => (x.a === a && x.b === b) || (x.a === b && x.b === a)
    ) || null
  );
}

function removeAtom(mol, id) {
  mol.atoms = mol.atoms.filter((a) => a.id !== id);
  mol.bonds = mol.bonds.filter((b) => b.a !== id && b.b !== id);
}

function removeBond(mol, a, b) {
  mol.bonds = mol.bonds.filter(
    (x) => !((x.a === a && x.b === b) || (x.a === b && x.b === a))
  );
}

/** 该原子已用掉的价数（判"还能不能再接一个"）。 */
function valenceUsed(mol, id) {
  let sum = 0;
  for (const b of mol.bonds) {
    if (b.a === id || b.b === id) sum += BOND_VALENCE[b.order] || 1;
  }
  return sum;
}

const f10 = (v) => v.toFixed(4).padStart(10, " ");
const p3 = (v) => String(v).padStart(3, " ");

/**
 * 导出 V2000 molblock。
 *
 * 画布坐标 y 向下、molblock 的 y 向上，所以这里取负；坐标按 bondLengthPx 归一化到 Å。
 *
 * @param {{atoms:Array,bonds:Array}} mol
 * @param {{name?:string, bondLengthPx?:number}} [opts]
 * @returns {string}
 */
function toMolblock(mol, { name = "", bondLengthPx = 40 } = {}) {
  if (!mol.atoms.length) throw new Error("空结构：一个原子都没有，拒绝导出。");
  const scale = BOND_LENGTH / bondLengthPx;
  const index = new Map();
  mol.atoms.forEach((a, i) => index.set(a.id, i + 1));
  const chiral = mol.bonds.some((b) => b.stereo === 1 || b.stereo === 6) ? 1 : 0;

  const out = [];
  out.push(name.slice(0, 80));
  out.push("  chem-board        2D");
  out.push("");
  // 计数行 11 个 3 字符字段：aaa bbb lll fff ccc(手性) sss xxx rrr ppp iii mmm，再跟 " V2000"
  out.push(
    [mol.atoms.length, mol.bonds.length, 0, 0, chiral, 0, 0, 0, 0, 0, 999]
      .map(p3)
      .join("") + " V2000"
  );
  for (const a of mol.atoms) {
    const code = CHARGE_CODE[String(a.charge)] ?? 0;
    out.push(
      f10(a.x * scale) +
        f10(-a.y * scale) +
        f10(0) +
        " " +
        a.el.padEnd(3) +
        String(0).padStart(2, " ") +
        p3(code) +
        Array.from({ length: 10 }, () => p3(0)).join("")
    );
  }
  for (const b of mol.bonds) {
    out.push(
      p3(index.get(b.a)) +
        p3(index.get(b.b)) +
        p3(b.order) +
        p3(b.stereo) +
        [0, 0, 0].map(p3).join("")
    );
  }
  out.push("M  END");
  return out.join("\n") + "\n";
}


// ── src/editor.js ───────────────────────────────────────────────────
/**
 * editor.js —— 画板的"编辑动作"层：命中测试、接原子、放环、稠合环、删原子。
 *
 * 纯函数、零依赖、不碰 DOM —— 这样它能被 Node 直接测（见 test/test_editor.mjs），
 * React 视图层只负责把鼠标事件翻译成这里的调用。
 */

const DEFAULT_BOND_PX = 40;

function distance(ax, ay, bx, by) {
  return Math.hypot(bx - ax, by - ay);
}

/** 点 (px,py) 到线段 AB 的最短距离。 */
function pointSegmentDistance(px, py, ax, ay, bx, by) {
  const dx = bx - ax;
  const dy = by - ay;
  const len2 = dx * dx + dy * dy;
  if (len2 === 0) return distance(px, py, ax, ay);
  let t = ((px - ax) * dx + (py - ay) * dy) / len2;
  t = Math.max(0, Math.min(1, t));
  return distance(px, py, ax + t * dx, ay + t * dy);
}

/** 命中最近的原子。 */
function hitAtom(mol, x, y, tol = 12) {
  let best = null;
  let bestD = Infinity;
  for (const a of mol.atoms) {
    const d = distance(a.x, a.y, x, y);
    if (d <= tol && d < bestD) {
      best = a;
      bestD = d;
    }
  }
  return best;
}

/** 命中最近的键（返回键对象）。 */
function hitBond(mol, x, y, tol = 8) {
  let best = null;
  let bestD = Infinity;
  for (const b of mol.bonds) {
    const A = atomById(mol, b.a);
    const B = atomById(mol, b.b);
    if (!A || !B) continue;
    const d = pointSegmentDistance(x, y, A.x, A.y, B.x, B.y);
    if (d <= tol && d < bestD) {
      best = b;
      bestD = d;
    }
  }
  return best;
}

/** 某个原子周围已有键的方向（弧度）。 */
function bondDirections(mol, atomId) {
  const dirs = [];
  for (const b of mol.bonds) {
    const otherId = b.a === atomId ? b.b : b.b === atomId ? b.a : null;
    if (otherId === null) continue;
    const other = atomById(mol, otherId);
    const self = atomById(mol, atomId);
    if (other && self) dirs.push(Math.atan2(other.y - self.y, other.x - self.x));
  }
  return dirs;
}

/** 找一个"最空"的方向（与已有键方向夹角最大）。没有任何键时默认朝右。 */
function freeDirection(mol, atom, samples = 36) {
  const used = bondDirections(mol, atom.id);
  if (!used.length) return 0;
  let best = 0;
  let bestGap = -1;
  for (let i = 0; i < samples; i++) {
    const th = (Math.PI * 2 * i) / samples;
    let minGap = Infinity;
    for (const u of used) {
      let d = Math.abs(th - u) % (Math.PI * 2);
      if (d > Math.PI) d = Math.PI * 2 - d;
      if (d < minGap) minGap = d;
    }
    if (minGap > bestGap) {
      bestGap = minGap;
      best = th;
    }
  }
  return best;
}

/** 从 from 原子接一个新原子（方向默认取最空的方向）。 */
function attachAtom(
  mol,
  from,
  el,
  { angle = null, bondPx = DEFAULT_BOND_PX, order = 1 } = {}
) {
  const th = angle === null ? freeDirection(mol, from) : angle;
  const atom = addAtom(
    mol,
    el,
    from.x + bondPx * Math.cos(th),
    from.y + bondPx * Math.sin(th)
  );
  addBond(mol, from, atom, order);
  return atom;
}

/** 在 (cx,cy) 放一个独立的 n 元环。 */
function placeRing(mol, cx, cy, n, elFor = () => "C", { bondPx = DEFAULT_BOND_PX } = {}) {
  const atoms = [];
  for (let i = 0; i < n; i++) {
    const th = (Math.PI * 2 * i) / n - Math.PI / 2;
    atoms.push(addAtom(mol, elFor(i), cx + bondPx * Math.cos(th), cy + bondPx * Math.sin(th)));
  }
  for (let i = 0; i < n; i++) addBond(mol, atoms[i], atoms[(i + 1) % n], 1);
  return atoms;
}

/** 统计 A、B 在 (nx,ny) 这一侧各有多少个已有邻居 —— 用来决定稠合环往哪边放。
 *
 * 注意：判"哪一侧"要用**相对键 AB 的叉积符号** (B−A)×(P−A)，
 * 不能拿法线 n 去和 (P−A) 做叉积 —— 那算出来是沿键方向的投影，会得出错误的一侧。
 */
function sideScore(mol, A, B, nx, ny) {
  const ux = B.x - A.x;
  const uy = B.y - A.y;
  const ref = ux * ny - uy * nx; // 法线 n 自己落在哪一侧
  if (ref === 0) return 0;
  let score = 0;
  for (const self of [A, B]) {
    const otherId = self.id === A.id ? B.id : A.id;
    for (const b of mol.bonds) {
      const nid = b.a === self.id ? b.b : b.b === self.id ? b.a : null;
      if (nid === null || nid === otherId) continue;
      const nb = atomById(mol, nid);
      if (!nb) continue;
      const side = ux * (nb.y - A.y) - uy * (nb.x - A.x);
      if (side !== 0 && Math.sign(side) === Math.sign(ref)) score += 1;
    }
  }
  return score;
}

/**
 * 在已有键上稠合一个 n 元环（共享这根键，新增 n-2 个原子）。
 * 环往"已有邻居少"的那一侧长。
 */
function fuseRingOnBond(mol, bond, n, { bondPx = DEFAULT_BOND_PX } = {}) {
  if (n < 3) throw new Error("环至少三元。");
  const A = atomById(mol, bond.a);
  const B = atomById(mol, bond.b);
  const s = distance(A.x, A.y, B.x, B.y);
  if (s === 0) throw new Error("这根键的两个原子重合，无法稠合。");
  let nx = -(B.y - A.y) / s;
  let ny = (B.x - A.x) / s;
  if (sideScore(mol, A, B, nx, ny) > sideScore(mol, A, B, -nx, -ny)) {
    nx = -nx;
    ny = -ny;
  }
  const apothem = s / (2 * Math.tan(Math.PI / n));
  const mx = (A.x + B.x) / 2;
  const my = (A.y + B.y) / 2;
  const cx = mx + nx * apothem;
  const cy = my + ny * apothem;
  const R = s / (2 * Math.sin(Math.PI / n));
  const a0 = Math.atan2(A.y - cy, A.x - cx);
  const a1 = Math.atan2(B.y - cy, B.x - cx);
  // A、B 是这个 n 边形的**相邻**顶点：归一化到 (−π, π] 后，A→B 的角度差必然是短弧 ±2π/n，
  // 而新增的 n−2 个顶点必须铺在**长弧**上（否则会挤在 A 与 B 之间、和原环叠在一起）。
  // 所以这里无条件翻到长弧：±(2π − 2π/n)，且 (2π − 2π/n)/(n−1) = 2π/n 正好是相邻顶点的夹角。
  let delta = a1 - a0;
  while (delta <= -Math.PI) delta += Math.PI * 2;
  while (delta > Math.PI) delta -= Math.PI * 2;
  delta = delta > 0 ? delta - Math.PI * 2 : delta + Math.PI * 2;
  const newAtoms = [];
  for (let i = 1; i <= n - 2; i++) {
    const th = a0 + (delta * i) / (n - 1);
    newAtoms.push(addAtom(mol, "C", cx + R * Math.cos(th), cy + R * Math.sin(th)));
  }
  let prev = A;
  for (const at of newAtoms) {
    addBond(mol, prev, at, 1);
    prev = at;
  }
  addBond(mol, prev, B, 1);
  return newAtoms;
}

/** 把某个原子换成别的元素（画板上点元素按钮的语义）。 */
function setElement(atom, el) {
  atom.el = el;
  if (el === "H" && atom.charge !== 0) atom.charge = 0;
  return atom;
}

/** 改变形式电荷（限制在 −3…+3）。 */
function bumpCharge(atom, delta) {
  const next = Math.max(-3, Math.min(3, (atom.charge || 0) + delta));
  atom.charge = next;
  return atom;
}

/** 切换一根键的级数：1 → 2 → 3 → 1。 */
function cycleBondOrder(bond) {
  bond.order = bond.order >= 3 ? 1 : bond.order + 1;
  return bond;
}

/** 切换楔形：0（无）→ 1（实楔，朝纸面外）→ 6（虚楔，朝纸面内）→ 0。 */
function cycleBondStereo(bond) {
  bond.stereo = bond.stereo === 0 ? 1 : bond.stereo === 1 ? 6 : 0;
  return bond;
}

/** 删除一个原子（连带它的键）。 */
function deleteAtom(mol, atomId) {
  removeAtom(mol, atomId);
  return mol;
}

/** 删除一根键 —— 键两端都还有原子时只断键，不留孤立原子。 */
function deleteBond(mol, a, b) {
  removeBond(mol, a, b);
  return mol;
}

/** 清空画板。 */
function clearMolecule(mol) {
  mol.atoms = [];
  mol.bonds = [];
  return mol;
}

/** 统计（给界面显示"原子/键/规则"用）。 */
function stats(mol) {
  return { atoms: mol.atoms.length, bonds: mol.bonds.length };
}


// ── src/board.js ────────────────────────────────────────────────────
/**
 * board.js —— 画板的 React 视图层。
 *
 * 这一层只做两件事：把鼠标事件翻译成 editor.js 的调用，把 molecule.js 的对象画成 SVG。
 * 所有化学逻辑都在 molecule.js / editor.js 里（它们能被 Node 直接测）。
 *
 * 注意：本文件是被 build.mjs 拼进客户端 bundle 的，工具链里：
 *   - React 必须从浏览器模块表 require（由 factory 注入到作用域，这里直接用 React 这个自由变量）
 *   - 不能用 JSX（没有编译步骤），一律 React.createElement
 *   - 不能 import 任何 @deepseek-ai/dsh-client-* 包
 */

const PANEL_ID = "chem-board";
const PANEL_LABEL = "分子画板";

const h = React.createElement;

const VIEW_W = 780;
const VIEW_H = 540;

/** CPK 风格配色（只用于原子字，键一律跟随主题前景色）。 */
const EL_COLOR = {
  C: "var(--dsw-alias-label-primary)",
  N: "#3050f8",
  O: "#e01010",
  S: "#a08000",
  P: "#d07000",
  F: "#40a040",
  Cl: "#1faf1f",
  Br: "#a62929",
  I: "#940094",
  B: "#c08040",
  Si: "#a08060",
  H: "var(--dsw-alias-label-secondary)",
};

// 元素表直接用 molecule.js 的 ELEMENTS（同一个 factory 作用域，重复声明会报 SyntaxError）

const RING_PRESETS = [
  { id: "benzene", label: "苯", n: 6, aromatic: true },
  { id: "pyridine", label: "吡啶", n: 6, aromatic: true, elFor: (i) => (i === 0 ? "N" : "C") },
  { id: "cyclohexane", label: "环己烷", n: 6 },
  { id: "cyclopentane", label: "环戊烷", n: 5 },
  { id: "cyclopropane", label: "环丙烷", n: 3 },
];

function ringById(id) {
  for (const r of RING_PRESETS) if (r.id === id) return r;
  return RING_PRESETS[0];
}

/** 把一个环的键设成交替双键（画板层面表达芳香性，RDKit 读回时会自己感知）。 */
function kekulize(mol, ringAtoms) {
  const n = ringAtoms.length;
  for (let i = 0; i < n; i++) {
    const b = bondBetween(mol, ringAtoms[i].id, ringAtoms[(i + 1) % n].id);
    if (b && b.stereo === 0) b.order = i % 2 === 0 ? 2 : 1;
  }
}

function Button(props) {
  const active = !!props.active;
  return h(
    "button",
    {
      type: "button",
      onClick: props.onClick,
      title: props.title || undefined,
      style: {
        padding: "4px 9px",
        borderRadius: "var(--dsw-radius-sm, 6px)",
        border: "1px solid " + (active ? "var(--dsw-alias-label-primary)" : "transparent"),
        background: active ? "var(--dsw-alias-interactive-bg-hover)" : "transparent",
        color: active ? "var(--dsw-alias-label-primary)" : "var(--dsw-alias-label-secondary)",
        cursor: "pointer",
        font: "13px/1.4 system-ui, -apple-system, sans-serif",
        fontWeight: active ? 600 : 400,
      },
    },
    props.children
  );
}

function Group(props) {
  return h(
    "div",
    { style: { display: "flex", flexWrap: "wrap", gap: "4px", alignItems: "center" } },
    h(
      "span",
      {
        style: {
          color: "var(--dsw-alias-label-secondary)",
          font: "12px/1.4 system-ui, sans-serif",
          marginRight: "2px",
          minWidth: "38px",
        },
      },
      props.label
    ),
    props.children
  );
}

function ChemBoard() {
  const molRef = React.useRef(null);
  if (molRef.current === null) molRef.current = emptyMolecule();
  const [, bump] = React.useReducer((x) => x + 1, 0);

  const [sel, setSel] = React.useState(null);
  const [el, setEl] = React.useState("C");
  const [tool, setTool] = React.useState("atom");
  const [ringId, setRingId] = React.useState("benzene");
  const [order, setOrder] = React.useState(1);
  const [stereo, setStereo] = React.useState(0);
  const [note, setNote] = React.useState("");
  const [molText, setMolText] = React.useState("");
  const svgRef = React.useRef(null);
  const dragRef = React.useRef(null);

  const mol = molRef.current;

  function toLocal(ev) {
    const rect = svgRef.current.getBoundingClientRect();
    return {
      x: ((ev.clientX - rect.left) * VIEW_W) / rect.width,
      y: ((ev.clientY - rect.top) * VIEW_H) / rect.height,
    };
  }

  function onDown(ev) {
    ev.preventDefault();
    const p = toLocal(ev);
    const atom = hitAtom(mol, p.x, p.y);
    const bond = atom ? null : hitBond(mol, p.x, p.y);

    if (tool === "erase") {
      if (atom) {
        deleteAtom(mol, atom.id);
        if (sel === atom.id) setSel(null);
        setNote("删除原子 " + atom.id);
      } else if (bond) {
        deleteBond(mol, bond.a, bond.b);
        setNote("断键");
      }
      bump();
      return;
    }

    if (atom) {
      // 「连键」工具：先点一个原子，再点另一个 → 把两者连起来（手工成环靠这一步）
      if (tool === "link" && sel !== null && sel !== atom.id && atomById(mol, sel)) {
        if (bondBetween(mol, sel, atom.id)) {
          setNote("原子 #" + sel + " 与 #" + atom.id + " 已经有键了");
        } else {
          addBond(mol, atomById(mol, sel), atom, order, stereo);
          setNote("连键 #" + sel + "—#" + atom.id);
          setSel(atom.id);
        }
        bump();
        return;
      }
      setSel(atom.id);
      dragRef.current = { fromId: atom.id, x0: p.x, y0: p.y, moved: false };
      bump();
      return;
    }

    if (bond) {
      const preset = ringById(ringId);
      if (tool === "ring") {
        const created = fuseRingOnBond(mol, bond, preset.n);
        if (preset.aromatic) kekulize(mol, [atomById(mol, bond.a), ...created, atomById(mol, bond.b)]);
        setNote("稠合 " + preset.label);
      } else if (tool === "bond") {
        bond.order = order;
        bond.stereo = stereo;
        setNote("设置键：级数 " + order + "、楔形 " + stereo);
      } else {
        cycleBondOrder(bond);
        setNote("键级数 → " + bond.order);
      }
      bump();
      return;
    }

    // 空白处
    if (tool === "ring") {
      const preset = ringById(ringId);
      if (sel !== null && atomById(mol, sel)) {
        // 已经选中一个原子：环挂到它上面，朝你点的方向长出一个顶点
        const created = placeRing(mol, 0, 0, preset.n, preset.elFor || (() => "C"));
        if (preset.aromatic) kekulize(mol, created);
        const from = atomById(mol, sel);
        const ang = Math.atan2(p.y - from.y, p.x - from.x);
        const tx = from.x + Math.cos(ang) * DEFAULT_BOND_PX;
        const ty = from.y + Math.sin(ang) * DEFAULT_BOND_PX;
        let anchor = created[0];
        let bd = Infinity;
        for (const a of created) {
          const d = Math.hypot(a.x - tx, a.y - ty);
          if (d < bd) {
            bd = d;
            anchor = a;
          }
        }
        const dx = tx - anchor.x;
        const dy = ty - anchor.y;
        for (const a of created) {
          a.x += dx;
          a.y += dy;
        }
        addBond(mol, from, anchor, 1);
        setNote("接上 " + preset.label + " 环");
      } else {
        const created = placeRing(mol, p.x, p.y, preset.n, preset.elFor || (() => "C"));
        if (preset.aromatic) kekulize(mol, created);
        setNote("放置 " + preset.label);
      }
    } else if (sel !== null && atomById(mol, sel)) {
      const from = atomById(mol, sel);
      const ang = Math.atan2(p.y - from.y, p.x - from.x);
      const a = attachAtom(mol, from, el, { angle: ang, order });
      if (stereo) {
        const b = bondBetween(mol, from.id, a.id);
        if (b) b.stereo = stereo;
      }
      setSel(a.id);
      setNote("接上 " + el);
    } else {
      const a = addAtom(mol, el, p.x, p.y);
      setSel(a.id);
      setNote("放置 " + el);
    }
    bump();
  }

  function onMove(ev) {
    const d = dragRef.current;
    if (!d) return;
    const p = toLocal(ev);
    if (Math.hypot(p.x - d.x0, p.y - d.y0) > 6) d.moved = true;
  }

  function onUp(ev) {
    const d = dragRef.current;
    dragRef.current = null;
    if (!d || !d.moved) return;
    const from = atomById(mol, d.fromId);
    if (!from) return;
    const p = toLocal(ev);
    const ang = Math.atan2(p.y - from.y, p.x - from.x);
    const a = attachAtom(mol, from, el, { angle: ang, order });
    if (stereo) {
      const b = bondBetween(mol, from.id, a.id);
      if (b) b.stereo = stereo;
    }
    setSel(a.id);
    setNote("接上 " + el);
    bump();
  }

  function onCanvasLeave() {
    dragRef.current = null;
  }

  function copyMol() {
    const text = toMolblock(mol, { name: "chem-board" });
    setMolText(text);
    const done = () => setNote("molblock 已复制（" + mol.atoms.length + " 原子）—— 直接粘进对话即可");
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).then(done, (e) => setNote("剪贴板被拒：" + e.message + "（请手动复制下面的文本框）"));
      } else {
        setNote("这个环境没有剪贴板 API，请手动复制下面的文本框");
      }
    } catch (e) {
      setNote("剪贴板不可用：" + e.message + "（请手动复制下面的文本框）");
    }
  }

  // ── 画布 ──────────────────────────────────────────────────────────────
  const scene = [];
  mol.bonds.forEach((b, i) => {
    const A = atomById(mol, b.a);
    const B = atomById(mol, b.b);
    if (!A || !B) return;
    const dx = B.x - A.x;
    const dy = B.y - A.y;
    const len = Math.hypot(dx, dy) || 1;
    const ux = dx / len;
    const uy = dy / len;
    const nx = -uy;
    const ny = ux;
    if (b.stereo === 1 || b.stereo === 6) {
      const w = Math.min(9, len * 0.22);
      if (b.stereo === 1) {
        scene.push(
          h("polygon", {
            key: "b" + i,
            points: A.x + "," + A.y + " " + (A.x + nx * w) + "," + (A.y + ny * w) + " " + (A.x - nx * w) + "," + (A.y - ny * w),
            fill: "currentColor",
          })
        );
      } else {
        const N = 5;
        for (let k = 1; k <= N; k++) {
          const t = k / (N + 1);
          const cx = A.x + dx * t;
          const cy = A.y + dy * t;
          const hw = w * t;
          scene.push(
            h("line", {
              key: "b" + i + "-" + k,
              x1: cx + nx * hw,
              y1: cy + ny * hw,
              x2: cx - nx * hw,
              y2: cy - ny * hw,
              stroke: "currentColor",
              strokeWidth: 1.1,
            })
          );
        }
      }
      return;
    }
    scene.push(
      h("line", { key: "b" + i, x1: A.x, y1: A.y, x2: B.x, y2: B.y, stroke: "currentColor", strokeWidth: 1.7 })
    );
    const off = 3.4;
    const sides = b.order >= 3 ? [1, -1] : b.order === 2 ? [1] : [];
    for (const s of sides) {
      scene.push(
        h("line", {
          key: "b" + i + "-o" + s,
          x1: A.x + nx * off * s,
          y1: A.y + ny * off * s,
          x2: B.x + nx * off * s,
          y2: B.y + ny * off * s,
          stroke: "currentColor",
          strokeWidth: 1.4,
        })
      );
    }
  });

  mol.atoms.forEach((a, i) => {
    const charged = !!a.charge;
    const isC = a.el === "C";
    const label = isC && !charged ? "" : a.el;
    if (label) {
      scene.push(
        h("circle", { key: "ah" + i, cx: a.x, cy: a.y, r: 11, fill: "var(--dsw-alias-bg-base, #fff)" })
      );
      scene.push(
        h(
          "text",
          {
            key: "at" + i,
            x: a.x,
            y: a.y + 5,
            textAnchor: "middle",
            fontSize: 15,
            fontWeight: 600,
            fill: EL_COLOR[a.el] || "var(--dsw-alias-label-primary)",
          },
          label
        )
      );
    }
    if (charged) {
      const sign = a.charge > 0 ? "+" : "\u2212";
      const mag = Math.abs(a.charge);
      scene.push(
        h(
          "text",
          {
            key: "ac" + i,
            x: a.x + (label ? 10 : 5),
            y: a.y - 7,
            textAnchor: "start",
            fontSize: 12,
            fontWeight: 700,
            fill: "#e01010",
          },
          mag > 1 ? mag + sign : sign
        )
      );
    }
    if (a.id === sel) {
      scene.push(
        h("circle", {
          key: "as" + i,
          cx: a.x,
          cy: a.y,
          r: 16,
          fill: "none",
          stroke: "currentColor",
          strokeWidth: 1.6,
          strokeDasharray: "4 3",
        })
      );
    }
  });

  const stat = stats(mol);
  const selAtom = sel !== null ? atomById(mol, sel) : null;
  const charges = mol.atoms.filter((a) => a.charge).length;

  return h(
    "div",
    {
      style: {
        height: "100%",
        boxSizing: "border-box",
        display: "flex",
        gap: "18px",
        padding: "18px 22px",
        overflow: "auto",
        color: "var(--dsw-alias-label-primary)",
        font: "13px/1.6 system-ui, -apple-system, sans-serif",
        background: "var(--dsw-alias-bg-base, transparent)",
      },
    },
    // 左：画布
    h(
      "div",
      { style: { display: "flex", flexDirection: "column", gap: "8px", minWidth: 0 } },
      h(
        "div",
        { style: { fontSize: "15px", fontWeight: 600 } },
        "分子画板",
        h(
          "span",
          { style: { marginLeft: "10px", fontWeight: 400, fontSize: "12px", color: "var(--dsw-alias-label-secondary)" } },
          "画完点「复制 molblock」，粘进对话即可（Agent 用 parse_structure 读回）"
        )
      ),
      h(
        "svg",
        {
          ref: svgRef,
          viewBox: "0 0 " + VIEW_W + " " + VIEW_H,
          width: VIEW_W,
          height: VIEW_H,
          onPointerDown: onDown,
          onPointerMove: onMove,
          onPointerUp: onUp,
          onPointerLeave: onCanvasLeave,
          style: {
            display: "block",
            color: "var(--dsw-alias-label-primary)",
            background: "var(--dsw-alias-interactive-bg-hover)",
            borderRadius: "var(--dsw-radius-sm, 8px)",
            touchAction: "none",
            cursor: tool === "erase" ? "crosshair" : "copy",
            maxWidth: "100%",
          },
        },
        scene
      ),
      h(
        "div",
        { style: { color: "var(--dsw-alias-label-secondary)", fontSize: "12px" } },
        "原子 " + stat.atoms + " · 键 " + stat.bonds + " · 带电原子 " + charges + (note ? " · " + note : "")
      )
    ),
    // 右：工具
    h(
      "div",
      { style: { display: "flex", flexDirection: "column", gap: "10px", width: "288px", flexShrink: 0 } },
      h(Group, { label: "工具" },
        h(Button, { active: tool === "atom", onClick: () => setTool("atom"), title: "点空白放原子；点已有原子后拖拽可接新原子" }, "原子"),
        h(Button, { active: tool === "link", onClick: () => setTool("link"), title: "点一个原子、再点另一个原子 → 两者连成键（手工成环用这个）" }, "连键"),
        h(Button, { active: tool === "bond", onClick: () => setTool("bond"), title: "点一根键，套用下面的级数/楔形" }, "键"),
        h(Button, { active: tool === "ring", onClick: () => setTool("ring"), title: "点空白放环（已选中原子则挂在它上面）；点已有键则稠合一个环" }, "环"),
        h(Button, { active: tool === "erase", onClick: () => setTool("erase"), title: "点原子或键删除" }, "橡皮")
      ),
      h(Group, { label: "元素" },
        ELEMENTS.map((s) =>
          h(
            Button,
            {
              key: s,
              active: el === s,
              title: selAtom ? "把选中的原子换成 " + s : "新原子用 " + s,
              onClick: () => {
                setEl(s);
                if (selAtom) {
                  setElement(selAtom, s);
                  setNote("原子 " + selAtom.id + " → " + s);
                  bump();
                }
              },
            },
            s
          )
        )
      ),
      h(Group, { label: "键级" },
        [1, 2, 3].map((o) =>
          h(
            Button,
            {
              key: o,
              active: order === o,
              onClick: () => {
                setOrder(o);
                setTool("bond");
                setNote("键级数 = " + o);
              },
            },
            o === 1 ? "单" : o === 2 ? "双" : "三"
          )
        )
      ),
      h(Group, { label: "楔形" },
        h(Button, { active: stereo === 0, onClick: () => { setStereo(0); setTool("bond"); }, title: "普通平面键" }, "无"),
        h(Button, { active: stereo === 1, onClick: () => { setStereo(1); setTool("bond"); }, title: "实楔：朝观察者" }, "实楔"),
        h(Button, { active: stereo === 6, onClick: () => { setStereo(6); setTool("bond"); }, title: "虚楔：朝纸面内" }, "虚楔")
      ),
      h(Group, { label: "环" },
        RING_PRESETS.map((r) =>
          h(
            Button,
            { key: r.id, active: ringId === r.id, onClick: () => { setRingId(r.id); setTool("ring"); } },
            r.label
          )
        )
      ),
      h(Group, { label: "电荷" },
        h(
          Button,
          {
            title: "选中的原子 +1",
            onClick: () => {
              if (!selAtom) return setNote("先选中一个原子，再改电荷");
              bumpCharge(selAtom, +1);
              setNote("原子 " + selAtom.id + " 电荷 " + selAtom.charge);
              bump();
            },
          },
          "＋"
        ),
        h(
          Button,
          {
            title: "选中的原子 −1",
            onClick: () => {
              if (!selAtom) return setNote("先选中一个原子，再改电荷");
              bumpCharge(selAtom, -1);
              setNote("原子 " + selAtom.id + " 电荷 " + selAtom.charge);
              bump();
            },
          },
          "－"
        ),
        h(
          Button,
          {
            title: "选中的原子电荷归零",
            onClick: () => {
              if (!selAtom) return;
              selAtom.charge = 0;
              setNote("原子 " + selAtom.id + " 电荷已清零");
              bump();
            },
          },
          "0"
        )
      ),
      h(Group, { label: "操作" },
        h(Button, { onClick: copyMol, title: "把当前结构导出成 V2000 molblock 并复制" }, "复制 molblock"),
        h(
          Button,
          {
            onClick: () => {
              clearMolecule(mol);
              setSel(null);
              setMolText("");
              setNote("已清空");
              bump();
            },
          },
          "清空"
        )
      ),
      h(
        "div",
        { style: { color: "var(--dsw-alias-label-secondary)", fontSize: "12px", lineHeight: 1.7 } },
        h("div", null, "· 点空白：放一个新原子（已选中原子时会从它接出去）"),
        h("div", null, "· 从原子上按下并拖拽：按你拖的方向接一个新原子"),
        h("div", null, "· 「连键」：点一个原子、再点另一个 → 连成键（**手工成环就用这个**）"),
        h("div", null, "· 点一根键（「原子」工具下）：单→双→三循环"),
        h("div", null, "· 「环」工具点空白：放环（已选中原子则挂到它上面）；点已有键：稠合一个环"),
        h("div", null, "· 选中原子后点元素按钮：直接换元素"),
        selAtom
          ? h("div", { style: { marginTop: "6px" } }, "当前选中：原子 #" + selAtom.id + "（" + selAtom.el + (selAtom.charge ? "，电荷 " + selAtom.charge : "") + "）")
          : h("div", { style: { marginTop: "6px" } }, "当前未选中原子")
      ),
      molText
        ? h("textarea", {
            readOnly: true,
            value: molText,
            spellCheck: false,
            onFocus: (e) => e.target.select(),
            style: {
              width: "100%",
              height: "150px",
              boxSizing: "border-box",
              resize: "vertical",
              font: "11px/1.4 ui-monospace, Consolas, monospace",
              color: "var(--dsw-alias-label-secondary)",
              background: "var(--dsw-alias-interactive-bg-hover)",
              border: "none",
              borderRadius: "var(--dsw-radius-sm, 6px)",
              padding: "8px",
            },
          })
        : null
    )
  );
}

/** 侧边栏字形：一个六元环 + 一根楔形键。宿主已经包了 <button>，这里只画图。 */
function ChemBoardGlyph(props) {
  const size = props && props.size != null ? props.size : 18;
  const active = !!(props && props.active);
  const pts = [];
  for (let i = 0; i < 6; i++) {
    const th = (Math.PI * 2 * i) / 6 - Math.PI / 2;
    pts.push(12 + 7 * Math.cos(th) + "," + (12 + 7 * Math.sin(th)));
  }
  return h(
    "svg",
    {
      viewBox: "0 0 24 24",
      width: size,
      height: size,
      fill: "none",
      stroke: "currentColor",
      strokeWidth: 1.7,
      strokeLinejoin: "round",
      "aria-hidden": true,
      style: { display: "block", opacity: active ? 1 : 0.72 },
    },
    h("polygon", { points: pts.join(" ") }),
    h("polygon", { points: "12,12 12,19 16.5,15.5", fill: "currentColor", stroke: "none" }),
    h("line", { x1: 12, y1: 12, x2: 12, y2: 5 })
  );
}


    return {
      inject: ["slots"],
      apply(ctx) {
        // 中央面板：main 是 keyed 槽 → 必须给 key，key 就是 panel id
        ctx.slots.inject("main", () =>
          ctx.slots.register({ name: "main", key: PANEL_ID }, ChemBoard)
        );
        // 侧边栏图标：sidebar.panellist 是 list 槽 → 必须给 id，且必须与 main 的 key 相同
        ctx.slots.inject("sidebar.panellist", () =>
          ctx.slots.register(
            { name: "sidebar.panellist", id: PANEL_ID, label: PANEL_LABEL, order: 60 },
            ChemBoardGlyph
          )
        );
      },
    };
  },
});
