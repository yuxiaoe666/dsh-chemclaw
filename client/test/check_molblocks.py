# -*- coding: utf-8 -*-
"""check_molblocks.py —— 用 RDKit 读回手写 molblock 生成器的产物，逐条校验。

跑法（先跑 test_molecule.mjs 生成 _out/）：
node client/test/test_molecule.mjs
$env:PYTHONUTF8="1"; python client/test/check_molblocks.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from rdkit import Chem
from rdkit.Chem import rdMolDescriptors

HERE = Path(__file__).resolve().parent
OUT = HERE / "_out"

OK = 0
BAD = 0


def check(label: str, cond: bool, extra: str = "") -> None:
    global OK, BAD
    if cond:
        OK += 1
        print("PASS", label)
    else:
        BAD += 1
        print("FAIL", label, "|", extra)


def load(name: str) -> Chem.Mol:
    p = OUT / name
    check(f"{name}: 文件存在", p.is_file())
    mol = Chem.MolFromMolFile(str(p), removeHs=False, sanitize=True)
    check(f"{name}: RDKit 能读（含 sanitize）", mol is not None and mol.GetNumAtoms() > 0)
    return mol


def main() -> int:
    cases = json.loads((OUT / "cases.json").read_text(encoding="utf-8"))
    extra = OUT / "editor_cases.json"
    if extra.is_file():
        cases = cases + json.loads(extra.read_text(encoding="utf-8"))
    labels: dict[str, str] = {}

    for case in cases:
        name = case["file"]
        mol = load(name)
        if mol is None:
            continue
        smi = Chem.MolToSmiles(mol)
        formula = rdMolDescriptors.CalcMolFormula(mol)
        print(f"     {name}: {smi}  [{formula}]")
        if case["expect"]:
            check(f"{name}: 规范式 == {case['expect']}", smi == case["expect"], smi)
        if name.startswith("wedge_br_"):
            centers = Chem.FindMolChiralCenters(
                mol, includeUnassigned=True, useLegacyImplementation=False
            )
            check(f"{name}: 楔形键被 RDKit 认成 1 个已定义立体中心",
                  len(centers) == 1 and centers[0][1] in ("R", "S"), str(centers))
            labels[name] = centers[0][1] if centers else "?"
            check(f"{name}: 规范式带立体标记", "@" in smi, smi)

    if "wedge_br_solid.mol" in labels and "wedge_br_hash.mol" in labels:
        check(
            "实楔 / 虚楔的 CIP 相反（证明楔形方向真被读到，不是被忽略）",
            labels["wedge_br_solid.mol"] != labels["wedge_br_hash.mol"],
            str(labels),
        )

    print(f"RESULT ok={OK} bad={BAD}")
    return 1 if BAD else 0


if __name__ == "__main__":
    sys.exit(main())
