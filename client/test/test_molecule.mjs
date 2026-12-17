/**
 * test_molecule.mjs —— 手写 molblock 生成器的用例生成端。
 *
 * 生成若干 .mol 到 test/_out/，并写下 cases.json（期望的 RDKit 规范 SMILES），
 * 由 check_molblocks.py 用 RDKit 读回校验。
 *
 * 跑法：node client/test/test_molecule.mjs
 */
import { mkdirSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import { addAtom, addBond, emptyMolecule, toMolblock } from "../src/molecule.js";

const HERE = dirname(fileURLToPath(import.meta.url));
const OUT = join(HERE, "_out");
mkdirSync(OUT, { recursive: true });

const cases = [];

function emit(name, mol, expect) {
  writeFileSync(join(OUT, name + ".mol"), toMolblock(mol, { name }), "utf8");
  cases.push({ file: name + ".mol", expect: expect ?? null });
}

/** 在 (cx,cy) 画一个 n 元环；el 可以是元素符号或 (i)=>符号；orders 给每根键的级数。 */
function ring(mol, n, cx, cy, r, el = "C", orders = null) {
  const atoms = [];
  for (let i = 0; i < n; i++) {
    const th = (Math.PI * 2 * i) / n - Math.PI / 2;
    atoms.push(
      addAtom(
        mol,
        typeof el === "function" ? el(i) : el,
        cx + r * Math.cos(th),
        cy + r * Math.sin(th)
      )
    );
  }
  for (let i = 0; i < n; i++) {
    addBond(mol, atoms[i], atoms[(i + 1) % n], orders ? orders[i] : 1);
  }
  return atoms;
}

// 1) 苯：交替单双键（Kekulé）→ RDKit 应自己识别成芳香
let m = emptyMolecule();
ring(m, 6, 0, 0, 40, "C", [2, 1, 2, 1, 2, 1]);
emit("benzene", m, "c1ccccc1");

// 2) 环己烷：全单键
m = emptyMolecule();
ring(m, 6, 0, 0, 40);
emit("cyclohexane", m, "C1CCCCC1");

// 3) 吡啶：环上一个 N
m = emptyMolecule();
ring(m, 6, 0, 0, 40, (i) => (i === 0 ? "N" : "C"), [2, 1, 2, 1, 2, 1]);
emit("pyridine", m, "c1ccncc1");

// 4) 萘：两个并环（共用两个原子）
m = emptyMolecule();
const a = [];
for (let i = 0; i < 10; i++) {
  const th = (Math.PI * 2 * i) / 10 - Math.PI / 2;
  a.push(addAtom(m, "C", 40 * Math.cos(th), 40 * Math.sin(th)));
}
for (let i = 0; i < 10; i++) addBond(m, a[i], a[(i + 1) % 10], i % 2 === 0 ? 2 : 1);
emit("cyclodecapentaene", m, null); // 只要求能读回、不求特定写法

// 5) 乙酸根：形式电荷 -1
m = emptyMolecule();
const c1 = addAtom(m, "C", -40, 0);
const c2 = addAtom(m, "C", 0, 0);
const o1 = addAtom(m, "O", 0, -40, -1);
const o2 = addAtom(m, "O", 40, 0);
addBond(m, c1, c2);
addBond(m, c2, o1);
addBond(m, c2, o2, 2);
emit("acetate", m, "CC(=O)[O-]");

// 6/7) 手性：CHBrClF，只把 C–Br 画成楔形（实楔 / 虚楔各一份）——两者 CIP 必须相反
function chbrclf(hashBr) {
  const mm = emptyMolecule();
  const c = addAtom(mm, "C", 0, 0);
  const br = addAtom(mm, "Br", 40, -40);
  const cl = addAtom(mm, "Cl", 40, 40);
  const f = addAtom(mm, "F", -40, -40);
  const h = addAtom(mm, "H", -40, 40);
  addBond(mm, c, br, 1, hashBr ? 6 : 1);
  addBond(mm, c, cl);
  addBond(mm, c, f);
  addBond(mm, c, h);
  return mm;
}
emit("wedge_br_solid", chbrclf(false), null);
emit("wedge_br_hash", chbrclf(true), null);

writeFileSync(join(OUT, "cases.json"), JSON.stringify(cases, null, 2), "utf8");
console.log("wrote " + cases.length + " molblocks -> " + OUT);
