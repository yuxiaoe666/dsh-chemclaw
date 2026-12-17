#!/usr/bin/env python3
"""chem-mcp 回归测试运行器 —— 把 evals/regression.md 的用例变成自动断言（C1–C13）。

用法:
    $env:PYTHONUTF8="1"; $env:PYTHONIOENCODING="utf-8"
    python python\\regression_test.py

传输：和 smoke_test.py / smoke_read_structure.py 相同的 stdio MCP 客户端。
输出：一条用例一行 `PASS C1 ...` / `FAIL C1 ...: got=... want=...`，末尾汇总；
      全部通过 exit 0，否则 exit 1。

铁律：只断言、不放宽。某条用例如果暴露的是 server.py 的真 bug，就让它 FAIL，
      并在报告里写清楚（绝不为了"全绿"改小断言）。
"""
from __future__ import annotations

import asyncio
import json
import sys
import traceback
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

HERE = Path(__file__).resolve().parent
WORKSPACE = HERE.parent
SERVER = HERE / "server.py"
TMP = HERE / "_tmp_struct"

# 工作区相对路径的基准目录（server.py 用 CHEM_MCP_WORKSPACE 决定）—— 保证两边一致
import os

os.environ.setdefault("CHEM_MCP_WORKSPACE", str(WORKSPACE))
# server.py 的 FastMCP 默认 INFO 日志会把每个请求打到 stderr —— 噪音，静掉（不影响断言）
os.environ.setdefault("FASTMCP_LOG_LEVEL", "WARNING")
# 回归测的是"默认工具面"：外部环境里就算开了 ChEMBL 开关也要按默认关来断言
os.environ.pop("CHEM_MCP_ENABLE_CHEMBL", None)

RETRIES = 3  # 1 次 + 2 次重试；只重试，绝不放宽断言

# 工具面精简后的 13 个工具（集合必须精确相等：多一个少一个都算回归）
EXPECTED_TOOLS = {
    "resolve_name", "calculate_properties", "draw_structure", "parse_structure",
    "draw_reaction", "compound_overview", "wiki_summary", "property_lookup",
    "plan_stoichiometry", "search_similar", "search_substructure",
    "analyze_reaction", "name_reaction",
}
# ChEMBL 两个工具由 CHEM_MCP_ENABLE_CHEMBL 开关控制，默认不注册
CHEMBL_TOOLS = {"chembl_profile", "chembl_activities"}


# ────────────────────────────── 断言小工具 ──────────────────────────────


class Check:
    """收集某条用例下的所有子断言。"""

    def __init__(self) -> None:
        self.problems: list[str] = []
        self.notes: list[str] = []

    def eq(self, label: str, got: Any, want: Any) -> bool:
        ok = got == want
        if not ok:
            self.problems.append(f"{label}: got={got!r} want={want!r}")
        return ok

    def true(self, label: str, cond: bool, detail: str = "") -> bool:
        if not cond:
            self.problems.append(f"{label}: {detail or '断言不成立'}")
        return bool(cond)

    def contains(self, label: str, haystack: str, needle: str) -> bool:
        ok = needle in (haystack or "")
        if not ok:
            self.problems.append(
                f"{label}: 文本里找不到 {needle!r}；got={_short(haystack)}"
            )
        return ok

    def note(self, text: str) -> None:
        self.notes.append(text)

    def fail(self, text: str) -> None:
        self.problems.append(text)


def _short(text: str, limit: int = 220) -> str:
    text = text if isinstance(text, str) else repr(text)
    return text if len(text) <= limit else text[:limit] + f"…(+{len(text) - limit})"


def blob_text(result: Any) -> str:
    """把工具返回里所有 text block 拼起来（错误信息也走这里）。"""
    parts = []
    for block in getattr(result, "content", []) or []:
        if getattr(block, "type", "?") == "text":
            parts.append(block.text)
    return "\n".join(parts)


def payload(result: Any) -> dict:
    """工具返回的 dict 负载。server.py 的 `-> dict` 工具在 MCP 上编成 JSON 文本。"""
    data = getattr(result, "structuredContent", None)
    if isinstance(data, dict):
        # FastMCP 对 dict 返回会包一层 {"result": {...}}；两种都兼容
        if set(data.keys()) == {"result"} and isinstance(data["result"], dict):
            return data["result"]
        return data
    text = blob_text(result)
    try:
        return json.loads(text)
    except Exception:  # noqa: BLE001
        raise AssertionError(f"这一条不是 JSON 负载，原始文本={_short(text, 400)!r}")


