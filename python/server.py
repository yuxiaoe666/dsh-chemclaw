#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 dsh-chemclaw contributors
"""chem-mcp — 化学 MCP server（RDKit 计算/画图 + PubChem / ChEMBL 查库）。

设计铁律:
  * 一切化学事实必须走工具，并附来源（PubChem CID / URL）；
  * 名称 -> 结构**强制**走 PubChem，查不到就报错，绝不凭记忆编 SMILES；
  * 出图失败就报错，不返回占位图。

传输: stdio。入口: `python server.py`
"""

from __future__ import annotations

import json
import os
import re
import socket
import sys
import time
from itertools import combinations
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Optional

from mcp.server.fastmcp import FastMCP, Image
from rdkit import Chem, RDLogger
from rdkit import rdBase
from rdkit.Chem import AllChem, Descriptors, rdDepictor, rdMolDescriptors
from rdkit.Chem.Draw import rdMolDraw2D

# RDKit 的日志走 stderr，避免污染 stdio 上的 MCP 协议帧。
RDLogger.DisableLog("rdApp.info")
RDLogger.DisableLog("rdApp.warning")

PUG = "https://pubchem.ncbi.nlm.nih.gov/rest/pug"
PUG_VIEW = "https://pubchem.ncbi.nlm.nih.gov/rest/pug_view"
UA = "chem-mcp/0.1 (self-hosted; contact: local user)"

SCRIPT_DIR = Path(__file__).resolve().parent
OUT_DIR = Path(os.environ.get("CHEM_MCP_OUT_DIR") or (SCRIPT_DIR / "out")).resolve()

# 出处（provenance）：每个数字都要能回答"这是查来的还是算来的"。
ORIGIN_PUBCHEM = "PubChem 数据库实测（非计算）"
ORIGIN_RDKIT = "RDKit 计算值（非实验值）"

# ------------------------------------------------------------------ 别名表 v1
# 铁律：别名表只做"换名"，不做"换结构"。表里**不存 SMILES、也不存 CID**——
# 换完的名字仍然走 PubChem，CID 一律由 PubChem 给。这样表本身不会变成幻觉源：
# 写错了会被真实查询打回（evals 里有一条"遍历整张表，每条都必须能查到"的断言）。
ZH_ALIASES: dict[str, str] = {
    # 药物
    "阿司匹林": "aspirin",
    "乙酰水杨酸": "acetylsalicylic acid",
    "咖啡因": "caffeine",
    "布洛芬": "ibuprofen",
    "对乙酰氨基酚": "acetaminophen",
    "扑热息痛": "acetaminophen",
    "萘普生": "naproxen",
    "双氯芬酸": "diclofenac",
    "奥美拉唑": "omeprazole",
    "二甲双胍": "metformin",
    "阿莫西林": "amoxicillin",
    "伊马替尼": "imatinib",
    # 溶剂 / 常用试剂
    "甲醇": "methanol",
    "乙醇": "ethanol",
    "丙酮": "acetone",
    "乙腈": "acetonitrile",
    "乙酸乙酯": "ethyl acetate",
    "二氯甲烷": "dichloromethane",
    "三氯甲烷": "chloroform",
    "氯仿": "chloroform",
    "四氢呋喃": "tetrahydrofuran",
    "二甲基亚砜": "dimethyl sulfoxide",
    "二甲基甲酰胺": "dimethylformamide",
    "三乙胺": "triethylamine",
    "吡啶": "pyridine",
    "咪唑": "imidazole",
    "乙醚": "diethyl ether",
    "正己烷": "hexane",
    # 基础有机物
    "苯": "benzene",
    "甲苯": "toluene",
    "苯酚": "phenol",
    "苯甲酸": "benzoic acid",
    "乙酸": "acetic acid",
    "尿素": "urea",
    "葡萄糖": "glucose",
    "果糖": "fructose",
    "蔗糖": "sucrose",
    "甘氨酸": "glycine",
    "丙氨酸": "alanine",
    "降冰片烯": "norbornene",
}

# 缩写：PubChem 同义词索引已经能解析多数（AIBN / TsCl / t-BuOK 实测可查），
# 这里只补它漏的。candidates ≥ 2 表示该缩写本身有歧义 → 必须让用户选，绝不替他选。
# 常见中文俗名（化学 agent 最容易被问到的那些）；未收录的一律走 PubChem + 拒答。
ZH_ALIASES.update({
    "偶氮苯": "azobenzene",
    "二苯基二氮烯": "azobenzene",
    "苯甲醛": "benzaldehyde",
    "苯甲酸": "benzoic acid",
    "苯甲醇": "benzyl alcohol",
    "硝基苯": "nitrobenzene",
    "苯胺": "aniline",
    "苯酚": "phenol",
    "甲苯": "toluene",
    "乙腈": "acetonitrile",
    "丙酮": "acetone",
    "乙酸乙酯": "ethyl acetate",
    "二氯甲烷": "dichloromethane",
    "四氢呋喃": "tetrahydrofuran",
    "二甲基亚砜": "dimethyl sulfoxide",
    "三乙胺": "triethylamine",
    "对甲苯磺酰氯": "tosyl chloride",
    "偶氮二异丁腈": "azobisisobutyronitrile",
    "叔丁醇钾": "potassium tert-butoxide",
    "苯乙烯": "styrene",
    "萘": "naphthalene",
    "吡啶": "pyridine",
    "吡咯": "pyrrole",
    "呋喃": "furan",
    "噻吩": "thiophene",
    "咪唑": "imidazole",
    "吲哚": "indole",
    "喹啉": "quinoline",
    "甘油": "glycerol",
    "葡萄糖": "glucose",
    "胆固醇": "cholesterol",
    "布洛芬": "ibuprofen",
    "对乙酰氨基酚": "acetaminophen",
})

# 键是"去掉空格 + 转小写"后的形式。
ABBREV_HINTS: dict[str, list[dict[str, str]]] = {
    "cbscatalyst": [
        {"label": "(S)-CBS（Corey–Bakshi–Shibata 催化剂）", "query": "(S)-2-methyl-CBS-oxazaborolidine"},
        {"label": "(R)-CBS", "query": "(R)-2-methyl-CBS-oxazaborolidine"},
    ],
    "cbs试剂": [
        {"label": "(S)-CBS（Corey–Bakshi–Shibata 催化剂）", "query": "(S)-2-methyl-CBS-oxazaborolidine"},
        {"label": "(R)-CBS", "query": "(R)-2-methyl-CBS-oxazaborolidine"},
    ],
}


def _has_cjk(text: str) -> bool:
    return any("\u3400" <= ch <= "\u9fff" for ch in text)


_XLATE_CACHE: dict[str, Optional[str]] = {}
XLATE_URL = "https://api.mymemory.translated.net/get"


def _translate_zh_to_en(text: str) -> Optional[str]:
    """中文名 → 英文名（MyMemory 免费接口，无 key、无配额账号）。

    失败一律返回 None —— 翻译不出来就拒答，绝不用模型自己的"记忆"顶替。
    """
    key = text.strip()
    if key in _XLATE_CACHE:
        return _XLATE_CACHE[key]
    out: Optional[str] = None
    try:
        q = urllib.parse.quote(key, safe="")
        data = _get_json(f"{XLATE_URL}?q={q}&langpair=zh-CN%7Cen", timeout=12.0, retries=1)
        cand = ((data or {}).get("responseData") or {}).get("translatedText") or ""
        cand = cand.strip()
        bad = ("MYMEMORY WARNING", "QUERY LENGTH LIMIT", "INVALID")
        if cand and cand.isascii() and not any(b in cand.upper() for b in bad):
            out = cand
    except Exception:
        out = None
    _XLATE_CACHE[key] = out
    return out


def _alias_lookup(query: str) -> tuple[str, Optional[dict[str, Any]]]:
    """换名（不改结构）。返回 (真正去查的名字, 换名记录 or None)；歧义缩写直接抛错。

    中文名的解析顺序：本地别名表（离线、最准）→ 机器翻译（明确标注、可核对）→ 原样去查。
    """
    key = query.strip().lower().replace(" ", "").replace("　", "")
    hint = ABBREV_HINTS.get(key)
    if hint:
        opts = "；".join(f"{c['label']} → 请用 {c['query']!r} 再查" for c in hint)
        raise ValueError(f"{query!r} 是歧义缩写，拒绝替你二选一：{opts}")
    target = ZH_ALIASES.get(query.strip()) or ZH_ALIASES.get(key)
    if target:
        return target, {"from": query, "to": target, "kind": "本地别名表：中文名→英文通用名"}
    if _has_cjk(query):
        en = _translate_zh_to_en(query)
        if en:
            return en, {
                "from": query,
                "to": en,
                "kind": "机器翻译（MyMemory）——不在本地别名表，请核对译名",
            }
    return query, None

mcp = FastMCP("chem")


# ──────────────────── 网络自适应：直连 / 代理 自动切换 ────────────────────
# 规则：默认直连；直连失败才逐个试代理。已知只有代理才通的域名（Wikipedia 一类）
# 反过来先试代理。代理来源：环境变量 → 本机常见端口探测。全部候选都失败才报错。
# 这样"有代理"和"没代理"两种机器用的是同一份代码，不需要改配置。

_NEEDS_PROXY_HOSTS = ("wikipedia.org", "wikidata.org")
_COMMON_PROXY_PORTS = (7890, 7897, 10809, 10808, 1080, 8889, 33210, 7891, 8080)
_PROXY_ENV_KEYS = ("CHEM_MCP_HTTP_PROXY", "HTTPS_PROXY", "https_proxy",
                   "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy")
_CHOSEN: Optional[str] = None   # None=未确定；""=确定直连；其它=代理 URL
_PROBED = False
_PROXY_CACHE: list[str] = []


def _proxy_candidates() -> list[str]:
    global _PROBED, _PROXY_CACHE
    if _PROBED:
        return _PROXY_CACHE
    _PROBED = True
    out: list[str] = []
    for key in _PROXY_ENV_KEYS:
        v = (os.environ.get(key) or "").strip()
        if v and not v.lower().startswith("socks") and v not in out:
            out.append(v)
    for port in _COMMON_PROXY_PORTS:
        s = socket.socket()
        s.settimeout(0.25)
        try:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                url = f"http://127.0.0.1:{port}"
                if url not in out:
                    out.append(url)
        except Exception:
            pass
        finally:
            s.close()
    _PROXY_CACHE = out
    return out


def _proxy_label() -> str:
    if _CHOSEN is None:
        return "未探测"
    return "直连" if _CHOSEN == "" else f"代理 {_CHOSEN}"


def _http_get_bytes(url: str, timeout: float = 20.0) -> bytes:
    """带代理自适应的 GET。返回原始字节；所有候选通道都失败才抛错。"""
    global _CHOSEN
    need_proxy = any(h in url for h in _NEEDS_PROXY_HOSTS)
    cands = _proxy_candidates()
    order: list[Optional[str]] = (list(cands) + [None]) if need_proxy else ([None] + list(cands))
    if _CHOSEN:                      # 已知能用的代理提到最前
        order = [_CHOSEN] + [p for p in order if p != _CHOSEN]
    elif _CHOSEN == "" and None in order:   # 已知直连可用
        order = [None] + [p for p in order if p is not None]

    seen: set[Optional[str]] = set()
    tried: list[str] = []
    last: Optional[Exception] = None
    for proxy in order:
        if proxy in seen:
            continue
        seen.add(proxy)
        try:
            handler = urllib.request.ProxyHandler({"http": proxy, "https": proxy} if proxy else {})
            opener = urllib.request.build_opener(handler)
            opener.addheaders = [("User-Agent", UA), ("Accept", "application/json")]
            with opener.open(url, timeout=timeout) as resp:
                data = resp.read()
            _CHOSEN = proxy or ""
            return data
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                raise
            last = exc
            tried.append(f"{proxy or '直连'}:HTTP{exc.code}")
        except Exception as exc:  # noqa: BLE001
            last = exc
            tried.append(f"{proxy or '直连'}:{type(exc).__name__}")
    detail = "、".join(tried[:6])
    raise RuntimeError(f"所有网络通道都失败（{detail}）: {url}（{type(last).__name__ if last else '未知'}）")


def _get_json(url: str, timeout: float = 20.0, retries: int = 3) -> Optional[dict]:
    """GET → JSON。404 -> None（= 查无此物）；其它错误重试后抛错。

    走 `_http_get_bytes`（自动在直连/代理之间切换），因此 PubChem、ChEMBL、
    MyMemory、Wikipedia 在"有代理/无代理"两种机器上都能用。
    """
    last = "unknown"
    for attempt in range(retries):
        try:
            return json.loads(_http_get_bytes(url, timeout).decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return None
            last = f"HTTP {exc.code}"
        except RuntimeError as exc:
            last = str(exc)[:200]
        except Exception as exc:  # noqa: BLE001 - 网络层任何异常都换算成可读错误
            last = f"{type(exc).__name__}: {exc}"
        if attempt < retries - 1:
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"HTTP 请求失败（{last}）: {url}")


def _save_blob(stem: str, data: bytes, suffix: str) -> Path:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", stem)[:60] or "structure"
    path = OUT_DIR / f"{safe}_{time.strftime('%Y%m%d-%H%M%S')}.{suffix}"
    path.write_bytes(data)
    return path


def _mol(smiles: str) -> Chem.Mol:
    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        raise ValueError(
            f"无效 SMILES: {smiles!r} —— 拒绝继续。"
            "如果是化合物名称，请先用 resolve_name 走 PubChem 解析。"
        )
    Chem.AssignStereochemistry(mol, cleanIt=True, force=True)
    return mol


