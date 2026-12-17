/**
 * build.mjs —— 把 src/*.js（ESM，可被 Node 直接测）拼成 DSH 客户端插件要的那一份 lib/client.js。
 *
 * 为什么手写而不用 esbuild/tsdown：
 *   - 官方客户端 bundle 只认「一个 factory + 四站表里的 require」，相对 import 在浏览器侧解析不了；
 *   - 本机 profile 里没有 esbuild，为了三个文件去下一整套构建链不划算。
 * 约定（改动 src 时必须遵守）：
 *   - 顶层标识符不能重名（拼完是同一个函数作用域）；
 *   - 只用 `export const/function`，不要用 `export { ... }`；
 *   - import 只允许来自 './molecule.js' / './editor.js' 这类同 bundle 内的兄弟模块（会被删掉）。
 *
 * 用法： node build.mjs
 */
import { readFileSync, writeFileSync, mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { execFileSync } from "node:child_process";

const HERE = dirname(fileURLToPath(import.meta.url));
const PKG_NAME = "dsh-chemclaw";
const ORDER = ["molecule.js", "editor.js", "board.js"];

/** 去掉 import 语句与 `export ` 关键字，保留函数/常量声明。 */
function strip(code, file) {
  const out = [];
  let inImport = false;
  for (const raw of code.split(/\r?\n/)) {
    const line = raw;
    if (inImport) {
      if (/\bfrom\s+["']/.test(line)) inImport = false;
      continue;
    }
    if (/^\s*import\b/.test(line)) {
      if (!/\bfrom\s+["']/.test(line)) inImport = true; // `import {` 开场，等 from 那一行
      continue;
    }
    if (/^\s*export\s*\{/.test(line)) {
      throw new Error(file + " 用了 `export { ... }`，build.mjs 不支持，请改成 `export const/function`。");
    }
    out.push(line.replace(/^export\s+/, ""));
  }
  return out.join("\n");
}

const bodies = ORDER.map((f) => {
  const src = readFileSync(join(HERE, "src", f), "utf8");
  return "// ── src/" + f + " " + "─".repeat(Math.max(0, 60 - f.length)) + "\n" + strip(src, f);
});

// 顶层重名检查（拼成一个作用域后重名 = SyntaxError，宁可在构建期就报出来）
const seen = new Map();
for (const f of ORDER) {
  const src = readFileSync(join(HERE, "src", f), "utf8");
  for (const m of src.matchAll(/^export\s+(?:const|function)\s+([A-Za-z_$][\w$]*)/gm)) {
    const name = m[1];
    if (seen.has(name)) throw new Error("顶层重名：`" + name + "` 同时出现在 " + seen.get(name) + " 与 " + f);
    seen.set(name, f);
  }
}

const bundle = `/**
 * lib/client.js —— 由 client/build.mjs 生成，请勿手改；改 src/*.js 后重跑 build。
 *
 * 这是 DSH 客户端插件的浏览器半：一个普通 classic script，唯一动作是向 __ModuleLoader__
 * 注册一个懒工厂（id 必须等于 package.json 的 name）。React 从浏览器模块表 require，
 * 不打包、不 CDN、不引任何 @deepseek-ai/dsh-client-* 包。
 */
window.__ModuleLoader__.load({
  id: ${JSON.stringify(PKG_NAME)},
  factory(require) {
    const React = require("react");

${bodies.join("\n\n")}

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
`;

mkdirSync(join(HERE, "..", "lib"), { recursive: true });
const outFile = join(HERE, "..", "lib", "client.js");
writeFileSync(outFile, bundle, "utf8");
execFileSync(process.execPath, ["--check", outFile], { stdio: "inherit" });
console.log("wrote " + outFile + "  (" + bundle.length + " bytes, " + bundle.split("\n").length + " lines)");