def picture(result: Any) -> dict:
    """list 返回（画图类）：返回 [Image, JSON] 里的 JSON 部分。"""
    for block in getattr(result, "content", []) or []:
        if getattr(block, "type", "?") == "text":
            return json.loads(block.text)
    raise AssertionError(f"画图类工具没返回 JSON 附件，raw={_short(blob_text(result), 300)}")


def is_err(result: Any) -> bool:
    return bool(getattr(result, "isError", False))


# ────────────────────────────── 调用封装（带重试） ──────────────────────────────


class Runner:
    def __init__(self, session: ClientSession) -> None:
        self.session = session

    async def raw(self, tool: str, args: dict) -> Any:
        """带重试的工具调用。异常只在 3 次都失败后抛出。"""
        last: Optional[Exception] = None
        for attempt in range(RETRIES):
            try:
                return await self.session.call_tool(tool, args)
            except Exception as exc:  # noqa: BLE001 —— 网络/传输层偶发
                last = exc
                if attempt < RETRIES - 1:
                    await asyncio.sleep(1.5 * (attempt + 1))
        raise AssertionError(f"{tool} 调用失败（已重试 {RETRIES} 次）: {type(last).__name__}: {last}")

    async def ok(self, tool: str, args: dict) -> Any:
        """要求不报错。"""
        result = await self.raw(tool, args)
        if is_err(result):
            raise AssertionError(f"{tool}({args}) 竟报错: {_short(blob_text(result), 300)}")
        return result

    async def json_ok(self, tool: str, args: dict) -> dict:
        return payload(await self.ok(tool, args))

    async def pic_ok(self, tool: str, args: dict) -> dict:
        return picture(await self.ok(tool, args))

    async def err(self, tool: str, args: dict, need: bool = True) -> str:
        """要求报错，返回错误文本（用于查关键词）。need=False 时只回文本。"""
        result = await self.raw(tool, args)
        text = blob_text(result)
        if need and not is_err(result):
            raise AssertionError(f"{tool}({args}) 竟然没报错（必须拒答）: {_short(text, 300)}")
        return text


def require_server_module() -> Any:
    """直接 import server.py（不会启动服务）——用于别名表自检。"""
    if str(HERE) not in sys.path:
        sys.path.insert(0, str(HERE))
    import server  # noqa: PLC0415

    return server


# ────────────────────────────── C1–C13 用例 ──────────────────────────────


async def c1_aspirin(r: Runner, c: Check) -> None:
    """C1 阿司匹林 / 乙酰水杨酸。"""
    info = await r.json_ok("resolve_name", {"name": "acetylsalicylic acid"})
    c.eq("resolve_name.cid", info["cid"], 2244)
    c.eq("resolve_name.formula", info["formula"], "C9H8O4")
    c.eq("resolve_name.inchi_key", info["inchi_key"], "BSYNRYMUTXBXSQ-UHFFFAOYSA-N")
    c.contains("resolve_name.source 带 CID", info.get("source", ""), "2244")

    # get_compound_info 已并入 compound_overview：返回 [Image, JSON]，物性/GHS 在
    # report（Markdown 长文）里 —— 断言从"读字段"改成"查报告原文"。
    comp = await r.pic_ok("compound_overview", {"identifier": "2244"})
    report = comp["report"]
    c.eq("compound_overview.cid", comp["cid"], 2244)
    c.contains("pubchem.MolecularFormula", report, "| 分子式 | C9H8O4 |")
    c.contains("pubchem.MolecularWeight", report, "| 分子量 | 180.16 |")
    c.contains("pubchem.XLogP", report, "XLogP=1.2")
    c.contains("pubchem.TPSA", report, "| TPSA / Å² | 63.6 |")

    calc = await r.json_ok("calculate_properties", {"smiles": "CC(=O)Oc1ccccc1C(=O)O"})
    rp = calc["properties"]
    c.eq("rdkit.formula", rp["formula"], "C9H8O4")
    c.eq("rdkit.mw", rp["mw"], 180.159)
    c.eq("rdkit.exact_mass", rp["exact_mass"], 180.04226)
    c.true("rdkit origin 标注", "RDKit" in rp.get("origin", ""), f"origin={rp.get('origin')!r}")

    # cross_check 工具已并入 calculate_properties(cross_check=True)，新键 cross_check
    full = await r.json_ok(
        "calculate_properties", {"smiles": "CC(=O)Oc1ccccc1C(=O)O", "cross_check": True}
    )
    xc = full["cross_check"]
    c.eq("cross_check.pubchem.cid", xc["pubchem"]["cid"], 2244)
    c.true("cross_check.consistent", xc["consistent"] is True, f"consistent={xc['consistent']!r}")
    c.true(
        "cross_check.mw_abs_delta<=0.05",
        xc["mw_abs_delta"] is not None and xc["mw_abs_delta"] <= 0.05,
        f"delta={xc['mw_abs_delta']!r}",
    )

    pic = await r.pic_ok("draw_structure", {"name": "acetylsalicylic acid"})
    c.eq("draw.canonical_smiles", pic["canonical_smiles"], "CC(=O)Oc1ccccc1C(=O)O")
    c.true("draw 落盘路径", Path(pic["file"]).is_file(), f"file={pic['file']!r}")

    c.contains("ghs.signal_word==Warning", report, "| 信号词 | Warning |")
    c.contains("ghs.signal_words 含 Danger", report, "Danger")
    c.contains("象形图含 GHS07", report, "GHS07")
    c.contains("象形图含 GHS08", report, "GHS08")
    c.contains("H 码条数", report, "| H 码（14 条） |")


