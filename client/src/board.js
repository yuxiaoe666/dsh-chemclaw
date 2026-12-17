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

export const PANEL_ID = "chem-board";
export const PANEL_LABEL = "分子画板";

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

export function ChemBoard() {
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
export function ChemBoardGlyph(props) {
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
