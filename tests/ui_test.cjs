const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
class Element {
  children = []; handlers = {}; textContent = ""; value = "";
  append(...children){this.children.push(...children);}
  replaceChildren(...children){this.children=children;}
  addEventListener(name,handler){this.handlers[name]=handler;}
}
const page=fs.readFileSync(process.argv[2],"utf8");
const payload=page.match(/<script id="payload" type="application\/json">([\s\S]*?)<\/script>/)[1];
const js=page.match(/<script>\n([\s\S]*?)<\/script>/)[1];
const elements=Object.fromEntries(["cards","rows","search","filter","scope","payload"].map(id=>[id,new Element()]));
elements.payload.textContent=payload;
vm.runInNewContext(js,{document:{getElementById:id=>elements[id],createElement:()=>new Element()}});
assert.equal(elements.cards.children.length,4);
assert.equal(elements.rows.children.length,12);
elements.filter.value="review";
elements.filter.handlers.change();
assert.equal(elements.rows.children.length,4);
elements.search.value="I0000004";
elements.search.handlers.input();
assert.equal(elements.rows.children.length,1);
assert.match(elements.rows.children[0].children.at(-1).textContent,/Нет ссылки на акт/);
console.log("Dashboard: loading, status filter and item filter passed.");