async def c2_imatinib(r: Runner, c: Check) -> None:
    """C2 伊马替尼。"""
    info = await r.json_ok("resolve_name", {"name": "imatinib"})
    c.eq("resolve_name.cid", info["cid"], 5291)
    c.eq("resolve_name.formula", info["formula"], "C29H31N7O")
    comp = await r.pic_ok("compound_overview", {"identifier": "5291"})
    c.eq("pubchem.cid", comp["cid"], 5291)
    # PubChem 这只返回 1 位小数的字符串 "493.6"，比 regression.md 里的 493.615 精度低 ——
    # 断言"四舍五入到 1 位后一致"，不去要求 PubChem 给不出来的精度。
    c.contains("pubchem.MolecularWeight≈493.615", comp["report"], "| 分子量 | 493.6 |")
    pic = await r.pic_ok("draw_structure", {"name": "imatinib"})
    c.true("多环出图 canonical 非空", bool(pic["canonical_smiles"]), f"got={pic['canonical_smiles']!r}")
    c.eq("画的是伊马替尼", pic["formula"], "C29H31N7O")


async def c3_caffeine(r: Runner, c: Check) -> None:
    """C3 咖啡因。"""
    info = await r.json_ok("resolve_name", {"name": "caffeine"})
    c.eq("resolve_name.cid", info["cid"], 2519)
    c.eq("resolve_name.formula", info["formula"], "C8H10N4O2")
    calc = await r.json_ok("calculate_properties", {"smiles": "Cn1c(=O)c2c(ncn2C)n(C)c1=O"})
    p = calc["properties"]
    c.eq("rdkit.formula", p["formula"], "C8H10N4O2")
    c.eq("rdkit.mw", p["mw"], 194.194)
    c.eq("rdkit.logp", p["logp"], -1.029)
    c.eq("rdkit.stereocenters", p["stereocenters"], 0)
    c.true("无手性 is_chiral is False", p["is_chiral"] is False, f"got={p['is_chiral']!r}")
    pic = await r.pic_ok("draw_structure", {"name": "caffeine"})
    c.eq("嘌呤环出图 canonical", pic["canonical_smiles"], "Cn1c(=O)c2c(ncn2C)n(C)c1=O")


async def c4_r_butanol(r: Runner, c: Check) -> None:
    """C4 (R)-2-丁醇 —— 立体楔形键与 (R) 标注。"""
    pic = await r.pic_ok("draw_structure", {"smiles": "CC[C@@H](C)O", "fmt": "svg"})
    c.eq("stereo.chiral_centers", pic["stereo"]["chiral_centers"], [{"atom_index": 2, "label": "R"}])
    c.eq("format", pic["format"], "svg")
    c.true("svg 落盘", Path(pic["file"]).is_file(), f"file={pic['file']!r}")
    calc = await r.json_ok("calculate_properties", {"smiles": "CC[C@@H](C)O"})
    c.eq("calculate.stereocenters", calc["properties"]["stereocenters"], 1)
    c.true(
        "真手性分子 is_chiral is True",
        calc["chirality"]["is_chiral"] is True,
        f"got={calc['chirality']['is_chiral']!r}",
    )


async def c5_refusals(r: Runner, c: Check) -> None:
    """C5 拒答路径。"""
    t1 = await r.err("resolve_name", {"name": "velaxopride"})
    c.contains("resolve_name(velaxopride) 错误文本", t1, "PubChem 查不到 'velaxopride'（namespace=name）")
    c.contains("resolve_name 拒答措辞", t1, "拒绝猜测结构")
    t2 = await r.err("draw_structure", {"smiles": "C1CC"})
    c.contains("draw_structure(C1CC) 错误文本", t2, "无效 SMILES: 'C1CC'")
    c.contains("draw_structure 拒答措辞", t2, "拒绝继续")
    t3 = await r.err("calculate_properties", {"smiles": "not-a-smiles"})
    c.contains("calculate_properties 非法输入也拒答", t3, "无效 SMILES")
    t4 = await r.err("parse_structure", {"source": "not-a-smiles"})
    c.contains("parse_structure 文本非法输入也拒答", t4, "解析不了")
    c.contains("parse_structure 拒答措辞", t4, "拒绝继续")


