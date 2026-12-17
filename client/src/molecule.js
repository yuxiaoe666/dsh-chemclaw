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
export const ELEMENTS = ["C", "N", "O", "S", "P", "F", "Cl", "Br", "I", "B", "Si", "H"];

/** molblock 里的电荷字段是**代码**不是数值。 */
const CHARGE_CODE = { "-3": 7, "-2": 6, "-1": 5, 0: 0, 1: 3, 2: 2, 3: 1 };

/** 一个键长 = 1.5 Å（molblock 标准单位）。 */
export const BOND_LENGTH = 1.5;

/** 键级 → 价数（芳香键 4 按 1.5 算）。 */
const BOND_VALENCE = { 1: 1, 2: 2, 3: 3, 4: 1.5 };

export function emptyMolecule() {
  return { atoms: [], bonds: [], seq: 1 };
}

export function addAtom(mol, el, x, y, charge = 0) {
  const atom = { id: mol.seq++, el, x, y, charge };
  mol.atoms.push(atom);
  return atom;
}

export function addBond(mol, a, b, order = 1, stereo = 0) {
  if (a.id === b.id) throw new Error("不能把原子连到自己身上。");
  const bond = { a: a.id, b: b.id, order, stereo };
  mol.bonds.push(bond);
  return bond;
}

export function atomById(mol, id) {
  return mol.atoms.find((a) => a.id === id) || null;
}

export function bondBetween(mol, a, b) {
  return (
    mol.bonds.find(
      (x) => (x.a === a && x.b === b) || (x.a === b && x.b === a)
    ) || null
  );
}

export function removeAtom(mol, id) {
  mol.atoms = mol.atoms.filter((a) => a.id !== id);
  mol.bonds = mol.bonds.filter((b) => b.a !== id && b.b !== id);
}

export function removeBond(mol, a, b) {
  mol.bonds = mol.bonds.filter(
    (x) => !((x.a === a && x.b === b) || (x.a === b && x.b === a))
  );
}

/** 该原子已用掉的价数（判"还能不能再接一个"）。 */
export function valenceUsed(mol, id) {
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
export function toMolblock(mol, { name = "", bondLengthPx = 40 } = {}) {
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
