/**
 * test_editor.mjs —— 画板编辑动作层（editor.js）的 Node 测试。
 *
 * 分两半：
 *  1) 纯几何/API 断言（在 Node 里直接判）；
 *  2) 把编辑出来的结构写成 molblock，交给 check_molblocks.py 用 RDKit 验证"真的读成对的分子"。
 *
 * 跑法：node client/test/test_editor.mjs
 */
import { mkdirSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import {
  attachAtom,
  bumpCharge,
  cycleBondOrder,
  cycleBondStereo,
  deleteAtom,
  distance,
  freeDirection,
  fuseRingOnBond,
  hitAtom,
  hitBond,
  placeRing,
  stats,
} from "../src/editor.js";
import { addAtom, atomById, emptyMolecule, toMolblock } from "../src/molecule.js";

const HERE = dirname(fileURLToPath(import.meta.url));
const OUT = join(HERE, "_out");
mkdirSync(OUT, { recursive: true });

let ok = 0;
let bad = 0;
function check(label, cond, extra = "") {
  if (cond) {
    ok += 1;
    console.log("PASS", label);
  } else {
    bad += 1;
    console.log("FAIL", label, "|", extra);
  }
}

const editorCases = [];
function emit(name, mol, expect) {
  writeFileSync(join(OUT, name + ".mol"), toMolblock(mol, { name }), "utf8");
  editorCases.push({ file: name + ".mol", expect: expect ?? null });
}

/** 所有原子两两之间的最短距离（判"有没有画重叠"）。 */
function minAtomDistance(mol) {
  let m = Infinity;
  for (let i = 0; i < mol.atoms.length; i++) {
    for (let j = i + 1; j < mol.atoms.length; j++) {
      m = Math.min(
        m,
        distance(mol.atoms[i].x, mol.atoms[i].y, mol.atoms[j].x, mol.atoms[j].y)
      );
    }
  }
  return m;
}

// ── 1) 放环 + 接取代基（苯环写成 Kekulé 交替键 → 苯酚）──────────────
let mol = emptyMolecule();
const ring = placeRing(mol, 0, 0, 6);
check(
  "放六元环 → 6 原子 6 键",
  JSON.stringify(stats(mol)) === '{"atoms":6,"bonds":6}',
  JSON.stringify(stats(mol))
);
[2, 1, 2, 1, 2, 1].forEach((order, i) => {
  mol.bonds[i].order = order;
});
const o = attachAtom(mol, ring[0], "O");
check(
  "接一个 O → 7 原子 7 键",
  stats(mol).atoms === 7 && stats(mol).bonds === 7,
  JSON.stringify(stats(mol))
);
check(
  "新原子的键长 == bondPx(40)",
  Math.abs(distance(o.x, o.y, ring[0].x, ring[0].y) - 40) < 1e-6,
  String(distance(o.x, o.y, ring[0].x, ring[0].y))
);
check(
  "接上去以后没有画重叠（最近原子距离 >= 25px）",
  minAtomDistance(mol) >= 25,
  String(minAtomDistance(mol))
);
emit("phenol_editor", mol, "Oc1ccccc1");

// ── 2) 稠合环：苯上稠一个六元环 → 萘（含 Kekulé 修正）────────────────
mol = emptyMolecule();
placeRing(mol, 0, 0, 6);
const before = stats(mol);
const added = fuseRingOnBond(mol, mol.bonds[0], 6);
check("稠合六元环 → 新增 4 个原子", added.length === 4, String(added.length));
check(
  "稠合后 = 10 原子 11 键",
  stats(mol).atoms === before.atoms + 4 && stats(mol).bonds === before.bonds + 5,
  JSON.stringify(stats(mol))
);
check("稠合环没有画出重叠", minAtomDistance(mol) >= 25, String(minAtomDistance(mol)));
// 萘的 Kekulé：共用键是单键，外圈 10 根键交替（共 5 根双键）。
// 外圈的走法是 bond6→7→8→9→10→1→2→3→4→5（新环那半边在前，原环那半边在后）。
mol.bonds[0].order = 1;
[2, 1, 2, 1, 2].forEach((order, i) => {
  mol.bonds[6 + i].order = order; // 新环那半边
});
[1, 2, 1, 2, 1].forEach((order, i) => {
  mol.bonds[1 + i].order = order; // 原环剩下那半边
});
emit("naphthalene_fused", mol, "c1ccc2ccccc2c1");

// ── 3) 五元环稠合也要不重叠 ────────────────────────────────────────
mol = emptyMolecule();
placeRing(mol, 0, 0, 6);
fuseRingOnBond(mol, mol.bonds[2], 5);
check(
  "苯上稠五元环 → 9 原子 10 键",
  stats(mol).atoms === 9 && stats(mol).bonds === 10,
  JSON.stringify(stats(mol))
);
check("稠五元环没有画出重叠", minAtomDistance(mol) >= 25, String(minAtomDistance(mol)));

// ── 4) 命中测试 ────────────────────────────────────────────────────
mol = emptyMolecule();
const r2 = placeRing(mol, 0, 0, 6);
check("点原子中心 → 命中该原子", hitAtom(mol, r2[2].x, r2[2].y) === r2[2]);
check("点空白处 → 没命中", hitAtom(mol, 500, 500) === null);
const mid = { x: (r2[0].x + r2[1].x) / 2, y: (r2[0].y + r2[1].y) / 2 };
check("点键中点 → 命中该键", hitBond(mol, mid.x, mid.y) === mol.bonds[0]);
check("点环中心 → 不命中键（离键够远）", hitBond(mol, 0, 0) === null);

// ── 5) freeDirection 真的挑空位 ─────────────────────────────────────
mol = emptyMolecule();
const cA = addAtom(mol, "C", 0, 0);
const cB = attachAtom(mol, cA, "C", { angle: 0 });
attachAtom(mol, cB, "C", { angle: 0 }); // 现在 cB 的左(π)、右(0)都被占
const th = freeDirection(mol, cB);
check(
  "链中间的原子，空方向接近垂直（±90°）",
  Math.abs(Math.abs(th) - Math.PI / 2) < 0.2,
  String(th)
);
attachAtom(mol, cB, "C", { angle: th });
check("按空方向接的原子不与其他原子重叠", minAtomDistance(mol) >= 25, String(minAtomDistance(mol)));
// 注意：这是把第 4 个碳接在**中间**那个碳上（垂直方向），所以骨架上就是异丁烷，不是正丁烷。
emit("chain_editor", mol, "CC(C)C");

// ── 6) 键级 / 楔形 / 电荷 的循环与钳制 ──────────────────────────────
mol = emptyMolecule();
const a1 = addAtom(mol, "C", 0, 0);
attachAtom(mol, a1, "C");
const bond = mol.bonds[0];
check("键级循环 1→2", cycleBondOrder(bond).order === 2);
check("键级循环 2→3", cycleBondOrder(bond).order === 3);
check("键级循环 3→1", cycleBondOrder(bond).order === 1);
check("楔形循环 0→1", cycleBondStereo(bond).stereo === 1);
check("楔形循环 1→6", cycleBondStereo(bond).stereo === 6);
check("楔形循环 6→0", cycleBondStereo(bond).stereo === 0);
const at = atomById(mol, a1.id);
check("电荷 +1", bumpCharge(at, 1).charge === 1);
check("电荷钳制在上限 +3", bumpCharge(at, 5).charge === 3);
check("电荷钳制在下限 −3", bumpCharge(at, -99).charge === -3);

// ── 7) 删除 ────────────────────────────────────────────────────────
mol = emptyMolecule();
placeRing(mol, 0, 0, 6);
const sub = attachAtom(mol, mol.atoms[0], "O");
deleteAtom(mol, sub.id);
check(
  "删掉取代基原子后只剩 6 原子 6 键",
  stats(mol).atoms === 6 && stats(mol).bonds === 6,
  JSON.stringify(stats(mol))
);
check("被删的原子确实不在里面了", !mol.atoms.some((a) => a.id === sub.id));

writeFileSync(join(OUT, "editor_cases.json"), JSON.stringify(editorCases, null, 2), "utf8");
console.log(`RESULT ok=${ok} bad=${bad}`);
process.exit(bad ? 1 : 0);