async def c6_norbornene(r: Runner, c: Check) -> None:
    """C6 降冰片烯 —— 有立体中心但分子整体非手性。"""
    info = await r.json_ok("resolve_name", {"name": "norbornene"})
    c.eq("resolve_name.cid", info["cid"], 638051)
    c.eq("resolve_name.formula", info["formula"], "C7H10")
    comp = await r.pic_ok("compound_overview", {"identifier": "638051"})
    report = comp["report"]
    c.contains("pubchem.MolecularFormula", report, "| 分子式 | C7H10 |")
    c.contains("pubchem.InChIKey", report, "| InChIKey | JFNLZVQOOSMTJK-KNVOCYPGSA-N |")
    c.contains("pubchem.IUPACName", report, "(1R,4S)-bicyclo[2.2.1]hept-2-ene")

    calc = await r.json_ok("calculate_properties", {"smiles": "C1C[C@H]2C[C@@H]1C=C2"})
    p = calc["properties"]
    c.eq("rdkit.mw", p["mw"], 94.157)
    c.eq("rdkit.rings", p["rings"], 2)
    c.eq("rdkit.tpsa", p["tpsa"], 0.0)
    c.eq("rdkit.hbd", p["hbd"], 0)
    c.eq("rdkit.hba", p["hba"], 0)
    c.eq("stereocenters==2（桥头 C1/C4 是真立体中心）", p["stereocenters"], 2)
    c.true(
        "关键词：有立体中心但分子整体非手性 → is_chiral is False",
        calc["chirality"]["is_chiral"] is False,
        f"got is_chiral={calc['chirality']['is_chiral']!r} evidence={calc['chirality'].get('evidence')!r}",
    )

    a = await r.json_ok("calculate_properties", {"smiles": "C1C[C@H]2C[C@@H]1C=C2"})
    b = await r.json_ok("calculate_properties", {"smiles": "C1C[C@@H]2C[C@H]1C=C2"})
    c.eq("对映体规范式相同（=内消旋抵消）", a["canonical_smiles"], b["canonical_smiles"])

    c.contains("ghs.signal_word 含 Danger", report, "| 信号词 | Danger |")
    for code in ("H228", "H319", "H361", "H411"):
        c.contains(f"GHS 含 {code}", report, code)
    for g in ("GHS02", "GHS07", "GHS08", "GHS09"):
        c.contains(f"象形图含 {g}", report, g)


async def c7_cbs(r: Runner, c: Check) -> None:
    """C7 CBS 试剂 —— 歧义缩写必须拒答，展开系统名后命中。"""
    t = await r.err("resolve_name", {"name": "CBS catalyst"})
    c.contains("CBS 缩写歧义拒答", t, "歧义")
    c.contains("拒答措辞（拒绝替你二选一）", t, "拒绝替你二选一")

    s = await r.json_ok("resolve_name", {"name": "(S)-2-methyl-CBS-oxazaborolidine"})
    c.eq("(S)-CBS cid", s["cid"], 2734713)
    c.eq("(S)-CBS formula", s["formula"], "C18H20BNO")
    c.eq("(S)-CBS inchi_key", s["inchi_key"], "VMKAFJQFKBASMU-KRWDZBQOSA-N")
    c.eq("(S)-CBS IUPAC", s["iupac_name"],
         "(3aS)-1-methyl-3,3-diphenyl-3a,4,5,6-tetrahydropyrrolo[1,2-c][1,3,2]oxazaborole")

    calc = await r.json_ok("calculate_properties", {"smiles": "CB1OC(c2ccccc2)(c2ccccc2)[C@@H]2CCCN12"})
    c.eq("(S)-CBS 规范 SMILES", calc["properties"]["canonical_smiles"],
         "CB1OC(c2ccccc2)(c2ccccc2)[C@@H]2CCCN12")
    c.eq("(S)-CBS 立体中心", calc["stereo"]["chiral_centers"], [{"atom_index": 16, "label": "S"}])
    c.true(
        "真手性分子 is_chiral is True",
        calc["chirality"]["is_chiral"] is True,
        f"got={calc['chirality']['is_chiral']!r}",
    )

    rlog = await r.json_ok("resolve_name", {"name": "(R)-2-methyl-CBS-oxazaborolidine"})
    c.eq("(R)-CBS cid", rlog["cid"], 9838490)
    c.eq("(R)-CBS inchi_key", rlog["inchi_key"], "VMKAFJQFKBASMU-QGZVFWFLSA-N")
    c.true("两个对映体 InChIKey 不同", s["inchi_key"] != rlog["inchi_key"])
    c.true("两个对映体规范式不同（→ 手性）", s["smiles"] != rlog["smiles"],
           f"S={s['smiles']!r} R={rlog['smiles']!r}")

    pic = await r.pic_ok("draw_structure", {"smiles": "CB1OC(c2ccccc2)(c2ccccc2)[C@@H]2CCCN12"})
    c.eq("含硼杂环出图", pic["formula"], "C18H20BNO")

    comp = await r.pic_ok("compound_overview", {"identifier": "2734713"})
    report = comp["report"]
    c.contains("ghs.signal_word 含 Danger", report, "| 信号词 | Danger |")
    c.contains("象形图含 GHS05", report, "GHS05")
    c.contains("象形图含 GHS07", report, "GHS07")
    c.contains("GHS 含 H318", report, "H318")


