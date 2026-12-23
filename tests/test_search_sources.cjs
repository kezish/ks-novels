"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const source = fs.readFileSync(path.join(__dirname, "../web/app.js"), "utf8");

class FakeElement {
  constructor(tag="div") {
    this.tagName = tag.toLowerCase();
    this.children = [];
    this.listeners = {};
    this.classList = {toggle(){},add(){},remove(){}};
    this.textContent = "";
    this.value = "";
    this.disabled = false;
    this.hidden = false;
    this.dataset = {};
    this.style = {};
    this.checked = false;
  }
  append(...children) { this.children.push(...children); }
  after() {}
  replaceChildren(...children) { this.children = children; }
  addEventListener(name, fn) { this.listeners[name] = fn; }
  matches(selector) { return selector === 'input[type="checkbox"]' && this.tagName === "input" && this.type === "checkbox"; }
  querySelectorAll(selector) {
    const inputs=this.children.flatMap(c=>c.children||[]).filter(c=>c.tagName==="input");
    if (selector==="input") return inputs;
    if (selector==="input:checked") return inputs.filter(c=>c.checked);
    return [];
  }
  showModal() { this.open = true; }
  close() { this.open = false; this.listeners.close?.(); }
  click() { return this.onclick?.(); }
}

async function initialize() {
  const ids = [
    "#submit-form","#links","#message","#batches","#folder-actions",
    "#save-hint","#submit","#queue-only","#refresh","#save-all",
    "#search-page","#queue-page","#heading","#sourcekit-panel",
    "#search-sources","#search-results","#search-status","#search-submit",
    "#source-dialog","#source-summary","#selected-count","#toggle-all",
    "#open-sources","#source-close","#source-done","#search-activity",
    "#result-count","#search-category","#search-order","#filter-note",
    "#sourcekit-search","#search-keyword","#search-fallback"
  ];
  const nodes=Object.fromEntries(ids.map(id=>[id,new FakeElement()]));
  const siteNames = {
    sk_shuku52:"52书库", sk_jiujiu:"久久小说", sk_ixdzs:"爱下电子书"
  };
  nodes["#search-keyword"].value="重生";
  nodes["#search-order"].value="newest";
  const searches=[];
  const fetch=async (url,options={}) => {
    let payload;
    if(url==="/api/batches") payload={batches:[]};
    else if(url==="/api/sourcekit/sources") payload={enabled:true,sites:siteNames};
    else if(url==="/api/sourcekit/search"){
      const request=JSON.parse(options.body);
      searches.push(request);
      payload={results:[],statuses:Object.fromEntries(request.sites.map(id=>[id,{state:"completed",count:0,next_page:null}]))};
    }else throw Error("Unexpected fetch "+url);
    return {ok:true,json:async()=>payload};
  };
  nodes["#sourcekit-search"].requestSubmit=()=>nodes["#sourcekit-search"].listeners.submit({
    preventDefault(){}
  });
  const window={addEventListener(){},scrollTo(){},location:{pathname:"/"}};
  const document={
    hidden:false,
    querySelector:sel=>nodes[sel]||null,
    querySelectorAll:()=>[],
    createElement:tag=>new FakeElement(tag),
    createTextNode:text=>({textContent:text})
  };
  const context=vm.createContext({
    window,document,fetch,location:{hash:""},
    setInterval(){},setTimeout,clearTimeout,
    Date,Map,Set,URLSearchParams
  });
  vm.runInContext(source,context,{filename:"web/app.js"});
  await new Promise(resolve=>setImmediate(resolve));
  const inputs=()=>nodes["#search-sources"].querySelectorAll("input");
  assert.equal(inputs().length,3);
  return {nodes,searches,inputs,flush:()=>new Promise(resolve=>setImmediate(resolve))};
}

test("first tap on ixdzs from all sources isolates it, applies to existing search and shows its name",async()=>{
  const ui=await initialize();
  await ui.nodes["#sourcekit-search"].requestSubmit();
  assert.deepEqual(Array.from(ui.searches.at(-1).sites),["sk_shuku52","sk_jiujiu","sk_ixdzs"]);
  const ixdzs=ui.inputs().find(x=>x.value==="sk_ixdzs");
  ixdzs.checked=false; // native checkbox state after click
  ui.nodes["#search-sources"].listeners.change({target:ixdzs});
  assert.deepEqual(ui.inputs().filter(x=>x.checked).map(x=>x.value),["sk_ixdzs"]);
  assert.equal(ui.nodes["#source-summary"].textContent,"爱下电子书");
  ui.nodes["#source-done"].click();
  await ui.flush();
  assert.deepEqual(Array.from(ui.searches.at(-1).sites),["sk_ixdzs"]);
  assert.equal(ui.searches.length,2);
});

test("secondary selections remain multi-select and closing the panel applies them",async()=>{
  const ui=await initialize();
  const options=ui.inputs();
  const ixdzs=options.find(x=>x.value==="sk_ixdzs");
  ixdzs.checked=false;
  ui.nodes["#search-sources"].listeners.change({target:ixdzs});
  const jiujiu=options.find(x=>x.value==="sk_jiujiu");
  jiujiu.checked=true;
  ui.nodes["#search-sources"].listeners.change({target:jiujiu});
  assert.deepEqual(options.filter(x=>x.checked).map(x=>x.value),["sk_jiujiu","sk_ixdzs"]);
  await ui.nodes["#sourcekit-search"].requestSubmit();
  ui.nodes["#source-close"].click();
  await ui.flush();
  assert.equal(ui.searches.length,1); // no duplicate search for unchanged selection
  ui.nodes["#toggle-all"].click();
  assert.equal(options.filter(x=>x.checked).length,3);
  ui.nodes["#source-done"].click();
  await ui.flush();
  assert.equal(ui.searches.length,2);
  assert.equal(ui.searches.at(-1).sites.length,3);
});
