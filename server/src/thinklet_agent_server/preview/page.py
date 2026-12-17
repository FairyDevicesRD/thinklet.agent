"""プレビューページ(HTML 1 枚。依存なし)。呼び名は textContent で出す(innerHTML は使わない)。"""

PREVIEW_STALE_S = 5  # フレームがこれより古ければ「止まっています」と出す

PAGE = """<!doctype html>
<html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>プレビュー</title>
<style>
body{font-family:sans-serif;margin:1rem;background:#111;color:#eee}
.grid{display:flex;flex-wrap:wrap;gap:1rem}
.card{width:340px;background:#222;border-radius:8px;padding:.6rem}
.card h2{font-size:1rem;margin:0 0 .3rem}
.meta{font-size:.8rem;color:#aaa;min-height:1.2em}
.view{width:100%;aspect-ratio:4/3;background:#000;display:flex;align-items:center;
justify-content:center;margin-top:.4rem}
.view img{max-width:100%;max-height:100%}
.off{color:#888}
</style></head><body>
<h1>AI の視点(会話中の映像)</h1>
<p class="meta">約 1 秒ごとに更新します。会話していないデバイスは、止まっています。</p>
<div class="grid" id="grid"></div>
<script>
const STALE = __STALE__;
const cards = new Map();
function card(id) {
  let c = cards.get(id);
  if (c) return c;
  const el = document.createElement("div"); el.className = "card";
  const h = document.createElement("h2");
  const meta = document.createElement("div"); meta.className = "meta";
  const view = document.createElement("div"); view.className = "view";
  const img = document.createElement("img"); img.alt = "";
  const off = document.createElement("span"); off.className = "off";
  off.textContent = "カメラは止まっています";
  view.append(off);
  el.append(h, meta, view);
  document.getElementById("grid").append(el);
  c = {id, h, meta, view, img, off, shown: false};
  cards.set(id, c);
  return c;
}
function show(c, on) {
  if (on && !c.shown) { c.view.replaceChildren(c.img); c.shown = true; }
  if (!on && c.shown) { c.view.replaceChildren(c.off); c.shown = false; }
}
async function tick() {
  try {
    const r = await fetch("/preview/status.json", {cache: "no-store"});
    if (!r.ok) throw new Error(r.status);
    const st = await r.json();
    for (const d of st.devices) {
      const c = card(d.id);
      c.h.textContent = d.name || d.id;
      const live = d.in_conversation && d.frame_age_s !== null && d.frame_age_s <= STALE;
      let t = d.online ? (d.in_conversation ? "会話中" : "待機中") : "未接続";
      if (d.frame_age_s !== null) t += ` / 最後のフレーム: ${Math.round(d.frame_age_s)} 秒前`;
      if (d.in_conversation && d.frame_age_s !== null && !live) t += "(止まっています)";
      c.meta.textContent = t;
      if (live) { c.img.src = "/preview/" + encodeURIComponent(d.id) + ".jpg?t=" + Date.now(); }
      show(c, live);
    }
  } catch (e) { /* 次の周期で再試行 */ }
}
tick(); setInterval(tick, 1000);
</script></body></html>
""".replace("__STALE__", str(PREVIEW_STALE_S))