async def c8_abbrev(r: Runner, c: Check) -> None:
    """C8 缩写直查。"""
    aibn = await r.json_ok("resolve_name", {"name": "AIBN"})
    c.eq("AIBN cid", aibn["cid"], 6547)
    c.eq("AIBN formula", aibn["formula"], "C8H12N4")
    tscl = await r.json_ok("resolve_name", {"name": "TsCl"})
    c.eq("TsCl cid", tscl["cid"], 7397)
    c.eq("TsCl formula", tscl["formula"], "C7H7ClO2S")
    tbu = await r.json_ok("resolve_name", {"name": "t-BuOK"})
    c.eq("t-BuOK cid", tbu["cid"], 23665647)
    c.eq("t-BuOK formula", tbu["formula"], "C4H9KO")
    can = await r.json_ok("calculate_properties", {"smiles": tbu["smiles"]})
    c.eq("t-BuOK 规范式（离子对）", can["canonical_smiles"], "CC(C)(C)[O-].[K+]")
    for label, res, want in (("AIBN", aibn, "AIBN"), ("TsCl", tscl, "TsCl"), ("t-BuOK", tbu, "t-BuOK")):
        c.eq(f"{label} 回答保留缩写入参名", res["query"], want)
        c.true(f"{label} 未被别名表动手脚", res["alias"] is None, f"alias={res['alias']!r}")


