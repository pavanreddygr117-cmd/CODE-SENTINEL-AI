// Optional UI smoke test. Needs: npm install jsdom ; server running on BASE (default http://127.0.0.1:8765)
import { JSDOM } from "jsdom";
const BASE = process.env.BASE || "http://127.0.0.1:8765";
const html = await (await fetch(BASE + "/")).text();
const js = await (await fetch(BASE + "/script.js")).text();
let failed = 0;
const check = (name, ok) => { console.log((ok ? "PASS " : "FAIL ") + name); if (!ok) failed++; };

async function open(hash) {
  const dom = new JSDOM(html.replace('<script src="script.js"></script>', ""), { url: BASE + "/" + hash, runScripts: "outside-only", pretendToBeVisual: true });
  dom.window.fetch = (u, o) => fetch(new URL(u, BASE), o);
  dom.window.confirm = () => true;
  dom.window.eval(js);
  await new Promise((r) => setTimeout(r, 1500));
  return dom.window.document;
}
const text = (d) => d.getElementById("main").textContent;

let d = await open("#overview");
check("overview shows stat cards", d.querySelectorAll(".stat").length === 6 && /Files reviewed/.test(text(d)));
check("overview numbers are non-zero after seed", [...d.querySelectorAll(".stat .n")].some((n) => Number(n.textContent) > 0));
check("nav highlights overview", d.querySelector("#nav a.active").dataset.view === "overview");
d = await open("#upload");
check("upload view has textarea, file input and AI toggle", d.querySelector("textarea") && d.querySelector("input[type=file]") && d.querySelector("#useai"));
d = await open("#review");
check("review view lists findings and shows explanation panel", d.querySelectorAll(".finding").length > 0 && d.querySelector(".detail h2"));
check("review view shows suggested fix as text (no HTML injection)", !d.querySelector(".detail script"));
d = await open("#bugs");
check("bug reports table has rows", d.querySelectorAll("tbody tr.clickable").length > 0);
check("bug report filters present", d.querySelectorAll("select").length === 2 && d.querySelector("input[type=search]"));
d = await open("#history");
check("history lists reviews with PDF/JSON links", d.querySelectorAll("tbody tr.clickable").length > 0 && d.querySelector("a[href*='format=pdf']"));
d = await open("#github");
check("github view shows webhook url and connect form", /\/api\/github\/webhook/.test(text(d)) && d.querySelector("#repo"));
d = await open("#settings");
check("settings lists the four analysis tools", ["pylint", "bandit", "semgrep", "eslint"].every((t) => text(d).includes(t)));
d = await open("#nope");
check("unknown route falls back to overview", d.querySelector("#nav a.active").dataset.view === "overview");
process.exit(failed ? 1 : 0);
