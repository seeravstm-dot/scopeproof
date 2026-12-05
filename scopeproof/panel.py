"""Self-contained, read-only HTML with no external assets."""
import json

HTML = r"""<!doctype html>
<html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>ScopeProof | Пульт изменений</title>
<style>
:root{color-scheme:dark;--bg:#111311;--surface:#202520;--line:#3d4a3b;--text:#f1f7ed;--muted:#c4cfc0;--lime:#c6f178}
*{box-sizing:border-box}
body{margin:0;background:radial-gradient(ellipse at top right,#283d28,var(--bg) 50%);color:var(--text);font:16px/1.5 system-ui}
main{width:min(1150px,92%);margin:3rem auto}
small,label,p{color:var(--muted)}
header strong{font:700 14px system-ui;letter-spacing:.17em;color:var(--lime)}
h1{font-size:clamp(2rem,6vw,4.4rem);line-height:1.05;margin:.3em 0}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(165px,1fr));gap:.7rem;margin:1.2rem 0}
article,section{border:1px solid var(--line);border-radius:12px;background:var(--surface);padding:1rem}
article strong{display:block;font-size:1.65rem;overflow-wrap:anywhere}
section label{display:inline-block;margin:.3rem 1rem .8rem 0}
input,select{font:inherit;background:var(--bg);color:var(--text);border:1px solid var(--line);border-radius:8px;padding:.4rem}
.grid{overflow-x:auto}
table{width:100%;border-collapse:collapse;text-align:left}
th,td{padding:.6rem;border-bottom:1px solid var(--line)}
td:last-child{white-space:normal;min-width:9rem}
mark{color:var(--lime);background:none}
</style>
<main><header><strong>SCOPEPROOF / OFFLINE REVIEW</strong><h1>Работы выполнены.<br>А изменения согласованы?</h1>
<p>Сверка ведомости, актов и решений по изменениям. Суммы по спорным позициям не оцениваются.</p></header>
<div id="cards" class="cards"></div>
<section><h2>Позиции для проверки</h2>
<label>Поиск <input id="search" type="search" placeholder="Проект или позиция"></label>
<label>Статус <select id="filter"><option value="">Все</option><option value="uncovered">Нет покрытия</option><option value="review">Проверить</option><option value="covered">Покрыто</option></select></label>
<p id="scope" aria-live="polite"></p><div class="grid"><table><thead><tr><th>Проект</th><th>Позиция</th><th>База</th><th>Подтверждено</th><th>Допущено</th><th>Оценка</th><th>Статус / причина</th></tr></thead><tbody id="rows"></tbody></table></div></section>
</main>
<script id="payload" type="application/json">__PAYLOAD__</script>
<script>
"use strict";
const get=id=>document.getElementById(id), data=JSON.parse(get("payload").textContent);
function exact(n,digits){
 const i=BigInt(n), scale=10n**BigInt(digits);
 return (i/scale).toLocaleString("ru")+","+(i%scale).toString().padStart(digits,"0");
}
const money=n=>n===null?"—":exact(n,2)+" ₽";
const qty=(n,u)=>n===null?"—":exact(n,3)+(u?" "+u:"");
const labels={covered:"Покрыто",uncovered:"Нет покрытия",review:"Проверить",
  conflicting_baseline:"Две версии базы",conflicting_work:"Разные версии акта",missing_work_evidence:"Нет ссылки на акт",
  conflicting_revision:"Конфликт редакций",conflicting_approval:"Конфликт решений",
  missing_baseline:"Нет базовой позиции",invalid_approval_timeline:"Несогласованные даты",order_item_changed:"В заявке менялась позиция"};
function node(tag,value){const e=document.createElement(tag);e.textContent=value;return e}
for(const [label,value] of [["Позиций",data.summary.items],["Без покрытия",data.summary.uncovered],
  ["На проверку",data.summary.review],["Не покрыто по базовой ставке",money(data.summary.uncovered_value_minor)]]){
  const card=node("article","");card.append(node("strong",value.toLocaleString("ru")),node("span",label));get("cards").append(card);
}
function render(){
 const q=get("search").value.trim().toLowerCase(), filter=get("filter").value;
 const result=data.items.filter(r=>(!filter||filter===r.status)&&(!q||(r.project+" "+r.item).toLowerCase().includes(q)));
 const rows=get("rows");rows.replaceChildren();
 for(const r of result){
   const tr=node("tr","");
   for(const value of [r.project,r.item,qty(r.baseline_qty_milli,r.unit),qty(r.evidenced_work_qty_milli,r.unit),
      qty(r.approved_extra_qty_milli,r.unit),money(r.uncovered_value_minor),
      [labels[r.status],...r.flags.map(v=>labels[v]||v)].join(" · ")]){
      tr.append(node("td",value));
   }
   rows.append(tr);
 }
 get("scope").textContent="Дата среза: "+data.as_of+" · Показано "+result.length+
    " из "+data.items.length+" строк предпросмотра. Полная выгрузка доступна в JSON.";
}
get("search").addEventListener("input",render);get("filter").addEventListener("change",render);render();
</script></html>"""

def render(report, limit=250):
    rank = {"review": 1, "uncovered": 0, "covered": 2}
    data = {"as_of": report["as_of"], "summary": dict(report["summary"])}
    data["summary"]["uncovered_value_minor"] = str(data["summary"]["uncovered_value_minor"])
    subset = sorted(report["items"], key=lambda r: (
        rank[r["status"]], -(r["uncovered_value_minor"] or 0), r["project"], r["item"]))[:limit]
    exact_fields = {"baseline_qty_milli", "evidenced_work_qty_milli", "approved_extra_qty_milli", "uncovered_value_minor"}
    data["items"] = [{k: str(v) if k in exact_fields and v is not None else v for k,v in entry.items()}
                     for entry in subset]
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", r"\u003c")
    return HTML.replace("__PAYLOAD__", payload)