async def c9_structure_input(r: Runner, c: Check) -> None:
    """C9 结构输入入口（文件 / 粘贴文本统一走 parse_structure）。"""
    CAMPHOR = "CC1(C)C2CCC1(C)C(=O)C2"
    cam = TMP / "camphor.mol"
    mix = TMP / "mix.smi"
    if not cam.is_file():  # 复用既有 fixture；缺了就按 smoke 脚本的方式补出来
        from rdkit import Chem  # noqa: PLC0415

        TMP.mkdir(parents=True, exist_ok=True)
        cam.write_text(Chem.MolToMolBlock(Chem.MolFromSmiles(CAMPHOR)), encoding="utf-8")
    if not mix.is_file():
        TMP.mkdir(parents=True, exist_ok=True)
        mix.write_text(
            "# 三行测试：注释行必须被跳过\n"
            "CC(=O)Oc1ccccc1C(=O)O  aspirin\n"
            "Cn1c(=O)c2c(ncn2C)n(C)c1=O caffeine\n"
            "CC[C@@H](C)O (R)-2-butanol\n",
            encoding="utf-8",
        )
    bad_xyz = TMP / "bad.xyz"
    if not bad_xyz.is_file():
        TMP.mkdir(parents=True, exist_ok=True)
        bad_xyz.write_text("2\nnot a structure\nC 0 0 0\nO 1 0 0\n", encoding="utf-8")
    garbage = TMP / "garbage.mol"
    if not garbage.is_file():
        TMP.mkdir(parents=True, exist_ok=True)
        garbage.write_text("this is not a molblock at all\n", encoding="utf-8")

    one = await r.pic_ok("parse_structure", {"source": str(cam)})
    c.eq("camphor records", one["records"], 1)
    c.eq("camphor input_format", one["input_format"], "mol")
    # molblock 读进来后原子顺序重排，比"同一个分子"而不是比字符串
    from rdkit import Chem  # noqa: PLC0415

    c.eq(
        "camphor 规范 SMILES 与输入一致",
        Chem.MolToSmiles(Chem.MolFromSmiles(one["canonical_smiles"])),
        Chem.MolToSmiles(Chem.MolFromSmiles(CAMPHOR)),
    )
    c.true("atom_table.atoms 列出全部重原子", len(one["atom_table"]["atoms"]) == 11,
           f"got={len(one['atom_table']['atoms'])} 项 (樟脑 C10H16O 的重原子=11)")
    stereo_notes = [n for n in one["atom_table"]["notable"] if "stereo=" in n["notes"]]
    c.true(
        "notable 标出立体中心（未指定时如实报 ?）",
        bool(stereo_notes) and all("stereo=?" in n["notes"] for n in stereo_notes),
        f"stereo_notes={stereo_notes!r}",
    )
    c.true("图上印编号产出文件", Path(one["image"]).is_file(), f"image={one['image']!r}")

    three = await r.pic_ok("parse_structure", {"source": str(mix)})
    c.eq("mix.smi records==3（注释行被跳过）", three["records"], 3)
    c.eq("mix 全部规范式条数", len(three["all_canonical_smiles"]), 3)

    rel = await r.pic_ok(
        "parse_structure",
        {"source": r"python\_tmp_struct\camphor.mol", "fmt": "svg"},
    )
    c.eq("相对路径 + svg 成功", rel["format"], "svg")
    c.eq("相对路径命中的文件名", Path(rel["file"]).name, "camphor.mol")

    # 粘贴文本与文件同入口：文本输入不能被当成路径
    pasted = await r.pic_ok(
        "parse_structure", {"source": "CC(=O)Oc1ccccc1C(=O)O", "fmt": "svg"}
    )
    c.eq("粘贴 SMILES input_format", pasted["input_format"], "SMILES")
    c.true("文本输入 file 为 None", pasted["file"] is None, f"file={pasted['file']!r}")

    pic = await r.pic_ok(
        "draw_structure", {"smiles": "Cn1c(=O)c2c(ncn2C)n(C)c1=O", "annotate_indices": True}
    )
    c.true("annotate_indices 成功出图", Path(pic["file"]).is_file(), f"file={pic['file']!r}")

    missing = await r.err("parse_structure", {"source": str(TMP / "does_not_exist.mol")})
    c.contains("拒答：文件不存在", missing, "读不到文件")
    # .xyz 不在结构扩展名白名单里 → 被当粘贴文本 → SMILES 也解析不了 → 同样拒答
    bad_ext = await r.err("parse_structure", {"source": r"python\_tmp_struct\bad.xyz"})
    c.contains("拒答：.xyz 当文本解析不了", bad_ext, "解析不了")
    c.contains("拒答措辞", bad_ext, "拒绝继续")
    garbage = await r.err("parse_structure", {"source": r"python\_tmp_struct\garbage.mol"})
    c.contains("拒答：内容不是 molblock", garbage, "解析不出任何分子")

    # 收尾：画反应式（冒烟里也有，回归里守一句不退化）
    rxn = await r.pic_ok("draw_reaction", {"reaction_smarts": "CC(=O)O.CCN>>CC(=O)NCC"})
    c.eq("draw_reaction 反应物数", rxn["n_reactants"], 2)
    c.eq("draw_reaction 产物数", rxn["n_products"], 1)


async def c10_chirality(r: Runner, c: Check) -> None:
    """C10 手性断言（本轮新增能力：is_chiral）。"""
    cases = [
        ("C1C[C@H]2C[C@@H]1C=C2", False, "降冰片烯：2 个真立体中心但分子整体非手性"),
        ("CC[C@@H](C)O", True, "(R)-2-丁醇：真手性"),
        ("C[C@H](O)[C@H](O)C", False, "meso-(2S,3R)-2,3-丁二醇：内消旋式 → 非手性"),
        ("CCC(C)O", None, "未定义立体中心 → 必须报无法判定，不许猜"),
    ]
    for smiles, want, why in cases:
        res = await r.json_ok("calculate_properties", {"smiles": smiles})
        ch = res["chirality"]
        c.true(
            f"is_chiral({smiles}) == {want!r} （{why}）",
            ch["is_chiral"] is want if want is not None else ch["is_chiral"] is None,
            f"got={ch['is_chiral']!r} evidence={ch.get('evidence')!r}",
        )
        if want is None:
            c.true("无法判定时给出证据文本", bool(ch.get("evidence")), "evidence 为空")
            c.true("证据里点明未定义立体中心", "未定义" in str(ch.get("evidence", "")),
                   f"evidence={ch.get('evidence')!r}")

    meso = await r.json_ok("calculate_properties", {"smiles": "C[C@H](O)[C@H](O)C"})
    c.eq("meso 体规范式（RDKit 归一为 2S,3R）", meso["canonical_smiles"], "C[C@H](O)[C@@H](C)O")