def _descriptors(mol: Chem.Mol) -> dict[str, Any]:
    return {
        "formula": rdMolDescriptors.CalcMolFormula(mol),
        "mw": round(Descriptors.MolWt(mol), 3),
        "exact_mass": round(Descriptors.ExactMolWt(mol), 5),
        "logp": round(Descriptors.MolLogP(mol), 3),
        "tpsa": round(Descriptors.TPSA(mol), 3),
        "hbd": Descriptors.NumHDonors(mol),
        "hba": Descriptors.NumHAcceptors(mol),
        "rotatable_bonds": Descriptors.NumRotatableBonds(mol),
        "rings": rdMolDescriptors.CalcNumRings(mol),
        "aromatic_rings": rdMolDescriptors.CalcNumAromaticRings(mol),
        "formal_charge": Chem.GetFormalCharge(mol),
        "heavy_atoms": mol.GetNumHeavyAtoms(),
        "stereocenters": len(Chem.FindMolChiralCenters(mol, includeUnassigned=True)),
        "is_chiral": _chirality(mol)["is_chiral"],
        "canonical_smiles": Chem.MolToSmiles(mol),
        "origin": ORIGIN_RDKIT,
    }


def _chirality(mol: Chem.Mol) -> dict[str, Any]:
    """分子整体是否手性 —— 和"有几个立体中心"是两件事。

    判据（对映体规范化对比法）：按子集逐个反转立体中心的构型，只要有**任一反转**能得到
    与原分子完全相同的规范 SMILES，说明该分子与自己的镜像重合（存在镜面/反演中心）→ 非手性。
    降冰片烯、meso-酒石酸就是这个情形：2 个真立体中心 + 分子整体非手性。
    """
    centers = Chem.FindMolChiralCenters(mol, includeUnassigned=True, useLegacyImplementation=False)
    n = len(centers)
    unassigned = [a for a, tag in centers if tag == "?"]
    if n == 0:
        return {"is_chiral": False, "stereocenters": 0, "evidence": "没有任何立体中心 → 非手性"}
    if unassigned:
        return {
            "is_chiral": None,
            "stereocenters": n,
            "evidence": f"有 {len(unassigned)} 个未定义的立体中心 {unassigned} → 无法判定，先补全立体化学",
        }
    if n > 8:
        return {
            "is_chiral": None,
            "stereocenters": n,
            "evidence": f"{n} 个立体中心，超过 2^8 枚举上限 → 未判定",
        }
    base = Chem.MolToSmiles(mol)
    idxs = [a for a, _ in centers]
    for k in range(1, n + 1):
        for combo in combinations(idxs, k):
            probe = Chem.RWMol(mol)
            for a in combo:
                probe.GetAtomWithIdx(a).InvertChirality()
            out = probe.GetMol()
            Chem.AssignStereochemistry(out, cleanIt=True, force=True)
            if Chem.MolToSmiles(out) == base:
                return {
                    "is_chiral": False,
                    "stereocenters": n,
                    "evidence": (
                        f"有 {n} 个真立体中心，但把 {list(combo)} 反构型后得到同一分子"
                        "（镜面对称/内消旋）→ 原子有手性，分子整体非手性"
                    ),
                }
    return {
        "is_chiral": True,
        "stereocenters": n,
        "evidence": f"{n} 个立体中心，且任何反转都改变分子 → 分子整体手性",
    }


def _anomalies(mol: Chem.Mol) -> dict[str, Any]:
    """结构异常汇总：形式电荷 / 自由基 / 同位素 / 未定义立体中心（计划第 1 条）。"""
    centers = Chem.FindMolChiralCenters(mol, includeUnassigned=True, useLegacyImplementation=False)
    return {
        "formal_charges": [
            {"atom": a.GetIdx(), "symbol": a.GetSymbol(), "charge": a.GetFormalCharge()}
            for a in mol.GetAtoms()
            if a.GetFormalCharge() != 0
        ],
        "radicals": [
            {"atom": a.GetIdx(), "symbol": a.GetSymbol(), "electrons": a.GetNumRadicalElectrons()}
            for a in mol.GetAtoms()
            if a.GetNumRadicalElectrons() != 0
        ],
        "isotopes": [
            {"atom": a.GetIdx(), "symbol": a.GetSymbol(), "isotope": a.GetIsotope()}
            for a in mol.GetAtoms()
            if a.GetIsotope() != 0
        ],
        "unassigned_stereocenters": [a for a, tag in centers if tag == "?"],
    }


def _stereo_report(mol: Chem.Mol) -> dict[str, Any]:
    centers = Chem.FindMolChiralCenters(mol, includeUnassigned=True, useLegacyImplementation=False)
    unassigned = [a for a, tag in centers if tag == "?"]
    return {
        "chiral_centers": [{"atom_index": a, "label": tag} for a, tag in centers],
        "unassigned_stereocenters": unassigned,
        "double_bond_stereo": [
            {
                "bond": f"{b.GetBeginAtomIdx()}-{b.GetEndAtomIdx()}",
                "stereo": str(b.GetStereo()),
            }
            for b in mol.GetBonds()
            if b.GetStereo() != Chem.BondStereo.STEREONONE
        ],
    }


def _pubchem_props(cid: int, props: str) -> dict[str, Any]:
    data = _get_json(f"{PUG}/compound/cid/{cid}/property/{props}/JSON")
    if not data:
        raise RuntimeError(f"PubChem 未返回 CID {cid} 的性质")
    return data["PropertyTable"]["Properties"][0]


def _cid_from(identifier: str, id_type: str) -> tuple[Optional[int], str]:
    """identifier -> CID。返回 (cid, 实际使用的 namespace)。"""
    raw = identifier.strip()
    ns = id_type.strip().lower()
    if ns == "auto":
        if raw.isdigit():
            ns = "cid"
        elif "/" in raw and raw.rsplit("/", 1)[-1].isdigit():
            ns = "cid"
        else:
            ns = "name"
    if ns == "cid":
        cid = int(raw.rsplit("/", 1)[-1])
        return cid, "cid"
    quoted = urllib.parse.quote(raw, safe="")
    data = _get_json(f"{PUG}/compound/{ns}/{quoted}/cids/JSON")
    if not data:
        return None, ns
    cids = data.get("IdentifierList", {}).get("CID") or []
    return (cids[0] if cids else None), ns


def _ghs(cid: int) -> dict[str, Any]:
    """best-effort 拉 GHS 分类；失败只降级，不影响主结果。"""
    url = f"{PUG_VIEW}/data/compound/{cid}/JSON?heading=GHS+Classification"
    try:
        data = _get_json(url, retries=1)
    except Exception as exc:  # noqa: BLE001
        return {"error": f"GHS 拉取失败: {exc}", "source": url}
    out: dict[str, Any] = {
        "source": url,
        "signal_word": None,
        "signal_words": [],
        "pictograms": [],
        "hazard_statements": [],
        "precautionary_codes": [],
        "note": None,
    }
    if not data:
        return out

    items: list[dict] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if node.get("TOCHeading") == "GHS Classification":
                items.extend(node.get("Information", []))
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(data)
    for item in items:
        name = (item.get("Name") or "").strip()
        entries = item.get("Value", {}).get("StringWithMarkup", []) or []
        strings = [s.get("String", "").strip() for s in entries if s.get("String", "").strip()]
        urls = [
            m.get("URL")
            for s in entries
            for m in (s.get("Markup") or [])
            if m.get("URL")
        ]
        if name in ("Signal", "GHS Signal Word", "Signal Word"):
            for value in strings:
                if value not in out["signal_words"]:
                    out["signal_words"].append(value)
            if out["signal_word"] is None and strings:
                out["signal_word"] = strings[0]
        elif name in ("Pictogram(s)", "Pictograms"):
            for value in urls + strings:
                if value not in out["pictograms"]:
                    out["pictograms"].append(value)
        elif name in ("GHS Hazard Statements", "Hazard Statements"):
            out["hazard_statements"].extend(strings)
        elif name in ("Precautionary Statement Codes", "Precautionary Statements"):
            out["precautionary_codes"].extend(strings)
        elif name == "Note":
            out["note"] = strings[0] if strings else out["note"]
    out["hazard_statements"] = sorted(set(out["hazard_statements"]))
    out["precautionary_codes"] = sorted(set(out["precautionary_codes"]))
    return out


def _render(
    mols: list[Chem.Mol],
    fmt: str,
    width: int,
    height: int,
    legend: str = "",
    annotate_stereo: bool = True,
    highlight_smarts: str = "",
    annotate_indices: bool = False,
) -> tuple[bytes, str]:
    fmt = (fmt or "png").lower()
    if fmt not in ("png", "svg"):
        raise ValueError(f"不支持的格式 {fmt!r}，只支持 png / svg")
    for m in mols:
        rdDepictor.Compute2DCoords(m)
    relief = rdMolDraw2D.MolDraw2DSVG(width, height) if fmt == "svg" else rdMolDraw2D.MolDraw2DCairo(width, height)
    opts = relief.drawOptions()
    opts.addStereoAnnotation = annotate_stereo
    # 画上原子编号：让"第 8 号氮"这类指代有唯一所指（canonical rank 已实测恒定）
    opts.addAtomIndices = annotate_indices
    opts.annotationFontScale = 0.75 if annotate_indices else 1.0
    opts.bondLineWidth = 2
    opts.padding = 0.08
    opts.legendFontSize = 18
    hl_atoms: list[int] = []
    hl_bonds: list[int] = []
    if highlight_smarts:
        patt = Chem.MolFromSmarts(highlight_smarts)
        if patt is None:
            raise ValueError(f"无效 SMARTS: {highlight_smarts!r}")
        for m in mols:
            for match in m.GetSubstructMatches(patt):
                hl_atoms.extend(match)
                for bond in m.GetBonds():
                    if bond.GetBeginAtomIdx() in match and bond.GetEndAtomIdx() in match:
                        hl_bonds.append(bond.GetIdx())
    target = mols[0]
    if len(mols) > 1:
        relief.DrawMolecule(target, legend=legend or "")
    else:
        relief.DrawMolecule(
            target,
            legend=legend or "",
            highlightAtoms=hl_atoms or None,
            highlightBonds=hl_bonds or None,
        )
    relief.FinishDrawing()
    text = relief.GetDrawingText()
    return (text.encode("utf-8") if fmt == "svg" else text), fmt


def _render_reaction(
    rxn: Chem.rdChemReactions.ChemicalReaction, width: int, height: int, fmt: str = "png"
) -> tuple[bytes, str]:
    fmt = (fmt or "png").lower()
    for m in list(rxn.GetReactants()) + list(rxn.GetProducts()):
        rdDepictor.Compute2DCoords(m)
    relief = rdMolDraw2D.MolDraw2DSVG(width, height) if fmt == "svg" else rdMolDraw2D.MolDraw2DCairo(width, height)
    opts = relief.drawOptions()
    opts.addStereoAnnotation = True
    opts.padding = 0.08
    relief.DrawReaction(rxn)
    relief.FinishDrawing()
    text = relief.GetDrawingText()
    return (text.encode("utf-8") if fmt == "svg" else text), fmt


# ─────────────────────────────── MCP 工具 ───────────────────────────────


@mcp.tool()
def resolve_name(name: str) -> dict:
    """化合物名称 -> 结构（**强制走 PubChem**，查不到就报错）。

    这是唯一允许把"名字"变成 SMILES 的通道：模型自己背 SMILES 一律视为幻觉。
    先过本地别名表（中文名 / 歧义缩写），换名后再查 PubChem —— 表里不存结构。

    Args:
        name: 化合物名称，如 "aspirin"、"caffeine" 、"(R)-2-butanol" 或 "阿司匹林"。
    """
    target, alias_note = _alias_lookup(name)
    cid, ns = _cid_from(target, "name")
    if cid is None:
        extra = f" 已按本地别名表换成 {target!r} 后仍查不到。" if alias_note else ""
        raise ValueError(f"PubChem 查不到 {name!r}（namespace={ns}）。拒绝猜测结构。{extra}")
    props = _pubchem_props(
        cid, "MolecularFormula,MolecularWeight,ConnectivitySMILES,SMILES,InChIKey,IUPACName"
    )
    return {
        "query": name,
        "resolved_name": target,
        "alias": alias_note,
        "cid": cid,
        "smiles": props.get("SMILES") or props.get("ConnectivitySMILES"),
        "connectivity_smiles": props.get("ConnectivitySMILES"),
        "formula": props.get("MolecularFormula"),
        "mw": props.get("MolecularWeight"),
        "inchi_key": props.get("InChIKey"),
        "iupac_name": props.get("IUPACName"),
        "origin": ORIGIN_PUBCHEM,
        "source": f"PubChem CID {cid} — https://pubchem.ncbi.nlm.nih.gov/compound/{cid}",
    }


