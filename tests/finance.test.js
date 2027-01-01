const test=require("node:test"),assert=require("node:assert/strict"),vm=require("node:vm");
const source=require("node:fs").readFileSync(require("node:path").join(__dirname,"../assistant/web/finance.html"),"utf8").split("<script>")[1].split("</script>")[0];
function screen(){
 const ids={}, flags=new Set(),ranges=[7,30].map(days=>new Element(days));
 function Element(days){
   return {style:{},dataset:{days},children:[],append(x){this.children.push(x)},
    setAttribute(k,v){this[k]=v},click(){this.onclick()},replaceChildren(...items){this.children=items;this.value=items[0]?.value},
    querySelectorAll(){return this.children.slice()},remove(){ids.graph.children=ids.graph.children.filter(x=>x!==this)}}
 }
 const document={body:{classList:{toggle(k){if(flags.has(k))return !flags.delete(k);flags.add(k);return true},contains:k=>flags.has(k)}},
 getElementById:id=>ids[id]??=new Element(),createElement:()=>new Element(),querySelectorAll:()=>ranges};
 const ctx={document,Option:function(label,value){this.value=value}};
 vm.runInNewContext(source,ctx);
 return {ids,ranges,flags,...ctx}
}
test("time windows, exact amounts, selection and escape",()=>{
 const {ids,ranges,flags,document}=screen();
 assert.equal(ids.graph.children.length,7);assert.match(ids.delta.textContent,/1\.46%/);
 assert.equal(ids.dates.children.length,7);assert.equal(ids.axis.children[0].textContent,"1,260만");
 assert.match(ids.weight.textContent,/74\.5%/);
 ranges[1].click();assert.equal(ids.graph.children.length,30);
 ids.graph.children[0].click();assert.match(ids.read.textContent,/11,720,000/);
 ids.zoom.click();ids.size.click();document.onkeydown({key:"Escape"});assert.deepEqual([...flags],["large"])
});
test("no invented balance, prior day, time series or source strings",()=>{
 const {ids,load}=screen();
 load({as_of:"2026-12-31T16:00:00+09:00",accounts:[{currency:"USD",cash:0,name:"secret",total:50},{currency:"KRW"}]});
 assert.equal(ids.cash.textContent,"0 USD");assert.equal(ids.delta.textContent,"확인 불가");assert(ids.plot.hidden);
 ids.account.value=1;ids.account.onchange();assert.equal(ids.total.textContent,"확인 불가");
 assert.throws(()=>load({as_of:"2026-12-31T16:00:00+09:00",accounts:[{currency:"secret"}]}));
 ids.reset.click();assert.equal(ids.total.textContent,"12,480,000원");
});
