/**
 * editor.js —— 画板的"编辑动作"层：命中测试、接原子、放环、稠合环、删原子。
 *
 * 纯函数、零依赖、不碰 DOM —— 这样它能被 Node 直接测（见 test/test_editor.mjs），
 * React 视图层只负责把鼠标事件翻译成这里的调用。
 */
import {
  addAtom,
  addBond,
  atomById,
  bondBetween,
  removeAtom,
  removeBond,
} from "./molecule.js";

export const DEFAULT_BOND_PX = 40;

export function distance(ax, ay, bx, by) {
  return Math.hypot(bx - ax, by - ay);
}

/** 点 (px,py) 到线段 AB 的最短距离。 */
export function pointSegmentDistance(px, py, ax, ay, bx, by) {
  const dx = bx - ax;
  const dy = by - ay;
  const len2 = dx * dx + dy * dy;
  if (len2 === 0) return distance(px, py, ax, ay);
  let t = ((px - ax) * dx + (py - ay) * dy) / len2;
  t = Math.max(0, Math.min(1, t));
  return distance(px, py, ax + t * dx, ay + t * dy);
}

/** 命中最近的原子。 */
export function hitAtom(mol, x, y, tol = 12) {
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
export function hitBond(mol, x, y, tol = 8) {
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
export function bondDirections(mol, atomId) {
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
export function freeDirection(mol, atom, samples = 36) {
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
export function attachAtom(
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
export function placeRing(mol, cx, cy, n, elFor = () => "C", { bondPx = DEFAULT_BOND_PX } = {}) {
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
export function fuseRingOnBond(mol, bond, n, { bondPx = DEFAULT_BOND_PX } = {}) {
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
export function setElement(atom, el) {
  atom.el = el;
  if (el === "H" && atom.charge !== 0) atom.charge = 0;
  return atom;
}

/** 改变形式电荷（限制在 −3…+3）。 */
export function bumpCharge(atom, delta) {
  const next = Math.max(-3, Math.min(3, (atom.charge || 0) + delta));
  atom.charge = next;
  return atom;
}

/** 切换一根键的级数：1 → 2 → 3 → 1。 */
export function cycleBondOrder(bond) {
  bond.order = bond.order >= 3 ? 1 : bond.order + 1;
  return bond;
}

/** 切换楔形：0（无）→ 1（实楔，朝纸面外）→ 6（虚楔，朝纸面内）→ 0。 */
export function cycleBondStereo(bond) {
  bond.stereo = bond.stereo === 0 ? 1 : bond.stereo === 1 ? 6 : 0;
  return bond;
}

/** 删除一个原子（连带它的键）。 */
export function deleteAtom(mol, atomId) {
  removeAtom(mol, atomId);
  return mol;
}

/** 删除一根键 —— 键两端都还有原子时只断键，不留孤立原子。 */
export function deleteBond(mol, a, b) {
  removeBond(mol, a, b);
  return mol;
}

/** 清空画板。 */
export function clearMolecule(mol) {
  mol.atoms = [];
  mol.bonds = [];
  return mol;
}

/** 统计（给界面显示"原子/键/规则"用）。 */
export function stats(mol) {
  return { atoms: mol.atoms.length, bonds: mol.bonds.length };
}