@mcp.tool()
def calculate_properties(smiles: str, cross_check: bool = False) -> dict:
    """用 RDKit 计算分子性质 + 结构诊断（分子式/MW/精确质量/LogP/TPSA/HBD/HBA/环/手性）。

    一次给全：描述符、规范 SMILES、立体化学报告、整体手性判定、结构异常
    （形式电荷/自由基/同位素/未定义立体中心）。`cross_check=True` 时再拿 PubChem
    的记录对一遍分子式/MW（多一次网络请求，出报告前建议开）。

    Args:
        smiles: SMILES 字符串（必须是结构，不能是化合物名称）。
        cross_check: 是否与 PubChem 交叉验证。
    """
    mol = _mol(smiles)
    mol_no_h = Chem.RemoveHs(mol)
    mine = _descriptors(mol)
    out: dict[str, Any] = {
        "input_smiles": smiles,
        "canonical_smiles": Chem.MolToSmiles(mol_no_h),
        "valid": True,
        "properties": mine,
        "diagnostics": {
            "formal_charge": Chem.GetFormalCharge(mol_no_h),
            "radical_electrons": sum(a.GetNumRadicalElectrons() for a in mol_no_h.GetAtoms()),
            "isotopes": [
                {"atom": a.GetIdx(), "isotope": a.GetIsotope()}
                for a in mol_no_h.GetAtoms()
                if a.GetIsotope()
            ],
            "aromatic_rings": rdMolDescriptors.CalcNumAromaticRings(mol_no_h),
            "explicit_hydrogens": sum(1 for a in mol.GetAtoms() if a.GetAtomicNum() == 1),
        },
        "stereo": _stereo_report(mol),
        "chirality": _chirality(mol),
        "anomalies": _anomalies(mol),
        "engine": "RDKit " + Chem.rdBase.rdkitVersion,
    }
    if cross_check:
        cid, ns = _cid_from(Chem.MolToSmiles(mol), "smiles")
        if cid is None:
            out["cross_check"] = {
                "pubchem": None,
                "consistent": None,
                "note": f"PubChem 无此结构（namespace={ns}），无法交叉验证。",
            }
        else:
            props = _pubchem_props(cid, "MolecularFormula,MolecularWeight,InChIKey")
            pub_mw = float(props.get("MolecularWeight") or 0) or None
            delta = None if pub_mw is None else round(abs(pub_mw - mine["mw"]), 3)
            out["cross_check"] = {
                "pubchem": {"cid": cid, **props},
                "mw_abs_delta": delta,
                "consistent": (mine["formula"] == props.get("MolecularFormula"))
                and (delta is None or delta <= 0.05),
                "source": f"https://pubchem.ncbi.nlm.nih.gov/compound/{cid}",
            }
    return out


@mcp.tool()
def draw_structure(
    smiles: str = "",
    name: str = "",
    fmt: str = "png",
    width: int = 520,
    height: int = 420,
    annotate_stereo: bool = True,
    highlight_smarts: str = "",
    annotate_indices: bool = False,
) -> list:
    """画 2D 结构式（含立体化学楔形键与 R/S 标注），返回图片 + 落盘路径。

    给 smiles 或 name 之一即可；给 name 时会先走 PubChem 解析（不允许模型自带结构）。
    fmt 支持 png / svg。

    Args:
        smiles: SMILES 字符串。
        name: 化合物名称（会走 PubChem 解析成 SMILES）。
        fmt: png 或 svg。
        width: 像素宽度。
        height: 像素高度。
        annotate_stereo: 是否标注 (R)/(S) 手性。
        highlight_smarts: 可选 SMARTS，高亮匹配到的子结构。
        annotate_indices: 是否在图上印原子编号（说"第 8 号氮"时用，默认关）。
    """
    legend = ""
    source = "用户直接提供 SMILES"
    if not smiles and name:
        info = resolve_name(name)
        smiles = info["smiles"] or ""
        legend = f"{name}  (CID {info['cid']})"
        source = info["source"]
    elif not smiles:
        raise ValueError("必须提供 smiles 或 name 之一。")
    if not legend:
        legend = Chem.MolToSmiles(_mol(smiles))
    mol = _mol(smiles)
    blob, real_fmt = _render(
        [mol], fmt, width, height, legend=legend,
        annotate_stereo=annotate_stereo, highlight_smarts=highlight_smarts,
        annotate_indices=annotate_indices,
    )
    path = _save_blob(legend or smiles, blob, real_fmt)
    payload: list = [
        Image(data=blob, format="png" if real_fmt == "png" else "svg"),
        json.dumps(
            {
                "canonical_smiles": Chem.MolToSmiles(mol),
                "formula": rdMolDescriptors.CalcMolFormula(mol),
                "mw": round(Descriptors.MolWt(mol), 3),
                "format": real_fmt,
                "file": str(path),
                "source": source,
                "stereo": _stereo_report(mol),
            },
            ensure_ascii=False,
            indent=2,
        ),
    ]
    return payload


# ─────────── 结构文件入口：把"画出来 / 导出来"的结构送进来 ───────────

WORKSPACE = Path(
    os.environ.get("CHEM_MCP_WORKSPACE") or SCRIPT_DIR.parent
).resolve()
_MAX_BYTES = 8 * 1024 * 1024
_STRUCT_EXT = {
    ".mol", ".mdl", ".sdf", ".sd", ".mol2", ".pdb", ".inchi", ".smi", ".smiles", ".txt",
}


def _resolve_input_path(path: str) -> Path:
    raw = (path or "").strip().strip('"').strip("'")
    if not raw:
        raise ValueError("必须给 path —— 拒绝继续。")
    p = Path(raw)
    cands = [p] if p.is_absolute() else [WORKSPACE / p, Path.cwd() / p]
    for c in cands:
        if c.is_file():
            return c.resolve()
    raise ValueError(
        f"读不到文件 {raw!r}（已试：{'、'.join(str(c) for c in cands)}）。"
        "工作区相对路径的基准目录是 " + str(WORKSPACE)
    )


def _load_mols(path: Path, limit: int = 12) -> list[Chem.Mol]:
    size = path.stat().st_size
    if size > _MAX_BYTES:
        raise ValueError(f"{path.name} 有 {size} 字节，超过 {_MAX_BYTES} 上限 —— 拒绝解析。")
    ext = path.suffix.lower()
    if ext not in _STRUCT_EXT:
        raise ValueError(
            f"不支持的扩展名 {ext!r}。支持：{', '.join(sorted(_STRUCT_EXT))}"
        )
    mols: list[Chem.Mol] = []
    if ext in (".mol", ".mdl"):
        m = Chem.MolFromMolFile(str(path), removeHs=False, sanitize=True)
        if m is not None:
            mols.append(m)
    elif ext in (".sdf", ".sd"):
        for i, m in enumerate(Chem.SDMolSupplier(str(path), removeHs=False, sanitize=True)):
            if i >= limit:
                break
            if m is not None:
                mols.append(m)
    elif ext == ".mol2":
        m = Chem.MolFromMol2File(str(path), removeHs=False, sanitize=True)
        if m is not None:
            mols.append(m)
    elif ext == ".pdb":
        m = Chem.MolFromPDBFile(str(path), removeHs=False, sanitize=True)
        if m is not None:
            mols.append(m)
    elif ext == ".inchi":
        m = Chem.MolFromInchi(path.read_text(encoding="utf-8", errors="replace").strip())
        if m is not None:
            mols.append(m)
    else:  # .smi / .smiles / .txt —— 每行一条，取空白前第一段
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            m = Chem.MolFromSmiles(line.split()[0])
            if m is not None:
                mols.append(m)
            if len(mols) >= limit:
                break
    if not mols:
        raise ValueError(
            f"{path.name}：按 {ext} 解析不出任何分子 —— 拒绝继续、也不猜结构。"
        )
    for m in mols:
        Chem.AssignStereochemistry(m, cleanIt=True, force=True)
    return mols


def _atom_table(mol: Chem.Mol) -> dict[str, Any]:
    centers = {
        a: t
        for a, t in Chem.FindMolChiralCenters(
            mol, includeUnassigned=True, useLegacyImplementation=False
        )
    }
    notable = []
    for a in mol.GetAtoms():
        notes = []
        if a.GetFormalCharge():
            notes.append(f"charge={a.GetFormalCharge():+d}")
        if a.GetIsAromatic():
            notes.append("aromatic")
        if a.GetIsotope():
            notes.append(f"isotope={a.GetIsotope()}")
        if a.GetIdx() in centers:
            notes.append(f"stereo={centers[a.GetIdx()]}")
        if a.GetTotalNumHs():
            notes.append(f"H{a.GetTotalNumHs()}")
        if notes:
            notable.append(
                {"index": a.GetIdx(), "symbol": a.GetSymbol(), "notes": ",".join(notes)}
            )
    return {
        "atoms": [f"{a.GetIdx()}:{a.GetSymbol()}" for a in mol.GetAtoms()],
        "notable": notable,
    }


@mcp.tool()
def parse_structure(
    source: str,
    fmt: str = "png",
    width: int = 560,
    height: int = 440,
    annotate_indices: bool = True,
) -> list:
    """结构入口（文件或文本二选一，自动识别）：返回规范 SMILES、物性、原子编号表与结构图。

    "难以用语言描述"的分子走这里：
    - 给**文件路径**（.mol/.mdl/.sdf/.sd/.mol2/.pdb/.inchi/.smi/.smiles/.txt）—— 带结构扩展名的字符串当路径；
    - 或直接**粘文本**（SMILES / molblock V2000、V3000 / InChI）—— 其余情况当文本。
    返回的原子编号与图上印的编号一致，可以直接说"第 8 号氮"。解析不出就报错，不猜结构。

    Args:
        source: 文件路径，或结构文本（SMILES / molblock / InChI）。
        fmt: png 或 svg。
        width: 像素宽度。
        height: 像素高度。
        annotate_indices: 是否在图上印原子编号（默认开）。
    """
    if _looks_like_path(source):
        p = _resolve_input_path(source)
        mols = _load_mols(p)
        mol = mols[0]
        blob, real_fmt = _render(
            [mol], fmt, width, height, legend=p.name,
            annotate_stereo=True, annotate_indices=annotate_indices,
        )
        img = _save_blob(p.stem, blob, real_fmt)
        meta: dict[str, Any] = {
            "file": str(p),
            "input_format": p.suffix.lower().lstrip(".") or None,
            "records": len(mols),
            "all_canonical_smiles": (
                [Chem.MolToSmiles(m) for m in mols] if len(mols) > 1 else None
            ),
            "source": f"用户提供的结构文件 {p.name}",
        }
    else:
        mol, kind = _mol_from_text(source)
        Chem.AssignStereochemistry(mol, cleanIt=True, force=True)
        if kind == "molblock":
            head = (source or "").strip().splitlines()[0].strip()
            legend = head or Chem.MolToSmiles(mol)
        else:
            legend = Chem.MolToSmiles(mol)
        blob, real_fmt = _render(
            [mol], fmt, width, height, legend=legend,
            annotate_stereo=True, annotate_indices=annotate_indices,
        )
        img = _save_blob(f"pasted_{kind}", blob, real_fmt)
        meta = {
            "file": None,
            "input_format": kind,
            "records": 1,
            "all_canonical_smiles": None,
            "source": f"用户粘贴的结构文本（{kind}）",
        }

    payload: list = [
        Image(data=blob, format="png" if real_fmt == "png" else "svg"),
        json.dumps(
            {
                **meta,
                "canonical_smiles": Chem.MolToSmiles(mol),
                "properties": _descriptors(mol),
                "stereo": _stereo_report(mol),
                "atom_table": _atom_table(mol),
                "format": real_fmt,
                "image": str(img),
            },
            ensure_ascii=False,
            indent=2,
        ),
    ]
    return payload


# ─────────── 结构文本入口：画板里画完的 molblock、粘来的 InChI ───────────

_TEXT_MAX_CHARS = 200_000