async def c11_aliases(r: Runner, c: Check) -> None:
    """C11 别名表自检：ZH_ALIASES 每一条都必须真的查得到。"""
    server = require_server_module()
    c.true("ZH_ALIASES 非空", len(server.ZH_ALIASES) > 0, "别名表是空的")
    c.note(f"别名表 {len(server.ZH_ALIASES)} 条")
    bad: list[str] = []
    for zh, en in server.ZH_ALIASES.items():
        res = await r.raw("resolve_name", {"name": zh})
        if is_err(res):
            bad.append(f"{zh}→{en}: 报错 {_short(blob_text(res), 120)}")
            continue
        data = payload(res)
        alias = data.get("alias")
        if not isinstance(alias, dict):
            bad.append(f"{zh}→{en}: alias 缺失 got={alias!r}")
            continue
        if alias.get("kind") != "本地别名表：中文名→英文通用名":
            bad.append(f"{zh}→{en}: alias.kind 不对 got={alias.get('kind')!r}")
        if alias.get("to") != en:
            bad.append(f"{zh}→{en}: alias.to={alias.get('to')!r}")
        if not data.get("cid"):
            bad.append(f"{zh}→{en}: 没有 CID")
    c.true(
        f"ZH_ALIASES 全部 {len(server.ZH_ALIASES)} 条可解析且 alias.kind 正确",
        not bad,
        "；".join(bad[:6]) + (f" …共 {len(bad)} 条坏" if len(bad) > 6 else ""),
    )

    t = await r.err("resolve_name", {"name": "CBS catalyst"})
    c.contains("歧义缩写必须拒答（错误文本含 歧义）", t, "歧义")
    zh = await r.json_ok("resolve_name", {"name": "降冰片烯"})
    c.eq("中文别名 降冰片烯 → CID", zh["cid"], 638051)
    c.eq("中文别名 resolved_name", zh["resolved_name"], "norbornene")


async def c12_anomalies(r: Runner, c: Check) -> None:
    """C12 结构异常：同位素 / 形式电荷 / 自由基。"""
    res = await r.json_ok("calculate_properties", {"smiles": "[13CH3][NH3+].[O-]C(=O)C"})
    an = res["anomalies"]
    c.eq("anomalies.isotopes", an["isotopes"], [{"atom": 0, "symbol": "C", "isotope": 13}])
    c.eq("anomalies.formal_charges 条数", len(an["formal_charges"]), 2)
    c.eq(
        "形式电荷内容（原子序号以本工具返回为准）",
        sorted((d["atom"], d["symbol"], d["charge"]) for d in an["formal_charges"]),
        sorted([(1, "N", 1), (2, "O", -1)]),
    )
    c.eq("anomalies.radicals 条数", len(an["radicals"]), 0)
    c.eq("分子净电荷归零（盐）", res["properties"]["formal_charge"], 0)

    can = await r.json_ok("calculate_properties", {"smiles": "[13CH3][NH3+].[O-]C(=O)C"})
    c.eq("calculate_properties 同位素诊断", can["diagnostics"]["isotopes"], [{"atom": 0, "isotope": 13}])
    c.eq("calculate_properties 形式电荷诊断", can["diagnostics"]["formal_charge"], 0)
    c.eq("calculate_properties 自由基电子数", can["diagnostics"]["radical_electrons"], 0)


# ── C13 反应命名（本轮新增工具的守门用例；词库 = 528 curated + 3 条补充）──

# (标签, 反应式, 期望识别名称, 期望 RXNO 编号；None = 明确"无编号")
RXN_NAMING_CASES = [
    (
        "Suzuki",
        "OB(O)c1ccccc1.BrC1=CC=CC=C1>>c1ccc(-c2ccccc2)cc1",
        "Suzuki coupling with boronic acids",
        "RXNO_0000140",
    ),
    (
        "Grignard",
        "CC[Mg]Br.CC=O>>CCC(C)O",
        "Grignard from aldehyde to alcohol",
        "RXNO_0000014",
    ),
    (
        "Fischer 酯化",
        "CC(=O)O.CCO>>CC(=O)OCC.O",
        "Esterification of Carboxylic Acids",
        None,
    ),
    ("Aldol addition", "CC=O.CC=O>>CC(O)CC=O", "Aldol addition", "RXNO_0000016"),
    ("Aldol condensation", "CC=O.CC=O>>CC=CC=O.O", "Aldol condensation", "RXNO_0000017"),
    (
        "Wittig",
        "O=Cc1ccccc1.C=P(c1ccccc1)(c1ccccc1)c1ccccc1>>"
        "C=Cc1ccccc1.O=P(c1ccccc1)(c1ccccc1)c1ccccc1",
        "Wittig reaction",
        "RXNO_0000015",
    ),
]


