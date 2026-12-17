"""构建本地物性库 `data/properties.json`：从 PubChem 抓常用溶剂/试剂的实验物性。

跑一次即可（约 1–2 分钟），之后 `property_lookup` 离线秒查。
每条都带 CID 与抓取日期，可追溯；抓不到的字段留空，不填猜测值。

用法：
    python build_property_db.py            # 全量重建
    python build_property_db.py toluene    # 只补某几个（增量）
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import server as S

DATA_DIR = S.SCRIPT_DIR / "data"
OUT = DATA_DIR / "properties.json"

# 关注的 PubChem 实验性质章节（pug_view 的 TOCHeading）
KEEP = (
    "Physical Description",
    "Color/Form",
    "Odor",
    "Boiling Point",
    "Melting Point",
    "Density",
    "Refractive Index",
    "Vapor Pressure",
    "Solubility",
    "Flash Point",
    "Stability/Shelf Life",
    "Decomposition",
    "Viscosity",
    "Dissociation Constants",
)

# 常用溶剂 + 常用试剂（英文名走 PubChem 同义词索引；解析不到的会列在报告里）
NAMES = [
    # —— 溶剂 ——
    "dichloromethane", "tetrahydrofuran", "diethyl ether", "N,N-dimethylformamide",
    "dimethyl sulfoxide", "acetonitrile", "methanol", "ethanol", "2-propanol",
    "toluene", "benzene", "hexane", "heptane", "ethyl acetate", "acetone",
    "chloroform", "carbon tetrachloride", "pyridine", "acetic acid",
    "trifluoroacetic acid", "water", "1,4-dioxane", "1,2-dichloroethane",
    "methyl tert-butyl ether", "pentane", "cyclohexane", "nitromethane",
    "formic acid", "chlorobenzene", "anisole", "2-methyltetrahydrofuran",
    "N-methyl-2-pyrrolidone", "dimethylacetamide", "sulfolane", "isooctane",
    # —— 碱 / 试剂 ——
    "triethylamine", "N,N-diisopropylethylamine", "1,8-diazabicyclo[5.4.0]undec-7-ene",
    "sodium hydride", "n-butyllithium", "potassium tert-butoxide",
    "lithium diisopropylamide", "potassium bis(trimethylsilyl)amide",
    "sodium bis(trimethylsilyl)amide", "methyllithium",
    "potassium carbonate", "cesium carbonate", "sodium carbonate",
    "lithium aluminium hydride", "sodium borohydride", "diisobutylaluminium hydride",
    "thionyl chloride", "oxalyl chloride", "methanesulfonyl chloride",
    "4-toluenesulfonyl chloride", "trifluoromethanesulfonic anhydride",
    "N-bromosuccinimide", "N-chlorosuccinimide", "3-chloroperoxybenzoic acid",
    "4-dimethylaminopyridine", "imidazole", "trimethylsilyl chloride",
    "tetrabutylammonium fluoride", "1-hydroxybenzotriazole",
    "dicyclohexylcarbodiimide", "triethylsilane", "iodomethane", "benzyl bromide",
    "phenylmagnesium bromide", "titanium tetrachloride", "aluminium chloride",
    "boron trifluoride etherate", "4-toluenesulfonic acid", "copper(I) iodide",
    "tetrakis(triphenylphosphine)palladium(0)", "zinc", "magnesium",
]

# 中文别名（只为检索方便，不存任何结构或数值）
ZH = {
    "dichloromethane": ["二氯甲烷", "DCM"],
    "tetrahydrofuran": ["四氢呋喃", "THF"],
    "diethyl ether": ["乙醚", "Et2O"],
    "N,N-dimethylformamide": ["DMF", "N,N-二甲基甲酰胺"],
    "dimethyl sulfoxide": ["DMSO", "二甲基亚砜"],
    "acetonitrile": ["乙腈", "MeCN"],
    "methanol": ["甲醇", "MeOH"],
    "ethanol": ["乙醇", "EtOH"],
    "2-propanol": ["异丙醇", "IPA"],
    "toluene": ["甲苯"],
    "benzene": ["苯"],
    "hexane": ["己烷", "正己烷"],
    "heptane": ["庚烷"],
    "ethyl acetate": ["乙酸乙酯", "EtOAc"],
    "acetone": ["丙酮"],
    "chloroform": ["氯仿"],
    "carbon tetrachloride": ["四氯化碳"],
    "pyridine": ["吡啶"],
    "acetic acid": ["乙酸", "醋酸", "AcOH"],
    "trifluoroacetic acid": ["三氟乙酸", "TFA"],
    "water": ["水"],
    "1,4-dioxane": ["二氧六环", "dioxane"],
    "1,2-dichloroethane": ["二氯乙烷", "DCE"],
    "methyl tert-butyl ether": ["MTBE"],
    "pentane": ["戊烷"],
    "cyclohexane": ["环己烷"],
    "nitromethane": ["硝基甲烷"],
    "formic acid": ["甲酸"],
    "triethylamine": ["三乙胺", "Et3N", "TEA"],
    "N,N-diisopropylethylamine": ["DIPEA", "DIPEA (Hünig's base)"],
    "1,8-diazabicyclo[5.4.0]undec-7-ene": ["DBU", "1,8-二氮杂二环[5.4.0]十一碳-7-烯"],
    "sodium hydride": ["NaH", "氢化钠"],
    "n-butyllithium": ["正丁基锂", "n-BuLi"],
    "potassium tert-butoxide": ["叔丁醇钾", "KOtBu", "t-BuOK", "tBuOK"],
    "lithium diisopropylamide": ["LDA"],
    "potassium bis(trimethylsilyl)amide": ["KHMDS"],
    "sodium bis(trimethylsilyl)amide": ["NaHMDS"],
    "methyllithium": ["MeLi", "甲基锂"],
    "potassium carbonate": ["碳酸钾", "K2CO3"],
    "cesium carbonate": ["碳酸铯", "Cs2CO3"],
    "sodium carbonate": ["碳酸钠", "Na2CO3"],
    "lithium aluminium hydride": ["LAH", "氢化铝锂", "LiAlH4"],
    "sodium borohydride": ["硼氢化钠", "NaBH4"],
    "diisobutylaluminium hydride": ["DIBAL-H", "DIBAL"],
    "thionyl chloride": ["氯化亚砜", "SOCl2"],
    "oxalyl chloride": ["草酰氯"],
    "methanesulfonyl chloride": ["MsCl", "甲磺酰氯"],
    "4-toluenesulfonyl chloride": ["TsCl", "对甲苯磺酰氯"],
    "trifluoromethanesulfonic anhydride": ["Tf2O", "三氟甲磺酸酐"],
    "N-bromosuccinimide": ["NBS"],
    "N-chlorosuccinimide": ["NCS"],
    "3-chloroperoxybenzoic acid": ["mCPBA", "间氯过氧苯甲酸"],
    "4-dimethylaminopyridine": ["DMAP"],
    "imidazole": ["咪唑"],
    "trimethylsilyl chloride": ["TMSCl"],
    "tetrabutylammonium fluoride": ["TBAF"],
    "1-hydroxybenzotriazole": ["HOBt"],
    "dicyclohexylcarbodiimide": ["DCC"],
    "triethylsilane": ["Et3SiH", "TES"],
    "iodomethane": ["碘甲烷", "MeI"],
    "benzyl bromide": ["溴化苄", "BnBr"],
    "phenylmagnesium bromide": ["苯基溴化镁", "PhMgBr"],
    "titanium tetrachloride": ["TiCl4"],
    "aluminium chloride": ["三氯化铝", "AlCl3"],
    "boron trifluoride etherate": ["BF3·OEt2", "三氟化硼乙醚"],
    "4-toluenesulfonic acid": ["对甲苯磺酸", "TsOH", "PTSA"],
    "copper(I) iodide": ["CuI", "碘化亚铜"],
    "tetrakis(triphenylphosphine)palladium(0)": ["Pd(PPh3)4"],
    "zinc": ["锌", "Zn"],
    "magnesium": ["镁", "Mg"],
}


def build_one(name: str) -> tuple[dict | None, str]:
    """抓一条；返回 (条目, 失败原因)。"""
    try:
        cid, how = S._cid_from(name, "name")
    except Exception as exc:  # noqa: BLE001
        return None, f"CID 解析失败：{exc}"
    if not cid:
        return None, f"PubChem 无此名称（{how}）"

    entry: dict = {"name": name, "aliases": ZH.get(name, []), "cid": cid}
    try:
        pc = S._pubchem_props(
            cid,
            "MolecularFormula,MolecularWeight,SMILES,ConnectivitySMILES,"
            "XLogP,TPSA,HBondDonorCount,HBondAcceptorCount,InChIKey",
        )
        entry["pubchem"] = pc
        entry["smiles"] = pc.get("SMILES") or pc.get("ConnectivitySMILES")
    except Exception as exc:  # noqa: BLE001
        entry["pubchem_error"] = str(exc)

    try:
        idx = S._pug_index(cid)
        entry["props"] = {k: idx[k] for k in KEEP if idx.get(k)}
    except Exception as exc:  # noqa: BLE001
        entry["props_error"] = str(exc)
        entry["props"] = {}

    try:
        ghs = S._ghs(cid)
        entry["ghs"] = {
            "signal_word": ghs.get("signal_word"),
            "hazard_statements": (ghs.get("hazard_statements") or [])[:12],
            "pictograms": ghs.get("pictograms") or [],
        }
    except Exception:
        entry["ghs"] = {}
    return entry, ""


def main(argv: list[str]) -> int:
    names = argv[1:] or NAMES
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    entries: dict = {}
    if OUT.exists() and argv[1:]:
        try:
            entries = json.loads(OUT.read_text(encoding="utf-8")).get("entries") or {}
        except Exception:
            entries = {}

    ok, fail = 0, []
    for i, name in enumerate(names, 1):
        t0 = time.time()
        entry, why = build_one(name)
        if entry:
            entries[str(entry["cid"])] = entry
            got = len(entry.get("props") or {})
            print(f"[{i}/{len(names)}] OK   {name:45s} CID {entry['cid']:<9} "
                  f"物性 {got:2d} 项  {time.time() - t0:5.1f}s")
            ok += 1
        else:
            fail.append((name, why))
            print(f"[{i}/{len(names)}] MISS {name:45s} {why}")

    payload = {
        "built": time.strftime("%Y-%m-%d"),
        "source": "PubChem PUG-VIEW / PUG REST（每条带 CID，可回溯）",
        "count": len(entries),
        "entries": entries,
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n写入 {OUT}  共 {len(entries)} 条（本次成功 {ok}，失败 {len(fail)}）")
    for name, why in fail:
        print(f"  MISS {name}: {why}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