def _mol_from_text(text: str) -> tuple[Chem.Mol, str]:
    """从一段文本解析分子 → (mol, 判定出的格式)。识别不出就报错，绝不猜。"""
    raw = (text or "").strip()
    if not raw:
        raise ValueError("结构文本为空 —— 拒绝继续。")
    if len(raw) > _TEXT_MAX_CHARS:
        raise ValueError(
            f"结构文本 {len(raw)} 字符，超过上限 {_TEXT_MAX_CHARS} —— 拒绝解析。"
        )
    if raw.startswith("InChI="):
        m = Chem.MolFromInchi(raw.split()[0], sanitize=True, removeHs=False)
        if m is None or m.GetNumAtoms() == 0:
            raise ValueError("文本以 InChI= 开头，但 RDKit 解析不出分子 —— 拒绝继续、不猜结构。")
        return m, "InChI"
    if "V2000" in raw or "V3000" in raw or "M  END" in raw:
        # molblock 的前三行是 标题/程序/注释，第 4 行才是计数行。
        # 直接用 strip 过的文本会把空标题行吃掉、整块错位一行，这里按计数行反推起点。
        lines = (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
        ci = next(
            (i for i, ln in enumerate(lines) if "V2000" in ln or "V3000" in ln), None
        )
        block = "\n".join(lines[max(0, ci - 3):]) if ci is not None else raw
        m = Chem.MolFromMolBlock(block, sanitize=True, removeHs=False)
        if m is None or m.GetNumAtoms() == 0:
            raise ValueError("文本看着像 molblock，但 RDKit 解析不出分子 —— 拒绝继续、不猜结构。")
        return m, "molblock"
    first = raw.split()[0] if raw.split() else raw
    m = Chem.MolFromSmiles(first)
    if m is None or m.GetNumAtoms() == 0:
        raise ValueError(
            "既不是 InChI、也不像 molblock，当 SMILES 也解析不了 —— 拒绝继续、不猜结构。"
            "如果给的是化合物名称，请先用 resolve_name 走 PubChem 解析。"
        )
    return m, "SMILES"


def _looks_like_path(s: str) -> bool:
    """带结构文件扩展名的单行字符串当路径，否则当粘贴的文本。"""
    if not s or "\n" in s or "\r" in s or len(s) > 260:
        return False
    return Path(s).suffix.lower() in _STRUCT_EXT


@mcp.tool()
def draw_reaction(reaction_smarts: str, fmt: str = "png", width: int = 900, height: int = 320) -> list:
    """画反应式（RDKit Reaction SMARTS）。

    Args:
        reaction_smarts: 如 "CC(=O)O.CCN>>CC(=O)NCC"。
        fmt: png 或 svg。
        width: 像素宽度。
        height: 像素高度。
    """
    rxn = AllChem.ReactionFromSmarts(reaction_smarts)
    if rxn is None:
        raise ValueError(f"无效 reaction SMARTS: {reaction_smarts!r}")
    blob, real_fmt = _render_reaction(rxn, width, height, fmt)
    path = _save_blob("reaction", blob, real_fmt)
    return [
        Image(data=blob, format="png" if real_fmt == "png" else "svg"),
        json.dumps(
            {
                "reaction_smarts": reaction_smarts,
                "n_reactants": rxn.GetNumReactantTemplates(),
                "n_products": rxn.GetNumProductTemplates(),
                "format": real_fmt,
                "file": str(path),
            },
            ensure_ascii=False,
            indent=2,
        ),
    ]


# ------------------------------------------------------------------ 概览

_OV_SKIP = {
    "Depositor-Supplied Synonyms", "Removed Synonyms", "MeSH Entry Terms",
    "Synonyms", "Chemical Vendors", "Related Records", "Spectral Information",
    "Food Additives and Ingredients", "Identification",
    "SpringerMaterials Properties", "Patents", "Literature",
    "Biological Test Results", "Interactions and Pathways",
    "Create Date", "Modify Date", "Classification",
}

# (显示名, 可能的 PubChem 章节标题)
_OV_EXPERIMENTAL = [
    ("物理描述", ("Physical Description",)),
    ("颜色/形态", ("Color/Form",)),
    ("气味", ("Odor",)),
    ("熔点", ("Melting Point",)),
    ("沸点", ("Boiling Point",)),
    ("闪点", ("Flash Point",)),
    ("密度", ("Density",)),
    ("蒸气压", ("Vapor Pressure",)),
    ("溶解度", ("Solubility",)),
    ("实测 LogP", ("LogP",)),
    ("pKa / 解离常数", ("Dissociation Constants",)),
    ("稳定性", ("Stability/Shelf Life",)),
    ("分解", ("Decomposition",)),
    ("其他实验性质", ("Other Experimental Properties",)),
]

_OV_TOX = [
    ("LD50 / 致死剂量", ("Lethal Dose", "Toxicity Data and Values")),
    ("急性效应", ("Acute Effects",)),
    ("毒性摘要", ("Toxicity", "Toxicity Summary", "Non-Human Toxicity Values")),
    ("IARC 致癌分类", ("International Agency for Research on Cancer (IARC) Classification",)),
]

_OV_USES = [
    ("用途分类", ("Use Classification", "Uses")),
    ("治疗用途", ("Therapeutic Uses", "Drug Indication", "Drug Classes")),
    ("作用机制", ("Mechanism of Action",)),
    ("生产方法", ("Methods of Manufacturing", "General Manufacturing Information")),
    ("杂质/制剂", ("Impurities", "Formulations/Preparations")),
    ("药代（吸收分布）", ("Absorption, Distribution and Excretion",)),
    ("半衰期", ("Biological Half-Life",)),
    ("蛋白结合", ("Protein Binding",)),
]


def _pug_index(cid: int) -> dict[str, list[str]]:
    """把 PubChem pug_view 记录压成 {章节标题: [值, ...]}（跳过同义词/供应商/图谱等噪声）。"""
    data = _get_json(f"{PUG_VIEW}/data/compound/{cid}/JSON", timeout=45.0, retries=2)
    if not data:
        raise RuntimeError(f"PubChem 未返回 CID {cid} 的视图记录")
    idx: dict[str, list[str]] = {}

    def kids(sec: dict) -> list[dict]:
        v = sec.get("Section")
        if isinstance(v, dict):
            return [v]
        return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []

    def value_of(info: dict) -> Optional[str]:
        v = info.get("Value") or {}
        name = info.get("Name")
        sw = v.get("StringWithMarkup")
        if sw:
            parts = [str(s.get("String", "")).strip() for s in sw if s.get("String")]
            s = " / ".join([p for p in parts if p])
        elif v.get("Number") is not None:
            s = f"{v['Number']} {str(v.get('Unit') or '').strip()}".strip()
        elif v.get("String"):
            s = str(v["String"]).strip()
        elif v.get("Boolean") is not None:
            s = str(v["Boolean"])
        elif v.get("DateISO8601"):
            s = str(v["DateISO8601"])
        elif v.get("ExternalTableName"):
            return "__EXTERNAL__"
        else:
            return None
        if not s:
            return None
        if name and not s.startswith(str(name)):
            s = f"{name}: {s}"
        return " ".join(s.split())[:220]

    def walk(sec: dict) -> None:
        h = sec.get("TOCHeading")
        if not h or h in _OV_SKIP:
            return
        bucket = idx.setdefault(h, [])
        for info in sec.get("Information") or []:
            s = value_of(info)
            if s and s not in bucket and len(bucket) < 12:
                bucket.append(s)
        for c in kids(sec):
            walk(c)

    root = data.get("Record", {}).get("Section")
    for sec in (root if isinstance(root, list) else [root]):
        if isinstance(sec, dict):
            walk(sec)
    return idx


def _ov_zh_name(texts: list[str]) -> Optional[str]:
    """在本地中文别名表里反查（只认精确英文名/同义词命中，不猜）。"""
    rev = {v.lower(): k for k, v in ZH_ALIASES.items()}
    for t in texts:
        hit = rev.get(str(t).strip().lower())
        if hit:
            return hit
    return None


@mcp.tool()
def compound_overview(
    identifier: str,
    id_type: str = "auto",
    top_synonyms: int = 8,
    width: int = 560,
    height: int = 440,
) -> list:
    """一张「化合物档案」概览：身份 / 计算描述符 / 实验物性 / 安全 / 毒性 / 用途 / 数据缺口。

    对标 ChemicalBook 等信息站的信息密度，但每条都带口径与来源；查不到的项
    明确写「无数据」，绝不用 0 或推测填充。

    Args:
        identifier: CID、名称、CAS 号（CAS 走 PubChem 同义词）。
        id_type: auto | cid | name | formula | smiles | inchikey。
        top_synonyms: 同义词最多列几条。
        width / height: 结构图像素。
    """
    cid, ns = _cid_from(identifier, id_type)
    note = ""
    if cid is None and id_type in ("auto", "name"):
        resolved, hit = _alias_lookup(identifier)
        if hit:
            cid, ns = _cid_from(resolved, "name")
            note = f"（别名表：{identifier} → {resolved}）"
    if cid is None:
        raise ValueError(f"PubChem 查不到 {identifier!r}（namespace={ns}）。拒绝编造档案。")

    try:
        props = _pubchem_props(
            cid,
            "Title,MolecularFormula,MolecularWeight,MonoisotopicMass,ExactMass,"
            "ConnectivitySMILES,SMILES,InChIKey,IUPACName,XLogP,TPSA,"
            "HBondDonorCount,HBondAcceptorCount,RotatableBondCount,HeavyAtomCount,"
            "Charge,Complexity,IsotopeAtomCount,DefinedAtomStereoCount,"
            "UndefinedAtomStereoCount,DefinedBondStereoCount,"
            "UndefinedBondStereoCount,CovalentUnitCount",
        )
    except Exception:  # noqa: BLE001 - 某些字段个别 CID 不支持，降级到核心字段
        props = _pubchem_props(
            cid,
            "MolecularFormula,MolecularWeight,ConnectivitySMILES,SMILES,InChIKey,"
            "IUPACName,XLogP,TPSA,HBondDonorCount,HBondAcceptorCount,RotatableBondCount",
        )

    idx = _pug_index(cid)
    ghs = _ghs(cid)

    syn: list[str] = []
    syn_data = _get_json(f"{PUG}/compound/cid/{cid}/synonyms/JSON", retries=1) or {}
    for info in syn_data.get("InformationList", {}).get("Information", []):
        syn.extend(info.get("Synonym") or [])
    syn = list(dict.fromkeys(syn))[: max(1, top_synonyms)]

    smiles = props.get("SMILES") or props.get("ConnectivitySMILES") or ""
    title = props.get("Title") or identifier
    desc: dict[str, Any] = {}
    img: Optional[Path] = None
    blob = b""
    try:
        mol = Chem.MolFromSmiles(smiles) if smiles else None
        if mol is not None:
            desc = _descriptors(mol)
            blob, real_fmt = _render([mol], "png", width, height, legend=f"CID {cid}")
            img = _save_blob(f"overview_CID_{cid}", blob, real_fmt)
    except Exception as exc:  # noqa: BLE001
        desc = {"error": str(exc)}

    def cell(vals: list[str], empty: str = "**无数据**") -> str:
        if not vals:
            return empty
        out = []
        for v in vals:
            out.append("_PubChem 外部表格_" if v == "__EXTERNAL__" else v.replace("|", "\\|"))
        return "<br>".join(out)

    def pick(*names: str) -> list[str]:
        for n in names:
            v = idx.get(n)
            if v:
                return v
        return []

    L: list[str] = []
    L.append(f"# {title} — 化合物档案（PubChem CID {cid}）{note}")
    L.append("")
    L.append(f"来源 {PUG}/compound/cid/{cid} ｜ 结构图 RDKit ｜ "
             "「无数据」= PubChem 该记录确实没有，不是 0")
    L.append("")

    L.append("## 1 身份")
    L.append("| 项 | 值 |")
    L.append("| --- | --- |")
    zh = _ov_zh_name([str(title)] + syn)
    L.append(f"| 中文名 | {zh or '—(本地别名表未收录)'} |")
    L.append(f"| 记录名 | {str(title).replace('|', chr(92) + '|')} |")
    L.append(f"| IUPAC 名 | {props.get('IUPACName', '—')} |")
    L.append(f"| CAS | {cell(pick('CAS'))[:80]} |")
    L.append(f"| 分子式 | {props.get('MolecularFormula', '—')} |")
    L.append(f"| 分子量 | {props.get('MolecularWeight', '—')} |")
    L.append(f"| 精确质量 | {props.get('ExactMass') or props.get('MonoisotopicMass') or '无数据'} |")
    L.append(f"| InChI | {cell(pick('InChI'))[:120]} |")
    L.append(f"| InChIKey | {props.get('InChIKey', '—')} |")
    L.append(f"| SMILES | {props.get('SMILES') or props.get('ConnectivitySMILES') or '—'} |")
    ids = []
    for k in ("UNII", "ChEBI ID", "ChEMBL ID", "KEGG ID", "HMDB ID",
              "DrugBank ID", "European Community (EC) Number", "DSSTox Substance ID"):
        v = pick(k)
        if v:
            ids.append(f"{k}={v[0]}")
    L.append(f"| 其他标识 | {('; '.join(ids)).replace('|', chr(92) + '|') or '无数据'} |")
    L.append(f"| 同义词(前{len(syn)}) | {('; '.join(syn)).replace('|', chr(92) + '|') if syn else '无数据'} |")
    L.append("")

    L.append("## 2 计算描述符（两套模型并列，口径不同不是错误）")
    L.append("| 指标 | PubChem | RDKit | 说明 |")
    L.append("| --- | --- | --- | --- |")
    L.append(f"| 亲脂性 | XLogP={props.get('XLogP', '—')} | logP={desc.get('logp', '—')} | 两套原子加和模型，差异 0.2–0.8 属正常 |")
    L.append(f"| TPSA / Å² | {props.get('TPSA', '—')} | {desc.get('tpsa', '—')} | 极性表面积，<90 易穿膜 |")
    L.append(f"| 氢键给体 HBD | {props.get('HBondDonorCount', '—')} | {desc.get('hbd', '—')} | Lipinski ≤5 |")
    L.append(f"| 氢键受体 HBA | {props.get('HBondAcceptorCount', '—')} | {desc.get('hba', '—')} | Lipinski ≤10；定义口径有差 |")
    L.append(f"| 可旋转键 | {props.get('RotatableBondCount', '—')} | {desc.get('rotatable_bonds', '—')} | Veber ≤10 |")
    L.append(f"| 重原子数 | {props.get('HeavyAtomCount', '—')} | {desc.get('heavy_atoms', '—')} | — |")
    L.append(f"| 形式电荷 | {props.get('Charge', '—')} | {desc.get('formal_charge', '—')} | — |")
    L.append(f"| 复杂度 | {props.get('Complexity', '—')} | — | PubChem 经验指标 |")
    L.append(f"| 环 / 芳香环 | — | {desc.get('rings', '—')} / {desc.get('aromatic_rings', '—')} | RDKit |")
    L.append(f"| 立体中心 | {props.get('DefinedAtomStereoCount', '—')} 已定 / {props.get('UndefinedAtomStereoCount', '—')} 未定 | {desc.get('stereocenters', '—')} | 已定=有楔形；未定=标了但没定构型 |")
    L.append(f"| 是否手性 | — | {desc.get('is_chiral', '—')} | 见 calculate_properties 的对映体判据 |")
    L.append("")

    L.append("## 3 实验物性（PubChem 实测/文献值）")
    L.append("| 项 | 值 |")
    L.append("| --- | --- |")
    have = 0
    for label, keys in _OV_EXPERIMENTAL:
        vals = pick(*keys)
        if vals:
            have += 1
        L.append(f"| {label} | {cell(vals, '**无数据（该记录未收录）**')[:400]} |")
    L.append("")

    L.append("## 4 安全与法规（GHS）")
    L.append("| 项 | 值 |")
    L.append("| --- | --- |")
    L.append(f"| 信号词 | {cell([ghs.get('signal_word')] if ghs.get('signal_word') else [])} |")
    pics = [p.rsplit('/', 1)[-1].replace('.svg', '') for p in (ghs.get('pictograms') or [])]
    L.append(f"| 象形图 | {', '.join(pics) if pics else '无数据'} |")
    hs = ghs.get("hazard_statements") or []
    L.append(f"| H 码（{len(hs)} 条） | {('<br>'.join(h.replace('|', chr(92) + '|') for h in hs[:12])) if hs else '无数据'} |")
    ps = ghs.get("precautionary_codes") or []
    L.append(f"| P 码 | {('<br>'.join(str(p)[:160] for p in ps[:3])) if ps else '无数据'} |")
    if ghs.get("note"):
        L.append(f"| 备注 | {str(ghs['note'])[:200]} |")
    if not (ghs.get("signal_word") or hs):
        L.append("| 说明 | **PubChem 未收录该记录的 GHS 分类，绝不等于无害**"
                 "（ChemicalBook 一类站点会额外聚合 HSDB/厂商 SDS，本工具不抓那些源） |")
    L.append("")

    L.append("## 5 毒性与生态")
    L.append("| 项 | 值 |")
    L.append("| --- | --- |")
    for label, keys in _OV_TOX:
        L.append(f"| {label} | {cell(pick(*keys), '**无数据（该记录未收录）**')[:400]} |")
    L.append("| 生态毒性 | 见上面「H 码」中的 H4xx 系列（水生环境） |")
    L.append("")

    L.append("## 6 用途与生产")
    L.append("| 项 | 值 |")
    L.append("| --- | --- |")
    for label, keys in _OV_USES:
        L.append(f"| {label} | {cell(pick(*keys), '**无数据（该记录未收录）**')[:400]} |")
    L.append("")

    total = len(_OV_EXPERIMENTAL)
    L.append("## 7 数据完整度与缺口")
    L.append(f"- 实验物性：**{have}/{total}** 项在该 PubChem 记录里有数据。")
    L.append(f"- 计算描述符：齐全（PubChem + RDKit 双份）。")
    L.append(f"- 安全：{'有' if ghs.get('signal_word') or hs else '**该记录无 GHS**'}。")
    L.append("")
    L.append("| 缺口 | 原因 |")
    L.append("| --- | --- |")
    L.append("| 价格 / 供应商 / MSDS 提供商 | 商业采购与厂商数据，不在本工具数据源内 |")
    L.append("| 上下游产品 | 需反应数据（路线图中的 M5 反应层，ORD/RetroRules） |")
    L.append("| 海关编码 HS / RTECS / WGK | PubChem 多数记录无此字段 |")
    L.append("| 中文同义词全集 | 少数 PubChem 记录自带中文同义词；余下靠本地别名表（约 75 条），未收录中文名一律拒答而不是猜 |")
    L.append("| pKa / LD50 有时为外部表格 | PubChem 把部分记录存成可交互表格，JSON 只给表名 |")
    L.append("")

    report = "\n".join(L)
    payload = {
        "cid": cid,
        "title": title,
        "matched_namespace": ns,
        "report": report,
        "completeness": {"experimental_fields": f"{have}/{total}"},
        "image": str(img) if img else None,
        "source": f"{PUG}/compound/cid/{cid}",
    }
    if not blob:
        return [json.dumps(payload, ensure_ascii=False, indent=2)]
    return [
        Image(data=blob, format="png"),
        json.dumps(payload, ensure_ascii=False, indent=2),
    ]


# ══════════════════════ ChEMBL（生物活性 / 靶点 / 适应症） ══════════════════════

CHEMBL_API = os.environ.get("CHEM_MCP_CHEMBL_API", "https://www.ebi.ac.uk/chembl/api/data")

_ACTIVITY_TYPES = ("IC50", "Ki", "Kd", "EC50", "AC50", "Potency", "ED50", "ID50", "MIC")
# ChEMBL 的 only= 是"投影字段"，一次要太多字段服务端会 500 / 超时 —— 所以分两档，
# 完整档失败自动退回安全档（少一个 document_year），再不行就不带 only。
_ACTIVITY_ONLY = ",".join([
    "target_chembl_id", "target_pref_name", "target_organism",
    "standard_type", "standard_relation", "standard_value", "standard_units",
    "pchembl_value", "assay_chembl_id", "document_chembl_id", "document_year",
])
_ACTIVITY_ONLY_SAFE = ",".join([
    "target_chembl_id", "target_pref_name", "target_organism",
    "standard_type", "standard_relation", "standard_value", "standard_units",
    "pchembl_value", "assay_chembl_id", "document_chembl_id",
])


def _ch_get(path: str, params: Optional[dict[str, str]] = None) -> dict[str, Any]:
    url = f"{CHEMBL_API}/{path.lstrip('/')}"
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    # ChEMBL 从国内访问单请求常要 20–40s，超时给足，否则会被误判成"没数据"
    data = _get_json(url, timeout=90.0, retries=3)
    if data is None:
        raise RuntimeError(f"ChEMBL 接口无响应：{url}")
    return data


def _ch_resolve(identifier: str) -> tuple[dict[str, Any], str]:
    """名称 / ChEMBL ID → molecule 记录。"""
    ident = identifier.strip()
    if re.fullmatch(r"(?i)chembl\d+", ident):
        return _ch_get(f"molecule/{ident.upper()}.json"), "ChEMBL ID"

    name, alias = _alias_lookup(ident)
    note = "名字检索"
    for q in (name, ident):
        res = _ch_get("molecule/search.json", {"q": q, "limit": "3"})
        mols = res.get("molecules") or []
        # 优先精确 pref_name 命中
        for m in mols:
            if (m.get("pref_name") or "").upper() == str(q).upper():
                return m, note
        if mols:
            return mols[0], note
    raise ValueError(
        f"ChEMBL 查不到 {identifier!r} —— ChEMBL 只收录药物/类药分子，"
        "试剂、无机物、普通化工原料通常没有记录（这类请用 PubChem）"
    )


_ACT_CACHE: dict[str, list[dict[str, Any]]] = {}


def _ch_activities(mol_chembl_id: str, limit: int = 200) -> list[dict[str, Any]]:
    """取活性记录。ChEMBL 这个接口慢且会限流，进程内缓存一份，重复查询不再打网络。"""
    cached = _ACT_CACHE.get(mol_chembl_id)
    if cached is not None:
        return cached
    acts: list[dict[str, Any]] = []
    for fields in (_ACTIVITY_ONLY, _ACTIVITY_ONLY_SAFE):
        try:
            data = _ch_get("activity.json", {
                "molecule_chembl_id": mol_chembl_id,
                "limit": str(limit),
                "only": fields,
            })
            acts = data.get("activities") or []
            break
        except Exception:
            continue
    if not acts:
        try:
            data = _ch_get("activity.json", {"molecule_chembl_id": mol_chembl_id, "limit": "150"})
            acts = data.get("activities") or []
        except Exception:
            acts = []
    _ACT_CACHE[mol_chembl_id] = acts
    return acts


# ---- ChEMBL 靶点类型缓存：把"真靶点"与细胞系/组织/非蛋白目标区分开 ----
_TARGET_CACHE: dict[str, dict[str, Any]] = {}
_PROTEIN_TARGET_TYPES = {
    "SINGLE PROTEIN",
    "PROTEIN COMPLEX",
    "PROTEIN FAMILY",
    "NUCLEIC-ACID",
    "MACROMOLECULE",
}


def _ch_target(tid: str) -> dict[str, Any]:
    """取 ChEMBL 靶点档案（带缓存）。失败返回空字典，不阻断主流程。"""
    hit = _TARGET_CACHE.get(tid)
    if hit is not None:
        return hit
    data: dict[str, Any] = {}
    try:
        got = _ch_get(f"target/{tid}.json")
        if isinstance(got, dict):
            if isinstance(got.get("targets"), list):      # 个别端点会包一层
                data = got["targets"][0] if got["targets"] else {}
            else:
                data = got
    except Exception:
        data = {}
    _TARGET_CACHE[tid] = data
    return data


# 明显不是"分子靶点"的名字：非蛋白目标、常见细胞系。先筛掉能少查几次靶点档案。
_NON_TARGET_RE = re.compile(
    r"NON-PROTEIN|^COLO|^K562$|^HELA$|^MCF-?7$|^A549$|^PC-3$|^HCT-?116$|^SW-?480$|"
    r"^JURKAT$|^THP-?1$|^U-?2OS$|^HepG2$|^CHO$|^NIH/3T3$|^RAW ?264",
    re.IGNORECASE,
)
_IND_CACHE: dict[str, list[tuple[str, str]]] = {}


def _ch_indications(mol_chembl_id: str) -> list[tuple[str, str]]:
    """适应症（MeSH 名, 该适应症最高阶段），带缓存。"""
    cached = _IND_CACHE.get(mol_chembl_id)
    if cached is not None:
        return cached
    out: list[tuple[str, str]] = []
    try:
        ind = _ch_get("drug_indication.json", {"molecule_chembl_id": mol_chembl_id, "limit": "20"})
        for d in ind.get("drug_indications") or []:
            out.append((d.get("mesh_heading") or "—", str(d.get("max_phase_for_ind") or "—")))
    except Exception:
        out = []
    _IND_CACHE[mol_chembl_id] = out
    return out


def chembl_profile(identifier: str, max_targets: int = 10) -> str:
    """ChEMBL 药物档案（Markdown）：身份 / 结构 / 理化 / 靶点分布 / 适应症 / 出处。

    Args:
        identifier: 药物名（可中文，会走别名表+机器翻译）或 ChEMBL ID（如 CHEMBL941）。
        max_targets: 靶点分布最多列几条。
    """
    mol, how = _ch_resolve(identifier)
    chid = mol.get("molecule_chembl_id")
    struct = mol.get("molecule_structures") or {}
    props = mol.get("molecule_properties") or {}
    syns = list(dict.fromkeys(
        s.get("molecule_synonym") for s in (mol.get("molecule_synonyms") or [])
        if s.get("molecule_synonym")
    ))

    import concurrent.futures as _cf

    # 活性与适应症互不依赖，并行取（ChEMBL 单请求 20–40s，串行会翻倍）
    with _cf.ThreadPoolExecutor(max_workers=2) as pool:
        f_act = pool.submit(_ch_activities, chid)
        f_ind = pool.submit(_ch_indications, chid)
        acts = f_act.result()
        inds = f_ind.result()

    agg: dict[str, list[Any]] = {}          # target_chembl_id -> [次数, 名字]
    for a in acts:
        tid = a.get("target_chembl_id")
        if not tid:
            continue
        slot = agg.setdefault(tid, [0, a.get("target_pref_name") or tid])
        slot[0] += 1
    # 先按名字筛掉细胞系/非蛋白目标，再按次数取候选，最后查档案确认 target_type。
    cand = [
        (tid, v) for tid, v in sorted(agg.items(), key=lambda kv: -kv[1][0])
        if not _NON_TARGET_RE.search(str(v[1] or ""))
    ][: max(1, int(max_targets)) * 2]

    types: dict[str, dict[str, Any]] = {}
    if cand:
        with _cf.ThreadPoolExecutor(max_workers=8) as pool:
            futs = {pool.submit(_ch_target, tid): tid for tid, _ in cand}
            for f, tid in futs.items():
                try:
                    types[tid] = f.result()
                except Exception:
                    pass
    unverified = sum(1 for tid, _ in cand if tid not in types)

    top_targets: list[tuple[str, str, int]] = []
    for tid, (n, name) in cand:
        ttype = ((types.get(tid) or {}).get("target_type") or "").upper()
        if ttype and ttype not in _PROTEIN_TARGET_TYPES:
            continue
        if not ttype and unverified:
            continue
        top_targets.append((str(name), ttype or "—", int(n)))
        if len(top_targets) >= max(1, int(max_targets)):
            break

    L: list[str] = []
    L.append(f"# {mol.get('pref_name') or chid} — ChEMBL 药物档案（{chid}）")
    L.append("")
    L.append(f"来源 https://www.ebi.ac.uk/chembl/compound_report_card/{chid}/ ｜ 解析方式：{how} ｜ "
             "ChEMBL 数据 CC BY-SA 3.0 ｜「无数据」= 该记录确实没有")
    L.append("")
    L.append("## 1 身份")
    L.append("| 项 | 值 |")
    L.append("| --- | --- |")
    L.append(f"| ChEMBL ID | {chid} |")
    L.append(f"| 首选名 | {mol.get('pref_name') or '—'} |")
    L.append(f"| 类型 | {mol.get('molecule_type') or '—'} |")
    L.append(f"| 最高研发阶段 | {_phase(mol.get('max_phase'))} |")
    L.append(f"| 首次批准 | {mol.get('first_approval') or '—'} |")
    L.append(f"| 撤市 | {'是' if mol.get('withdrawn_flag') else '否'} |")
    L.append(f"| 天然产物 | {'是' if mol.get('natural_product') else '否'} ｜ 孤儿药 {'是' if mol.get('orphan') else '否'} ｜ "
             f"黑框警告 {'是' if mol.get('black_box_warning') else '否'} |")
    atc = mol.get("atc_classifications") or []
    if atc:
        L.append(f"| ATC 分类 | {', '.join(str(a) for a in atc[:6])} |")
    if syns:
        L.append(f"| 同义词（节选） | {', '.join(syns[:8])} |")
    L.append("")

    L.append("## 2 结构与理化（ChEMBL 计算值）")
    L.append("| 项 | 值 |")
    L.append("| --- | --- |")
    L.append(f"| 规范 SMILES | `{struct.get('canonical_smiles') or '—'}` |")
    L.append(f"| InChIKey | {struct.get('standard_inchi_key') or '—'} |")
    L.append(f"| 分子式 | {props.get('full_molformula') or '—'} |")
    L.append(f"| 分子量 | {props.get('full_mwt') or props.get('mw_freebase') or '—'} |")
    L.append(f"| ALogP | {props.get('alogp') or '—'} |")
    L.append(f"| PSA / Å² | {props.get('psa') or '—'} |")
    L.append(f"| HBD / HBA | {props.get('hbd', '—')} / {props.get('hba', '—')} |")
    L.append(f"| 可旋转键 / 芳环 | {props.get('rtb', '—')} / {props.get('aromatic_rings', '—')} |")
    L.append(f"| QED 类药性 | {props.get('qed_weighted') or '—'} |")
    L.append(f"| Lipinski 违反数 | {props.get('num_ro5_violations', '—')} |")
    L.append("")

    L.append(f"## 3 靶点分布（基于 {len(acts)} 条活性记录聚合；已剔除细胞系/组织类“靶点”）")
    if top_targets:
        L.append("| 靶点 | 类型 | 记录数 |")
        L.append("| --- | --- | --- |")
        for t, tt, n in top_targets:
            L.append(f"| {t} | {tt} | {n} |")
    else:
        L.append("**无数据**（该分子在 ChEMBL 没有带蛋白靶点的活性记录）")
    L.append("")

    L.append("## 4 适应症（ChEMBL drug_indication）")
    if inds:
        L.append("| 适应症（MeSH） | 该适应症最高阶段 |")
        L.append("| --- | --- |")
        for h, ph in inds[:12]:
            L.append(f"| {h} | {ph} |")
    else:
        L.append("**无数据**")
    L.append("")

    L.append("## 5 说明")
    L.append("- 阶段 `4.0` = 已批准上市；`0` = 临床前；`None` = 无记录。")
    L.append("- 活性数据是**文献实测**，单位与条件各异，跨来源比较要谨慎；逐条看请用 `chembl_activities`。")
    L.append("- ChEMBL 不收录试剂/无机物；这类化合物查 PubChem（`compound_overview`）。")
    L.append("")
    return "\n".join(L)


def _phase(v: Any) -> str:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return "—"
    if f >= 4:
        return f"{f:g}（已批准上市）"
    if f <= 0:
        return f"{f:g}（临床前）"
    return f"{f:g}（临床阶段）"


def chembl_activities(identifier: str, activity_type: str = "", min_pchembl: float = 0.0,
                      limit: int = 20) -> str:
    """ChEMBL 活性数据表：靶点 / 类型 / 关系 / 数值 / 单位 / pChEMBL / 文献。

    Args:
        identifier: 药物名（可中文）或 ChEMBL ID。
        activity_type: 只看某类，如 "IC50"、"Ki"；留空 = 常见类型全部。
        min_pchembl: 只保留 pChEMBL >= 该值（效力下限；6 ≈ 1 µM，7 ≈ 100 nM）。
        limit: 最多返回多少条（按 pChEMBL 从高到低）。
    """
    mol, how = _ch_resolve(identifier)
    chid = mol.get("molecule_chembl_id")
    acts = _ch_activities(chid)

    want = activity_type.strip().upper()
    rows: list[dict[str, Any]] = []
    for a in acts:
        t = (a.get("standard_type") or "").upper()
        if want and t != want:
            continue
        if not want and t not in _ACTIVITY_TYPES:
            continue
        try:
            p = float(a.get("pchembl_value"))
        except (TypeError, ValueError):
            continue
        if p < float(min_pchembl):
            continue
        rows.append(a)

    # 同一 (靶点, 类型) 只留最强的几条，避免同一实验重复铺满
    rows.sort(key=lambda a: -float(a.get("pchembl_value") or 0))
    seen: dict[tuple[str, str], int] = {}
    picked: list[dict[str, Any]] = []
    for a in rows:
        k = (a.get("target_pref_name") or "?", (a.get("standard_type") or "?").upper())
        if seen.get(k, 0) >= 2:
            continue
        seen[k] = seen.get(k, 0) + 1
        picked.append(a)
        if len(picked) >= max(1, int(limit)):
            break

    L: list[str] = []
    L.append(f"# {mol.get('pref_name') or chid} — ChEMBL 活性数据（{chid}）")
    L.append("")
    L.append(f"来源 https://www.ebi.ac.uk/chembl/compound_report_card/{chid}/ ｜ 解析方式：{how} ｜ "
             f"该分子共 {len(acts)} 条活性记录，下面按 pChEMBL 排序取前 {len(picked)} 条")
    L.append("")
    if not picked:
        L.append("**无数据**：没有满足条件的活性记录（可放宽 activity_type / min_pchembl）。")
        return "\n".join(L)
    L.append("| 靶点 | 类型 | 关系 | 数值 | 单位 | pChEMBL | 文献 |")
    L.append("| --- | --- | --- | --- | --- | --- | --- |")
    for a in picked:
        tgt = a.get("target_pref_name") or a.get("target_chembl_id") or "—"
        org = a.get("target_organism")
        if org and org != "Homo sapiens":
            tgt = f"{tgt} ({org})"
        doc = " ".join(x for x in [a.get("document_journal"), str(a.get("document_year") or "")] if x)
        L.append(
            f"| {tgt} | {a.get('standard_type') or '—'} | {a.get('standard_relation') or '='} | "
            f"{a.get('standard_value') or '—'} | {a.get('standard_units') or '—'} | "
            f"{a.get('pchembl_value') or '—'} | {doc or a.get('document_chembl_id') or '—'} |"
        )
    L.append("")
    L.append("pChEMBL = −log10(摩尔浓度)：6 ≈ 1 µM，7 ≈ 100 nM，8 ≈ 10 nM，9 ≈ 1 nM。")
    return "\n".join(L)


# ═══════════════════════════ Wikipedia（需代理） ═══════════════════════════


def _wiki_fetch(url: str) -> Optional[dict]:
    """Wikipedia 走同一套自适应网络层：直连失败会自动切到代理。"""
    try:
        return _get_json(url, timeout=25.0, retries=2)
    except Exception:
        return None


@mcp.tool()
def wiki_summary(name: str, lang: str = "auto") -> str:
    """Wikipedia 条目摘要（背景/历史/用途，**不是**物理数据来源）。

    网络自动适配：直连不通会自动切到代理（环境变量 CHEM_MCP_HTTP_PROXY / HTTPS_PROXY /
    HTTP_PROXY，或本机 7890/10809 等常见端口），有代理没代理都能用。

    Args:
        name: 条目名，中英文均可。
        lang: "zh" / "en" / "auto"（有中文字符走 zh，否则 en）。
    """
    pick = (lang or "auto").strip().lower()
    if pick == "auto":
        pick = "zh" if _has_cjk(name) else "en"
    order = [pick] + [x for x in ("zh", "en") if x != pick]

    for lg in order:
        url = (f"https://{lg}.wikipedia.org/api/rest_v1/page/summary/"
               f"{urllib.parse.quote(name.replace(' ', '_'), safe='')}")
        data = _wiki_fetch(url)
        if not data:
            continue
        if data.get("type") == "disambiguation":
            return (f"`{name}` 在 {lg}.wikipedia 是**消歧义页**，不是化合物条目。"
                    f"请给更精确的名称，或直接用 chem 工具查数据库。")
        extract = (data.get("extract") or "").strip()
        if not extract:
            continue
        page = ((data.get("content_urls") or {}).get("desktop") or {}).get("page") or ""
        return (
            f"# {data.get('title') or name}（{lg}.wikipedia）\n\n"
            f"{extract}\n\n"
            f"---\n"
            f"条目：{page}\n"
            f"许可：CC BY-SA 4.0（转载需署名并同样开放）｜ 摘要接口不保证与正文同步\n"
            f"⚠️ Wikipedia 是背景资料，**数值以 PubChem/ChEMBL 为准**。"
        )
    raise RuntimeError(
        f"Wikipedia 取不到 {name!r}（zh/en 都试过）：已尝试直连 + {len(_proxy_candidates())} 个代理候选，"
        f"当前通道 {_proxy_label()}。要么条目不存在，要么网络不通。"
    )


# =====================================================================
# 本地物性库 + 投料量计算（离线、秒级、不烧 token 的网络查询）
# =====================================================================
_PROPDB_PATH = SCRIPT_DIR / "data" / "properties.json"
_PROPDB_CACHE: dict[str, Any] = {"mtime": 0.0, "db": {}}
_DENSITY_CACHE: dict[str, Any] = {"mtime": 0.0, "map": {}}


def _propdb() -> dict[str, Any]:
    """惰性加载本地物性库（由 build_property_db.py 生成），文件变了自动重读。"""
    try:
        mtime = _PROPDB_PATH.stat().st_mtime
    except OSError:
        return {}
    if _PROPDB_CACHE["db"] and _PROPDB_CACHE["mtime"] == mtime:
        return _PROPDB_CACHE["db"]
    try:
        db = json.loads(_PROPDB_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}
    _PROPDB_CACHE.update(mtime=mtime, db=db)
    return db


def _parse_density(text: str) -> Optional[float]:
    """从 PubChem 的密度字符串里抠出第一个合理数值（g/cm³）。"""
    m = re.search(r"(\d+(?:\.\d+)?)", str(text).replace(",", ""))
    if not m:
        return None
    try:
        val = float(m.group(1))
    except ValueError:
        return None
    return val if 0.1 <= val <= 5.0 else None


def _density_by_smiles() -> dict[str, float]:
    """规范 SMILES -> 密度(g/mL)，只收库里能解析出密度的条目。"""
    db = _propdb()
    mtime = _PROPDB_CACHE["mtime"]
    if _DENSITY_CACHE["map"] and _DENSITY_CACHE["mtime"] == mtime:
        return _DENSITY_CACHE["map"]
    out: dict[str, float] = {}
    for ent in (db.get("entries") or {}).values():
        smi = ent.get("smiles")
        vals = (ent.get("props") or {}).get("Density") or []
        if not smi or not vals:
            continue
        for v in vals:
            dens = _parse_density(v)
            if not dens:
                continue
            try:
                key = Chem.MolToSmiles(_mol(str(smi)))
            except Exception:
                key = str(smi)
            out.setdefault(key, dens)
            break
    _DENSITY_CACHE.update(mtime=mtime, map=out)
    return out


@mcp.tool()
def property_lookup(query: str, limit: int = 5) -> str:
    """离线查常用溶剂/试剂的物性与安全信息（本地库，秒回，不走网络）。

    本地库由 `build_property_db.py` 从 PubChem 抓取后固化，每条都带 CID 和抓取日期，
    所以返回的是"核实过一次"的数据，不是现编的。查不到就说查不到，不会猜数值。

    Args:
        query: 名称（中英文都行，模糊匹配）或 SMILES（精确匹配）。
        limit: 最多返回几条。
    """
    db = _propdb()
    if not db:
        raise RuntimeError(
            "本地物性库还没建：先在本目录跑 `python build_property_db.py`"
            f"（会生成 {_PROPDB_PATH.name}）"
        )
    entries: dict[str, Any] = db.get("entries") or {}
    q = str(query).strip()
    ql = q.lower()
    hits: list[tuple[str, dict[str, Any]]] = []

    # 先按 SMILES 精确匹配（用户可能直接给结构）；名字不对时 RDKit 会往 stderr 叫，屏蔽掉
    qkey: Optional[str] = None
    try:
        with rdBase.BlockLogs():
            qkey = Chem.MolToSmiles(_mol(q))
    except Exception:
        qkey = None

    for cid, ent in entries.items():
        name = str(ent.get("name") or "")
        aliases = [str(a) for a in (ent.get("aliases") or [])]
        if qkey:
            try:
                if Chem.MolToSmiles(_mol(str(ent.get("smiles") or ""))) == qkey:
                    hits.append((cid, ent))
                    continue
            except Exception:
                pass
        if ql and (ql in name.lower() or any(ql in a.lower() for a in aliases)):
            hits.append((cid, ent))
        if len(hits) >= max(1, int(limit)) * 3:
            break

    if not hits:
        raise ValueError(
            f"本地物性库（{len(entries)} 条）里没有匹配 {query!r} 的条目。"
            "库只收常用溶剂/试剂；其余化合物用 compound_overview 走 PubChem 查。"
        )

    L = [f"# 本地物性库查询：{query}", ""]
    L.append(f"库版本 {db.get('built', '—')} ｜ 共 {len(entries)} 条 ｜ 源 PubChem（每条带 CID）")
    L.append("")
    for cid, ent in hits[: max(1, int(limit))]:
        props = ent.get("props") or {}
        pc = ent.get("pubchem") or {}
        L.append(f"## {ent.get('name')}（CID {cid}）")
        L.append("")
        L.append("| 项 | 值 |")
        L.append("| --- | --- |")
        for label, key in (
            ("分子式", "MolecularFormula"), ("分子量", "MolecularWeight"),
            ("SMILES", "SMILES"), ("XLogP3", "XLogP"), ("TPSA", "TPSA"),
        ):
            if pc.get(key):
                L.append(f"| {label} | {pc[key]} |")
        for heading in (
            "Physical Description", "Color/Form", "Odor", "Boiling Point", "Melting Point",
            "Density", "Refractive Index", "Vapor Pressure", "Solubility",
            "Flash Point", "Stability/Shelf Life", "Decomposition", "Viscosity",
            "Dissociation Constants",
        ):
            vals = props.get(heading) or []
            if vals:
                L.append(f"| {heading} | {'<br>'.join(str(v) for v in vals[:3])} |")
            else:
                L.append(f"| {heading} | **无数据（该记录未收录）** |")
        ghs = ent.get("ghs") or {}
        if ghs.get("signal_word") or ghs.get("hazard_statements"):
            L.append(f"| 信号词 | {ghs.get('signal_word') or '—'} |")
            codes = [str(h).split(":")[0].split(" ")[0] for h in (ghs.get("hazard_statements") or [])]
            L.append(f"| H 码 | {', '.join(dict.fromkeys(codes))} |")
        else:
            L.append("| GHS | **该记录无 GHS 分类（≠ 无害）** |")
        L.append("")
    L.append(f"出处：{db.get('source', 'PubChem PUG-VIEW')} ｜ 抓取日期 {db.get('built', '—')}")
    return "\n".join(L)


@mcp.tool()
def plan_stoichiometry(
    reaction: str,
    limiting_mmol: float,
    equivalents: str = "",
    limiting: str = "0",
    yield_percent: float = 100.0,
) -> str:
    """投料量计算：由反应式算出各反应物的质量/体积与产物理论产量（纯本地计算）。

    只用到摩尔质量（RDKit 从结构精确算出）和液体密度（本地物性库），
    **不需要先查任何理化性质**。

    Args:
        reaction: 反应式 SMILES，如 "CCO.CC(=O)O>>CC(=O)OCC"。
        limiting_mmol: 限量试剂的 mmol 数。
        equivalents: 各反应物当量，逗号分隔且与反应物顺序一致，如 "1.0,1.2"；留空=全 1.0。
        limiting: 哪个是限量试剂 —— 0 起始的序号（如 "0"）或该反应物的 SMILES 片段。
        yield_percent: 收率百分比（默认 100，只影响"实际产量"那一行）。
    """
    if ">>" not in reaction:
        raise ValueError("反应式必须形如 '反应物1.反应物2>>产物'（RDKit 反应 SMILES）")
    left, right = reaction.split(">>", 1)
    left = left.split(">")[0].strip()
    raw_reactants = [s for s in left.split(".") if s.strip()]
    raw_products = [s for s in right.split(".") if s.strip()]
    if not raw_reactants:
        raise ValueError("反应式左边没有反应物")
    if not raw_products:
        raise ValueError("反应式右边没有产物")

    try:
        react_mols = [_mol(s) for s in raw_reactants]
    except ValueError as exc:
        raise ValueError(f"反应物 SMILES 解析失败：{exc}") from exc
    prod_mol = _mol(raw_products[0])

    # 限量试剂定位
    idx = None
    lim = str(limiting).strip()
    if re.fullmatch(r"\d+", lim):
        idx = int(lim)
        if not (0 <= idx < len(react_mols)):
            raise ValueError(f"limiting={lim} 超出反应物范围（共 {len(react_mols)} 个，序号从 0 开始）")
    else:
        for i, s in enumerate(raw_reactants):
            if lim and lim in s:
                idx = i
                break
        if idx is None:
            raise ValueError(f"没找到限量试剂 {limiting!r}（反应物：{raw_reactants}）")

    eqs = [1.0] * len(react_mols)
    if equivalents.strip():
        parts = [p for p in re.split(r"[,，\s]+", equivalents.strip()) if p]
        if len(parts) != len(react_mols):
            raise ValueError(f"当量个数（{len(parts)}）与反应物个数（{len(react_mols)}）不一致")
        try:
            eqs = [float(p) for p in parts]
        except ValueError as exc:
            raise ValueError(f"当量必须是数字：{equivalents!r}") from exc

    dens_map = _density_by_smiles()
    rows = []
    for i, mol in enumerate(react_mols):
        mw = Descriptors.MolWt(mol)
        mmol = float(limiting_mmol) * eqs[i]
        mass_mg = mmol * mw
        key = Chem.MolToSmiles(mol)
        dens = dens_map.get(key)
        vol = f"{mass_mg / dens / 1000 * 1000:.1f}（d={dens:g}）" if dens else "—"
        rows.append((i, raw_reactants[i], Chem.rdMolDescriptors.CalcMolFormula(mol),
                     mw, eqs[i], mmol, mass_mg, vol, dens))

    prod_mw = Descriptors.MolWt(prod_mol)
    theo_mg = float(limiting_mmol) * prod_mw
    act_mg = theo_mg * float(yield_percent) / 100.0

    L = ["# 投料量计算", ""]
    L.append(f"限量试剂：第 {idx + 1} 个（`{raw_reactants[idx]}`），**{limiting_mmol:g} mmol**")
    L.append("")
    L.append("| # | 反应物 | 分子式 | MW | 当量 | mmol | 质量 mg | 体积 µL |")
    L.append("| --- | --- | --- | --- | --- | --- | --- | --- |")
    for i, smi, formula, mw, eq, mmol, mass_mg, vol, dens in rows:
        tag = " **(限量)**" if i == idx else ""
        L.append(
            f"| {i + 1} | `{smi}`{tag} | {formula} | {mw:.2f} | {eq:g} | {mmol:.3f} "
            f"| {mass_mg:.1f} | {vol} |"
        )
    L.append("")
    L.append("## 产物")
    L.append("")
    L.append("| 产物 | 分子式 | MW | 理论 mmol | 理论质量 mg |")
    L.append("| --- | --- | --- | --- | --- |")
    L.append(
        f"| `{raw_products[0]}` | {Chem.rdMolDescriptors.CalcMolFormula(prod_mol)} "
        f"| {prod_mw:.2f} | {float(limiting_mmol):.3f} | {theo_mg:.1f} |"
    )
    L.append("")
    if float(yield_percent) != 100.0:
        L.append(f"按收率 {yield_percent:g}% 计，实际可得 **{act_mg:.1f} mg**。")
        L.append("")
    L.append("## 口径")
    L.append("- 化学计量按 **1:1**（限量试剂 1 mol → 产物 1 mol）估算；本工具不做配平检查。")
    L.append("- 体积 = 质量 ÷ 密度，**只有液体**才有意义；库里没有密度的条目只给质量。")
    L.append("- 密度来源：本地物性库（PubChem 抓取）。要临时改密度，直接自己按质量折算。")
    L.append("- 催化剂量、过量溶剂、后处理试剂不参与计算——按实际投料自行取舍。")
    return "\n".join(L)


# =====================================================================
# 结构检索：相似性 / 子结构（PubChem，秒级）
# =====================================================================
def _pc_cid_list(kind: str, smiles: str, params: dict[str, str]) -> list[int]:
    """PubChem fastsimilarity_2d / fastsubstructure 检索，返回 CID 列表。"""
    url = f"{PUG}/compound/{kind}/smiles/{urllib.parse.quote(smiles, safe='')}/cids/JSON"
    query = "&".join(f"{k}={urllib.parse.quote(str(v))}" for k, v in params.items())
    data = _get_json(f"{url}?{query}" if query else url, timeout=45.0, retries=2)
    if not data:
        raise RuntimeError("PubChem 检索接口无响应（网络或限流）")
    cids = ((data.get("IdentifierList") or {}).get("CID")) or []
    return [int(c) for c in cids]


def _pc_rows(cids: list[int]) -> list[dict[str, Any]]:
    """批量取 CID 的名称/分子式/MW（一次请求）。"""
    if not cids:
        return []
    csv = ",".join(str(c) for c in cids)
    data = _get_json(
        f"{PUG}/compound/cid/{csv}/property/Title,MolecularFormula,MolecularWeight,IUPACName/JSON",
        timeout=45.0,
        retries=2,
    )
    if not data:
        return [{"CID": c} for c in cids]
    rows = ((data.get("PropertyTable") or {}).get("Properties")) or []
    by_cid = {int(r.get("CID", 0)): r for r in rows}
    return [by_cid.get(c, {"CID": c}) for c in cids]


@mcp.tool()
def search_similar(smiles: str, threshold: int = 90, max_records: int = 15) -> str:
    """相似结构检索：找 PubChem 里结构类似的化合物（Tanimoto 相似度，秒级）。

    做 SAR / 找类似物 / "还有哪些东西长得像它"时用。按相似度从高到低返回，
    但 PubChem 这个接口**不返回具体分值**，只有排序，别编分数。

    Args:
        smiles: 查询结构 SMILES。
        threshold: 相似度下限 0–100，默认 90（越高越像）。
        max_records: 最多返回几条。
    """
    _mol(smiles)
    thr = max(1, min(100, int(threshold)))
    n = max(1, min(100, int(max_records)))
    cids = _pc_cid_list("fastsimilarity_2d", smiles, {"Threshold": str(thr), "MaxRecords": str(n)})
    if not cids:
        raise ValueError(f"PubChem 没找到与 {smiles} 相似度 ≥{thr} 的结构（可把 threshold 调低）")
    rows = _pc_rows(cids[:n])
    hits = len(cids)

    L = [f"# 相似结构检索（相似度 ≥{thr}）", ""]
    L.append(f"查询结构：`{smiles}` ｜ 命中 {hits} 条，列前 {len(rows)} 条（按相似度从高到低）")
    L.append("")
    L.append("| # | CID | 名称 | 分子式 | MW |")
    L.append("| --- | --- | --- | --- | --- |")
    for i, r in enumerate(rows, 1):
        cid = r.get("CID")
        L.append(
            f"| {i} | [{cid}](https://pubchem.ncbi.nlm.nih.gov/compound/{cid}) "
            f"| {r.get('Title') or r.get('IUPACName') or '—'} "
            f"| {r.get('MolecularFormula') or '—'} | {r.get('MolecularWeight') or '—'} |"
        )
    L.append("")
    L.append("出处：PubChem `fastsimilarity_2d` ｜ 接口只给排序不给分值，需要的精确分数要另算")
    return "\n".join(L)


@mcp.tool()
def search_substructure(smiles: str, max_records: int = 15) -> str:
    """子结构检索：找 PubChem 里"含有这个片段"的化合物（秒级）。

    用法举例：查含某个骨架、某个官能团、某个环系的化合物。SMARTS 也能用。

    Args:
        smiles: 子结构 SMILES 或 SMARTS。
        max_records: 最多返回几条。
    """
    n = max(1, min(100, int(max_records)))
    cids = _pc_cid_list("fastsubstructure", smiles, {"MaxRecords": str(n)})
    if not cids:
        raise ValueError(f"PubChem 没找到含 {smiles} 子结构的化合物（片段可能写错了）")
    rows = _pc_rows(cids[:n])

    L = [f"# 子结构检索：{smiles}", ""]
    L.append(f"命中 {len(cids)} 条，列前 {len(rows)} 条（PubChem 不保证排序）")
    L.append("")
    L.append("| # | CID | 名称 | 分子式 | MW |")
    L.append("| --- | --- | --- | --- | --- |")
    for i, r in enumerate(rows, 1):
        cid = r.get("CID")
        L.append(
            f"| {i} | [{cid}](https://pubchem.ncbi.nlm.nih.gov/compound/{cid}) "
            f"| {r.get('Title') or r.get('IUPACName') or '—'} "
            f"| {r.get('MolecularFormula') or '—'} | {r.get('MolecularWeight') or '—'} |"
        )
    L.append("")
    L.append("出处：PubChem `fastsubstructure` ｜ 想限定条件可先把片段写成 SMARTS")
    return "\n".join(L)


# =====================================================================
# 反应：反应中心识别（原子映射图差）+ 元素配平核对
# =====================================================================
_BOND_NAME = {1.0: "单键", 2.0: "双键", 3.0: "三键", 1.5: "芳香键"}


def _mapped_bonds(mol: "Chem.Mol") -> dict[tuple[int, int], float]:
    """{(小map, 大map): 键级}，只收两端都带映射号的键。"""
    out: dict[tuple[int, int], float] = {}
    for b in mol.GetBonds():
        m1 = b.GetBeginAtom().GetAtomMapNum()
        m2 = b.GetEndAtom().GetAtomMapNum()
        if m1 and m2:
            out[(min(m1, m2), max(m1, m2))] = float(b.GetBondTypeAsDouble())
    return out


def _formula_counts(formula: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for sym, num in re.findall(r"([A-Z][a-z]?)(\d*)", formula or ""):
        if sym:
            counts[sym] = counts.get(sym, 0) + (int(num) if num else 1)
    return counts


def _reaction_side(text: str, kind: str) -> list[tuple[str, "Chem.Mol"]]:
    out: list[tuple[str, "Chem.Mol"]] = []
    for part in text.split("."):
        part = part.strip()
        if not part:
            continue
        mol = Chem.MolFromSmiles(part)
        if mol is None:
            raise ValueError(f"{kind}里的 `{part}` 不是合法 SMILES —— 拒绝继续")
        out.append((part, mol))
    return out


@mcp.tool()
def analyze_reaction(reaction: str) -> str:
    """反应中心识别：由原子映射算出断键/成键/键级变化，并核对元素配平。

    reaction 必须是**带原子映射**的反应式（两侧同号 = 同一个原子），形如
    `[CH3:1][C:2](=[O:3])[OH:4].[CH3:5][CH2:6][OH:7]>>[CH3:1][C:2](=[O:3])[O:7][CH2:6][CH3:5].[OH2:4]`。
    没有映射号就无法知道哪个原子变成了哪个原子，工具会直接拒答——不猜。

    Args:
        reaction: 带原子映射的反应式 SMILES，'>>' 分隔反应物与产物。
    """
    s = reaction.strip()
    if ">>" not in s:
        raise ValueError("反应式必须用 '>>' 分隔反应物与产物，例如 `CC(=O)O.CCO>>CC(=O)OCC.O`")
    left, right = s.split(">>", 1)
    reactants = _reaction_side(left, "反应物")
    products = _reaction_side(right, "产物")
    if not reactants or not products:
        raise ValueError("反应式两侧都不能为空")

    def all_bonds(side):
        d: dict[tuple[int, int], float] = {}
        for _, mol in side:
            d.update(_mapped_bonds(mol))
        return d

    rb, pb = all_bonds(reactants), all_bonds(products)
    if not rb and not pb:
        raise ValueError(
            "反应式里没有任何原子映射号 —— 无法判定反应中心。"
            "请用原子映射工具（如 RXNMapper）先给两侧原子编号后再试"
        )

    sym: dict[int, str] = {}
    for _, mol in list(reactants) + list(products):
        for a in mol.GetAtoms():
            mp = a.GetAtomMapNum()
            if mp:
                sym.setdefault(mp, a.GetSymbol())

    broken = sorted(k for k in rb if k not in pb)
    formed = sorted(k for k in pb if k not in rb)
    changed = sorted(k for k in rb if k in pb and abs(rb[k] - pb[k]) > 1e-6)

    def nm(m: int) -> str:
        return f"{sym.get(m, '?')}{m}"

    touched: set[int] = set()
    for a, b in broken + formed + changed:
        touched.add(a)
        touched.add(b)

    L = ["# 反应中心分析", ""]
    L.append(f"反应式：`{s}`")
    L.append("")
    L.append("## 1 原子映射核对")
    n_r = len(sym)
    L.append(f"- 带映射号的原子共 {n_r} 个；反应物侧 {len(rb)} 根有映射的键，产物侧 {len(pb)} 根")
    L.append(f"- 断键 {len(broken)} 根 ｜ 成键 {len(formed)} 根 ｜ 键级变化 {len(changed)} 根")
    L.append("")
    L.append(f"## 2 反应中心（共涉及 {len(touched)} 个原子）")
    L.append("")
    L.append("| 类型 | 键 | 说明 |")
    L.append("| --- | --- | --- |")
    for a, b in broken:
        L.append(f"| **断键** | {nm(a)}–{nm(b)} | 反应物里相连（{_BOND_NAME.get(rb[(a, b)], rb[(a, b)])}），产物里不再相连 |")
    for a, b in formed:
        L.append(f"| **成键** | {nm(a)}–{nm(b)} | 产物里新出现（{_BOND_NAME.get(pb[(a, b)], pb[(a, b)])}） |")
    for a, b in changed:
        L.append(
            f"| 键级变化 | {nm(a)}–{nm(b)} | {_BOND_NAME.get(rb[(a, b)], rb[(a, b)])} → "
            f"{_BOND_NAME.get(pb[(a, b)], pb[(a, b)])} |"
        )
    if not (broken or formed or changed):
        L.append("| — | — | 两侧连接关系完全相同（可能只是质子转移或书写差异） |")
    L.append("")
    L.append("原子清单：" + "、".join(nm(i) for i in sorted(touched)))
    L.append("")

    # 元素配平
    cnt_r: dict[str, int] = {}
    cnt_p: dict[str, int] = {}
    for _, mol in reactants:
        for k, v in _formula_counts(rdMolDescriptors.CalcMolFormula(mol)).items():
            cnt_r[k] = cnt_r.get(k, 0) + v
    for _, mol in products:
        for k, v in _formula_counts(rdMolDescriptors.CalcMolFormula(mol)).items():
            cnt_p[k] = cnt_p.get(k, 0) + v
    elems = sorted(set(cnt_r) | set(cnt_p))
    balanced = all(cnt_r.get(e, 0) == cnt_p.get(e, 0) for e in elems)
    L.append("## 3 元素配平核对（含隐式氢）")
    L.append("")
    L.append("| 元素 | 反应物 | 产物 |")
    L.append("| --- | --- | --- |")
    for e in elems:
        a, b = cnt_r.get(e, 0), cnt_p.get(e, 0)
        mark = "" if a == b else " ⚠️"
        L.append(f"| {e} | {a} | {b}{mark} |")
    L.append("")
    L.append(
        "**结论：配平 ✅**"
        if balanced
        else "**结论：不配平 ⚠️** —— 反应式写法或副产物有遗漏，先别拿它做推导"
    )
    L.append("")
    L.append("口径：映射号由输入给定，本工具只做图差；反应**类型/人名反应**归类需另配模板库")
    return "\n".join(L)


# =====================================================================
# 人名反应识别（rxn-insight 528 条 SMIRKS + RXNO 标准编号）
# =====================================================================
_RI_DIR = SCRIPT_DIR / "vendor" / "ri"
_RXNO_PATH = SCRIPT_DIR / "data" / "rxno.json"
_ri_cache: dict[str, Any] = {}

_NAME_STOP = {
    "reaction", "reactions", "coupling", "cross", "with", "of", "to", "from", "and",
    "the", "using", "acid", "acids", "salts", "formation", "mediated", "catalyzed",
    "catalysed", "type", "via", "into", "on", "in", "by", "a", "an",
}


def _norm_name(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def _sig_tokens(norm: str) -> list[str]:
    return [t for t in norm.split() if t and t not in _NAME_STOP]


def _ri_db():
    """惰性加载：528 条人工 SMIRKS（已预校验，免去每次启动的 RDKit 校验开销）+ 本地补充。

    补充表 `data/smirks_extra.json` 是实测发现的缺口（如最朴素的 Aldol 加成为/缩合、
    三苯基膦叶立德的 Wittig），每条都对着真实反应式验证过命中；**追加在末尾**，
    这样词库里已有的更具体名字仍然优先。
    """
    if "db" not in _ri_cache:
        sys.path.insert(0, str(SCRIPT_DIR / "vendor"))
        RDLogger.DisableLog("rdApp.*")
        import pandas as pd

        from ri import naming

        _ri_cache["naming"] = naming
        frames = [
            pd.read_json(
                _RI_DIR / "data" / "smirks_curated.json", orient="records", lines=True
            )
        ]
        extra = _RI_DIR / "data" / "smirks_extra.json"
        if extra.exists():
            frames.append(pd.read_json(extra, orient="records", lines=True))
        _ri_cache["db"] = pd.concat(frames, ignore_index=True)
    return _ri_cache["naming"], _ri_cache["db"]


def _rxno_index():
    if "rxno" not in _ri_cache:
        data = json.loads(_RXNO_PATH.read_text(encoding="utf-8"))
        exact: dict[str, str] = {}
        token_sets: dict[str, set] = {}
        for rid, rec in data.items():
            toks: set = set()
            for nm in [rec.get("label", "")] + list(rec.get("synonyms") or []):
                if not nm:
                    continue
                k = _norm_name(nm)
                exact.setdefault(k, rid)
                toks |= set(_sig_tokens(k))
            token_sets[rid] = toks
        _ri_cache.update({"rxno": data, "rxno_exact": exact, "rxno_tokens": token_sets})
    return _ri_cache["rxno"], _ri_cache["rxno_exact"], _ri_cache["rxno_tokens"]


_GENERIC_FIRST = {
    "esterification", "oxidation", "reduction", "alkylation", "arylation", "acylation",
    "coupling", "deprotection", "protection", "addition", "substitution", "condensation",
    "cyclization", "cycloaddition", "hydrolysis", "rearrangement", "halogenation",
    "nitration", "sulfonylation", "formylation", "methylation", "amination", "amination",
    "isomerization", "elimination", "insertion", "metathesis", "olefination", "hydration",
    "dehydration", "hydrogenation", "transesterification", "saponification", "hydroxylation",
    "epoxidation", "dihydroxylation", "carbonylation", "decarboxylation", "directed",
}


def _rxno_lookup(name: str) -> dict[str, Any] | None:
    """名称 → RXNO 标准编号。

    只有「人名开头」的识别结果才做关键词对齐（Suzuki / Grignard / Fischer 这类）；
    以通用转化名开头的结果（如 "Esterification of Carboxylic Acids"）只接受完全一致，
    否则宁可不给编号——避免把普通酯化硬套成 Yamaguchi 酯化。
    """
    data, exact, token_sets = _rxno_index()
    k = _norm_name(name)
    if not k:
        return None
    if k in exact:
        rid = exact[k]
        return {"rxno_id": rid, "label": data[rid]["label"], "match": "名称完全一致"}

    first_raw = (name.split() or [""])[0].lower().strip("([,;:")
    if first_raw in _GENERIC_FIRST:
        return None

    toks = set(_sig_tokens(k))
    if not toks:
        return None
    best_rid, best_key = None, None
    for rid, cand in token_sets.items():
        label = data[rid]["label"].lower()
        if label.startswith("obsolete") or "-type" in label:
            continue
        if not (cand & toks):
            continue
        # 选优键的设计（2026-12 修）：先看"候选有没有盖住识别出的名字"，
        # 再看"候选多带了几个无关词"。反过来会把带同义词的大类挤掉 ——
        # 例："Wittig reaction with triphenylphosphorane" 曾经落到
        # RXNO_0000091（Wittig methylenation，只含 1 个多余词），
        # 而正确答案 RXNO_0000015（Wittig reaction）因为带 condensation/
        # olefination 两个同义词被罚成 2 个多余词。盖住度不够的候选先淘汰。
        key = (len(toks - cand), len(cand - toks), int(rid.split("_")[1]))
        if best_key is None or key < best_key:
            best_key, best_rid = key, rid
    if best_rid is None:
        return None
    return {
        "rxno_id": best_rid,
        "label": data[best_rid]["label"],
        "match": "按名称关键词对齐",
    }


@mcp.tool()
def name_reaction(reaction: str) -> str:
    """人名/命名反应识别（离线）：528 条人工 SMIRKS 匹配 + RXNO 标准编号。

    输入普通反应式即可（**不需要**原子映射），如 `OB(O)c1ccccc1.BrC1=CC=CC=C1>>c1ccc(-c2ccccc2)cc1`。
    匹配不上会明说"词库里没有"，不会硬套一个名字。

    Args:
        reaction: 反应式 SMILES，'>>' 分隔反应物与产物。
    """
    s = reaction.strip()
    if ">>" not in s:
        raise ValueError("反应式必须用 '>>' 分隔反应物与产物")
    naming, db = _ri_db()
    try:
        name = naming.name_reaction(s, db)
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"无法解析该反应式：{exc}") from exc

    L = ["# 人名反应识别", "", f"反应式：`{s}`", ""]
    if not name or name.strip().lower() in ("otherreaction", "unknown", "none"):
        L.append("## 结果：**词库里没有匹配**")
        L.append("")
        L.append(
            "本地词库共 528 条人工 SMIRKS（rxn-insight 0.1.3），覆盖常见人名反应与命名转化。"
            "没匹配上只说明**这份词库没收录**，不代表这个反应没有名字或被写错。"
        )
        L.append("可以改用 `analyze_reaction`（需原子映射）看断键/成键，再人工判断。")
        return "\n".join(L)

    hit = _rxno_lookup(name)
    L.append("## 结果")
    L.append("")
    L.append("| 项 | 值 |")
    L.append("| --- | --- |")
    L.append(f"| 识别名称 | **{name}** |")
    if hit:
        rid = hit["rxno_id"]
        L.append(
            f"| RXNO 标准编号 | [{rid}](http://purl.obolibrary.org/obo/{rid}) — {hit['label']}（{hit['match']}） |"
        )
    else:
        L.append("| RXNO 标准编号 | 未找到同名条目（该名称可能不在 RXNO 里，或叫法不同） |")
    L.append("| 匹配方式 | 528 条 SMIRKS 对反应物/产物做子结构匹配（不需要原子映射） |")
    L.append("")
    L.append(
        "口径：**SMIRKS 匹配基于结构**，但 **RXNO 编号是按名称对齐的**（不是用结构反查本体），"
        "所以编号请当作“可核对的引用锚点”，不要把名称当成机理结论。"
    )
    return "\n".join(L)


# ─────────── 药物线（ChEMBL）：默认不注册 ───────────
# 用户 2026 年明确"药物优先级大砍"，这两个工具平时用不上，反而占每次请求的
# 工具表体积、也让模型多一层选择歧义。需要时把环境变量设成 1 即可恢复。

_ENABLE_CHEMBL = os.environ.get("CHEM_MCP_ENABLE_CHEMBL", "").strip().lower() in (
    "1", "true", "yes", "on",
)

if _ENABLE_CHEMBL:
    mcp.add_tool(chembl_profile)
    mcp.add_tool(chembl_activities)
    print("[chem-mcp] ChEMBL 工具已启用", file=sys.stderr)


if __name__ == "__main__":
    print(f"[chem-mcp] out_dir={OUT_DIR}", file=sys.stderr)
    mcp.run()