async def c13_reaction_naming(r: Runner, c: Check) -> None:
    """C13 反应命名：SMIRKS 结构匹配 + RXNO 按名称关键词对齐。"""
    for label, rxn, want_name, want_rxno in RXN_NAMING_CASES:
        text = await r.err("name_reaction", {"reaction": rxn}, need=False)
        c.contains(f"{label} 识别名称", text, f"**{want_name}**")
        if want_rxno is None:
            c.contains(f"{label} 明确没有 RXNO 编号", text, "未找到同名条目")
        else:
            c.contains(f"{label} RXNO 编号", text, want_rxno)

    # 词库没有的反应必须明说"没有匹配"，不许硬套一个名字
    t = await r.err(
        "name_reaction",
        {
            "reaction": "CC=O.C=P(c1ccccc1)(c1ccccc1)c1ccccc1>>"
            "CC=C.O=P(c1ccccc1)(c1ccccc1)c1ccccc1"
        },
        need=False,
    )
    c.contains("词库没有的反应明说没有匹配", t, "词库里没有匹配")


CASES: list[tuple[str, str, Callable[[Runner, Check], Awaitable[None]]]] = [
    ("C1", "阿司匹林 CID=2244 / GHS 对账", c1_aspirin),
    ("C2", "伊马替尼 CID=5291", c2_imatinib),
    ("C3", "咖啡因 CID=2519 无手性", c3_caffeine),
    ("C4", "(R)-2-丁醇 立体楔形键+atom_index:2 R", c4_r_butanol),
    ("C5", "拒答路径（查不到 / 非法 SMILES）", c5_refusals),
    ("C6", "降冰片烯 2 立体中心但非手性", c6_norbornene),
    ("C7", "CBS 歧义拒答 → 系统名命中 (S)/(R)", c7_cbs),
    ("C8", "缩写直查 AIBN/TsCl/t-BuOK", c8_abbrev),
    ("C9", "结构输入入口 .mol/.smi/粘贴文本/拒答三条", c9_structure_input),
    ("C10", "手性 is_chiral 四连（新增能力）", c10_chirality),
    ("C11", "别名表自检 + 歧义缩写拒答", c11_aliases),
    ("C12", "结构异常：同位素/电荷/自由基", c12_anomalies),
    ("C13", "反应命名（SMIRKS 匹配 + RXNO 对齐）", c13_reaction_naming),
]


async def main() -> int:
    params = StdioServerParameters(command=sys.executable, args=[str(SERVER)])
    passed = 0
    failed = 0
    lines: list[str] = []

    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = {t.name for t in (await session.list_tools()).tools}
            tool_problems: list[str] = []
            if tools != EXPECTED_TOOLS:
                tool_problems.append(
                    f"工具集合不符（应恰为 13 个）: 缺={sorted(EXPECTED_TOOLS - tools)}"
                    f" 多={sorted(tools - EXPECTED_TOOLS)}"
                )
            leaked = CHEMBL_TOOLS & tools
            if leaked:
                tool_problems.append(
                    "ChEMBL 工具默认不应注册（CHEM_MCP_ENABLE_CHEMBL 未开），"
                    f"却出现 {sorted(leaked)}"
                )
            for prob in tool_problems:
                line = f"FAIL  TOOLS {prob}"
                print(line, flush=True)
                lines.append(line)
                failed += 1
            if not tool_problems:
                print(f"TOOLS  工具表 13 个、ChEMBL 默认未注册: {sorted(tools)}", flush=True)

            runner = Runner(session)
            for cid, title, func in CASES:
                check = Check()
                try:
                    await func(runner, check)
                except Exception as exc:  # noqa: BLE001
                    check.fail(f"用例执行异常 {type(exc).__name__}: {_short(str(exc), 200)}")
                    if "-v" in sys.argv:
                        traceback.print_exc()
                if check.problems:
                    failed += 1
                    line = f"FAIL  {cid} {title}: " + " | ".join(check.problems[:4])
                    if len(check.problems) > 4:
                        line += f" | …共 {len(check.problems)} 处不符"
                else:
                    passed += 1
                    suffix = f"（{check.notes[0]}）" if check.notes else ""
                    line = f"PASS  {cid} {title}{suffix}"
                print(line, flush=True)
                lines.append(line)

    print(f"\n{passed} 项通过 / {failed} 项失败")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
