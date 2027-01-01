// Run with node --test tests/link_reconnect.test.js. No network or actual credentials.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const script = fs.readFileSync(path.join(__dirname, "../assistant/web/app.html"), "utf8")
  .split("<script>")[1].split("</script>")[0];

function element() {
  return { classList: { add(){}, remove(){}, toggle(){} }, children: [],
    append(...items){ this.children.push(...items); }, remove(){ this.removed = true; },
    focus(){}, querySelectorAll(){ return []; } };
}

test("reload recovers the same job after a network failure without replaying a command", async () => {
  const requests = [], ids = {}, storage = new Map([["luon.pending", "demo"]]);
  const context = {
    document: { body: element(), getElementById: id => ids[id] ||= element(),
      createElement: element, querySelectorAll: () => [] },
    window: {}, TypeError, setTimeout: fn => fn(),
    localStorage: { getItem: () => null },
    sessionStorage: { getItem: key => storage.get(key), removeItem: key => storage.delete(key) },
    fetch: async (url, opts) => {
      requests.push([url, opts?.method || "GET"]);
      if (requests.length === 2) throw new TypeError("offline");
      return { ok: true, json: async () => url === "/api/me" ? { signed_in:true }
        : { version:3, status:"done", reply:"완료", works:[] } };
    },
  };
  vm.runInNewContext(script, context);
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(requests, [["/api/me","GET"],["/api/job?id=demo&seen=-1","GET"],
    ["/api/job?id=demo&seen=-1","GET"]]);
  assert.equal(ids.log.children.at(-1).textContent, "완료");
  assert.equal(storage.size, 0);
});
