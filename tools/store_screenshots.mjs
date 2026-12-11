// Screenshots of the Odoo Apps page (static/description/*.png): headless Chrome driven through the DevTools
// protocol, on a local demo database filled by store_seed.py (fictitious companies). See the README.
//   node tools/store_screenshots.mjs http://localhost:8070 trustera_store trustera/static/description
// The local demo database only: it signs in as admin/admin, the default of a fresh database.
import { spawn } from "node:child_process";
import { mkdirSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const [base, db, outDir] = process.argv.slice(2);
const CHROME = "C:/Program Files/Google/Chrome/Application/chrome.exe";
const PORT = 9333;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
mkdirSync(outDir, { recursive: true });

// Session of the local demo database (default admin of a fresh database).
const auth = await fetch(`${base}/web/session/authenticate`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ jsonrpc: "2.0", params: { db, login: "admin", password: "admin" } }),
});
const sessionId = /session_id=([^;]+)/.exec(auth.headers.get("set-cookie") || "")?.[1];
if (!sessionId) throw new Error("login failed");

const cookie = `session_id=${sessionId}`;
const rpc = async (model, method, args, kwargs = {}) => {
    const res = await fetch(`${base}/web/dataset/call_kw`, {
        method: "POST",
        headers: { "Content-Type": "application/json", Cookie: cookie },
        body: JSON.stringify({ jsonrpc: "2.0", params: { model, method, args, kwargs } }),
    });
    const body = await res.json();
    if (body.error) throw new Error(body.error.data?.message || body.error.message);
    return body.result;
};
const idOf = async (model, domain) => (await rpc(model, "search", [domain], { limit: 1 }))[0];
const brightwave = await idOf("res.partner", [["name", "=", "Brightwave Logistics"]]);
const northgate = await idOf("res.partner", [["name", "=", "Northgate Trading"]]);
const invoice = await idOf("account.move", [["partner_id", "=", northgate], ["state", "=", "draft"]]);
if (!brightwave || !northgate || !invoice) throw new Error("demo data missing: run store_seed.py first");

const profile = mkdtempSync(join(tmpdir(), "trustera-shots-"));
const chrome = spawn(CHROME, [
    "--headless=new", `--remote-debugging-port=${PORT}`, `--user-data-dir=${profile}`,
    "--hide-scrollbars", "--force-device-scale-factor=1", "--lang=en-US", "about:blank",
], { stdio: "ignore" });

let target;
for (let i = 0; i < 50 && !target; i++) {
    await sleep(200);
    try {
        const list = await (await fetch(`http://127.0.0.1:${PORT}/json/list`)).json();
        target = list.find((t) => t.type === "page");
    } catch {}
}
const ws = new WebSocket(target.webSocketDebuggerUrl);
await new Promise((r) => ws.addEventListener("open", r, { once: true }));
let id = 0;
const pending = new Map();
ws.addEventListener("message", (e) => {
    const msg = JSON.parse(e.data);
    if (msg.id && pending.has(msg.id)) {
        pending.get(msg.id)(msg);
        pending.delete(msg.id);
    }
});
const send = (method, params = {}) =>
    new Promise((resolve, reject) => {
        const n = ++id;
        pending.set(n, (msg) => (msg.error ? reject(new Error(`${method}: ${msg.error.message}`)) : resolve(msg.result)));
        ws.send(JSON.stringify({ id: n, method, params }));
    });
const evaluate = async (expression) =>
    (await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true })).result.value;
const waitFor = async (selector, timeout = 40000) => {
    for (let t = 0; t < timeout; t += 250) {
        if (await evaluate(`!!document.querySelector(${JSON.stringify(selector)})`)) return;
        await sleep(250);
    }
    const where = await evaluate(`location.href + " :: " + document.body.innerText.slice(0, 200)`);
    throw new Error(`timeout waiting for ${selector} on ${where}`);
};
const click = (selector) => evaluate(`document.querySelector(${JSON.stringify(selector)}).click()`);
const clickText = (selector, text) =>
    evaluate(`[...document.querySelectorAll(${JSON.stringify(selector)})].find(e => e.textContent.trim() === ${JSON.stringify(text)}).click()`);

await send("Page.enable");
await send("Network.enable");
await send("Network.setCookie", { name: "session_id", value: sessionId, domain: "localhost", path: "/" });

async function shot(name, { width = 1600, height = 900, url, ready, before, settle = 1500 }) {
    await send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile: false });
    if (url) await send("Page.navigate", { url: base + url });
    if (ready) await waitFor(ready);
    // The onboarding tour pointer of Odoo is not part of the product.
    await evaluate(`(() => { if (document.getElementById("shot-css")) return; const s = document.createElement("style");
        s.id = "shot-css"; s.textContent = ".o_tour_pointer { display: none !important; } .highlighter { background: none !important; }"; document.head.append(s); })()`);
    if (before) await before();
    await sleep(settle);
    const { data } = await send("Page.captureScreenshot", { format: "png" });
    writeFileSync(join(outDir, `${name}.png`), Buffer.from(data, "base64"));
    console.log("saved", name);
}

try {
    await shot("main_screenshot", {
        height: 720, url: `/odoo/action-account.res_partner_action_customer/${brightwave}`, ready: ".o_trustera_gauge", settle: 2500,
    });
    await shot("screenshot_sanctions", {
        height: 1180, url: `/odoo/action-account.res_partner_action_customer/${northgate}`, ready: ".o_trustera_gauge",
        before: async () => {
            await clickText(".o_notebook .nav-link", "Trustera");
            await waitFor(".o_notebook .tab-pane.active .o_field_one2many");
        },
        settle: 2500,
    });
    await shot("screenshot_invoice", {
        url: `/odoo/action-account.action_move_out_invoice_type/${invoice}`, ready: ".o_trustera_banner .alert",
    });
    await shot("screenshot_confirmation", {
        before: async () => {
            await click("button[name='action_trustera_post']");
            await waitFor(".modal .o_form_view");
        },
    });
    await shot("screenshot_history", {
        url: `/odoo/action-account.res_partner_action_customer/${brightwave}`, ready: "button[name='action_trustera_history']",
        before: async () => {
            await click("button[name='action_trustera_history']");
            await waitFor(".o_graph_renderer canvas");
        },
    });
    await shot("screenshot_settings", {
        height: 640, url: "/odoo/settings#account", ready: ".o_searchview_input, .o_setting_search input, input[placeholder='Search...']",
        before: async () => {
            await evaluate(`(() => { const i = document.querySelector(".o_searchview_input, .o_setting_search input, input[placeholder='Search...']");
                i.focus(); i.value = "Trustera"; i.dispatchEvent(new Event("input", { bubbles: true })); })()`);
            await sleep(1000);
        },
    });
} finally {
    ws.close();
    chrome.kill();
}
