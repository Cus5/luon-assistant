// Run with node --test tests/link_mobile.test.js. A fake page and a fake PC: no network, no real data.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const script = fs.readFileSync(path.join(__dirname, "../assistant/web/app.html"), "utf8")
  .split("<script>")[1].split("</script>")[0];

class El {
  constructor(tag) {
    this.tag = tag; this.children = []; this.parent = null; this.className = ""; this.text = "";
    const names = () => new Set(this.className.split(" ").filter(Boolean));
    const write = set => { this.className = [...set].join(" "); };
    this.classList = {
      add: (...list) => { const set = names(); list.forEach(name => set.add(name)); write(set); },
      remove: (...list) => { const set = names(); list.forEach(name => set.delete(name)); write(set); },
      toggle: (name, on) => { const set = names(); (on ?? !set.has(name)) ? set.add(name) : set.delete(name); write(set); },
      contains: name => names().has(name),
    };
  }
  get textContent() { return this.text + this.children.map(child => child.textContent).join(""); }
  set textContent(value) { this.children.forEach(child => { child.parent = null; }); this.children = []; this.text = String(value); }
  get isConnected() { return this.parent ? this.parent.isConnected : !!this.root; }
  append(...items) { for (const item of items) { item.remove(); item.parent = this; this.children.push(item); } }
  remove() { if (this.parent) this.parent.children = this.parent.children.filter(child => child !== this); this.parent = null; }
  focus() {}
  all(check = () => true) { return this.children.flatMap(child => [...(check(child) ? [child] : []), ...child.all(check)]); }
  querySelectorAll(tag) { return this.all(child => child.tag === tag); }
  click() { assert.ok(!this.disabled, "disabled button clicked"); return this.onclick?.({ target: this, preventDefault() {} }); }
}

const ME = { signed_in: true, name: "루온", session: "s1", boot: "b1" };
const settle = async () => { for (let i = 0; i < 30; i++) await new Promise(resolve => setImmediate(resolve)); };

// pc(url, body) → [status, data] or a promise of it. pc.me is what /api/me answers. net.down cuts the line.
async function open({ storage = new Map(), pc = () => [404, {}], down = false, me = ME, secure = true, standalone = false } = {}) {
  const ids = {}, timers = [], net = { down, me, requests: [] };
  const make = tag => new El(tag);
  const body = make("body"), head = make("head");
  body.root = head.root = true;
  const listeners = {};
  const document = {
    body, head, hidden: false, createElement: make, querySelectorAll: () => [],
    getElementById: id => {
      if (!ids[id]) { ids[id] = make("div"); ids[id].root = true; }
      return ids[id];
    },
    addEventListener: (type, fn) => { listeners["doc:" + type] = fn; },
  };
  const window = {
    isSecureContext: secure, addEventListener: (type, fn) => { listeners[type] = fn; },
    matchMedia: () => ({ matches: standalone }),
  };
  const context = {
    document, window, TypeError, console,
    setTimeout: (fn, ms) => { timers.push({ fn, ms }); return timers.length; }, clearTimeout: () => {},
    AbortController: class { constructor() { this.signal = {}; } abort() {} },
    localStorage: { getItem: () => null, setItem() {} },
    sessionStorage: {
      getItem: key => storage.has(key) ? storage.get(key) : null,
      setItem: (key, value) => { storage.set(key, String(value)); }, removeItem: key => { storage.delete(key); },
    },
    fetch: async (url, options = {}) => {
      const sent = options.body ? JSON.parse(options.body) : undefined;
      net.requests.push({ url, method: options.method || "GET", body: sent });
      if (net.down) throw new TypeError("offline");
      const [status, data] = url === "/api/me" ? [200, net.me] : await pc(url, sent, net);
      return { ok: status < 400, status, json: async () => data };
    },
  };
  vm.runInNewContext(script, context);
  await settle();
  const $ = id => document.getElementById(id);
  const page = {
    $, net, storage, timers, listeners, head,
    log: $("log"),
    texts: () => $("log").children.map(child => child.textContent),
    kinds: () => $("log").children.map(child => child.className),
    button: (label, root = $("log")) => root.all(child => child.tag === "button" && child.text === label).at(-1),
    asks: () => net.requests.filter(request => request.url === "/api/ask"),
    queue: () => JSON.parse(storage.get("luon.queue") || "[]"),
    async say(text) { $("text").value = text; $("talk").onsubmit({ preventDefault() {} }); await settle(); },
    async tap(label, root) {
      const found = page.button(label, root);
      assert.ok(found, `no button "${label}" in ${JSON.stringify(page.texts())}`);
      found.click();
      await settle();
    },
    // 기다리던 타이머를 모두 울린다. 새로 생긴 타이머는 다음 차례에 울린다.
    async tick() { for (const timer of timers.splice(0)) timer.fn(); await settle(); },
  };
  return page;
}

// 요청 번호마다 한 번만 실행하는 가짜 PC.
function fakePc({ states = [{ version: 1, status: "done", stage: "done", reply: "끝.", works: [] }] } = {}) {
  const pc = { ran: [], keys: new Map(), answers: [], cancels: [] };
  pc.handle = (url, body) => {
    if (url === "/api/ask") {
      if (pc.keys.has(body.key)) return [200, { job: pc.keys.get(body.key), duplicate: true }];
      const job = "job" + (pc.ran.length + 1);
      pc.keys.set(body.key, job);
      pc.ran.push(body.text);
      return [200, { job, duplicate: false }];
    }
    if (url.startsWith("/api/job")) {
      const seen = Number(new URL(url, "http://pc").searchParams.get("seen"));
      const next = states.find(state => state.version > seen);
      return next ? [200, next] : new Promise(() => {});
    }
    if (url === "/api/cancel") { pc.cancels.push(body.job); return [200, { ok: true }]; }
    if (url === "/api/logout") { pc.left = body; return [200, { ok: true }]; }
    return [404, { error: "없는 주소입니다." }];
  };
  return pc;
}

test("nothing waits unless the user chooses it, and a chosen request is sent once after the PC returns", async () => {
  const pc = fakePc();
  const page = await open({ pc: pc.handle });
  page.net.down = true;
  await page.say("보고서 써 줘");
  await page.say("메일 보내 줘");
  assert.equal(page.asks().length, 2);
  assert.equal(page.storage.has("luon.queue"), false, "an unanswered offer must not be stored");
  assert.equal(page.$("linkState").hidden, false);

  // 두 번째 것만 고른다. 첫 번째 것은 보내지 않기.
  const offers = page.log.children.filter(child => child.className === "hold");
  assert.equal(offers.length, 2);
  await page.tap("보내지 않기", offers[0]);
  await page.tap("연결되면 보내기", offers[1]);
  const [item] = page.queue();
  assert.deepEqual([page.queue().length, item.text, item.session, item.boot], [1, "메일 보내 줘", "s1", "b1"]);
  assert.equal(item.key, page.asks()[1].body.key, "the stored request keeps the number it was first sent with");
  assert.match(item.key, /^[0-9a-f]{36}$/);
  assert.notEqual(page.asks()[0].body.key, item.key);

  // 끊긴 동안에는 연결만 살핀다. 명령을 다시 보내지 않는다.
  for (let i = 0; i < 4; i++) await page.tick();
  assert.equal(page.asks().length, 2);
  assert.ok(page.net.requests.filter(request => request.url === "/api/me").length >= 4);

  page.net.down = false;
  await page.tick();
  assert.equal(page.asks().length, 3);
  assert.deepEqual(page.asks()[2].body, { text: "메일 보내 줘", key: item.key });
  assert.deepEqual(pc.ran, ["메일 보내 줘"]);
  assert.equal(page.storage.has("luon.queue"), false);
  assert.equal(page.storage.has("luon.pending"), false);
  assert.equal(page.$("linkState").hidden, true);
  assert.deepEqual(page.texts().slice(-2), ["메일 보내 줘", "끝."]);
  assert.ok(page.texts().includes("보내지 않았어요."));

  // 다 보낸 뒤에는 더 살피지 않는다.
  const before = page.net.requests.length;
  for (let i = 0; i < 3; i++) await page.tick();
  assert.equal(page.net.requests.length, before);
});

test("a request whose answer was lost is not run twice", async () => {
  const pc = fakePc();
  let lose = true;
  const page = await open({ pc: (url, body, net) => {
    const answer = pc.handle(url, body);
    if (url === "/api/ask" && lose) { lose = false; net.down = true; throw new TypeError("answer lost"); }
    return answer;
  } });
  await page.say("파일 정리해 줘");
  assert.deepEqual(pc.ran, ["파일 정리해 줘"], "the PC got it, the phone did not hear back");
  await page.tap("연결되면 보내기");
  page.net.down = false;
  await page.tick();
  assert.deepEqual(pc.ran, ["파일 정리해 줘"]);
  assert.equal(page.asks().length, 2);
  assert.equal(page.asks()[0].body.key, page.asks()[1].body.key);
  assert.ok(page.texts().some(text => text.includes("다시 실행하지 않고")));
  assert.equal(page.texts().at(-1), "끝.");
  assert.equal(page.storage.has("luon.queue"), false);
});

test("a waiting request can be cancelled and is then never sent", async () => {
  const pc = fakePc();
  const page = await open({ pc: pc.handle, down: false });
  page.net.down = true;
  await page.say("지워 줘");
  await page.tap("연결되면 보내기");
  assert.equal(page.queue().length, 1);
  await page.tap("대기 취소");
  assert.equal(page.storage.has("luon.queue"), false);
  assert.ok(page.texts().at(-1).includes("대기를 취소했어요"));
  page.net.down = false;
  for (let i = 0; i < 3; i++) await page.tick();
  assert.deepEqual(pc.ran, []);
  assert.equal(page.asks().length, 1);
});

test("after a reload the waiting requests are shown again and still sent only once", async () => {
  const pc = fakePc();
  const storage = new Map([
    ["luon.queue", JSON.stringify([{ key: "a".repeat(36), text: "첫째", session: "s1", boot: "b1" }, { key: "b".repeat(36), text: "둘째", session: "s1", boot: "b1" }])],
    ["luon.link", JSON.stringify({ session: "s1", boot: "b1" })],
  ]);
  const page = await open({ storage, pc: pc.handle, down: true });
  assert.equal(page.$("login").hidden, true, "the waiting list is shown, not the login screen");
  assert.equal(page.$("linkState").hidden, false);
  assert.equal(page.log.children.filter(child => child.className === "hold").length, 2);
  assert.equal(page.asks().length, 0);
  page.net.down = false;
  await page.tick();
  assert.deepEqual(pc.ran, ["첫째", "둘째"]);
  assert.deepEqual(page.asks().map(request => request.body.key), ["a".repeat(36), "b".repeat(36)]);
  assert.equal(storage.has("luon.queue"), false);
});

for (const [name, me, words] of [
  ["a different login", { ...ME, session: "s2" }, "로그인이 바뀌어"],
  ["a restarted PC program", { ...ME, boot: "b2" }, "다시 켜져서"],
]) {
  test(`${name} is never sent to automatically`, async () => {
    const pc = fakePc();
    const page = await open({ pc: pc.handle });
    page.net.down = true;
    await page.say("송금 메모 남겨 줘");
    await page.tap("연결되면 보내기");
    page.net.down = false;
    page.net.me = me;
    for (let i = 0; i < 3; i++) await page.tick();
    assert.deepEqual(pc.ran, []);
    assert.equal(page.asks().length, 1);
    assert.equal(page.queue()[0].hold, name === "a different login" ? "session" : "boot");
    assert.ok(page.texts().at(-1).includes(words));
    // 사용자가 다시 골라야만 보낸다.
    await page.tap("지금 보내기");
    assert.deepEqual(pc.ran, ["송금 메모 남겨 줘"]);
    assert.equal(page.storage.has("luon.queue"), false);
  });
}

test("a signed-out phone keeps the list but sends nothing", async () => {
  const pc = fakePc();
  const page = await open({ pc: pc.handle });
  page.net.down = true;
  await page.say("나중에 할 일");
  await page.tap("연결되면 보내기");
  page.net.down = false;
  page.net.me = { signed_in: false, name: "루온" };
  for (let i = 0; i < 3; i++) await page.tick();
  assert.equal(page.$("login").hidden, false);
  assert.deepEqual(pc.ran, []);
  assert.equal(page.queue().length, 1);
});

test("at most five requests wait, and only what the PC refuses for good is dropped", async () => {
  const pc = fakePc();
  const page = await open({ pc: pc.handle });
  page.net.down = true;
  for (let n = 1; n <= 6; n++) {
    await page.say(`요청 ${n}`);
    if (n <= 5) await page.tap("연결되면 보내기");
  }
  assert.equal(page.queue().length, 5);
  assert.ok(page.texts().at(-1).includes("모두 찼어요"));
  assert.equal(page.button("연결되면 보내기"), undefined);

  // PC가 바쁘다고 하면(429) 남겨 두고, 이미 처리했다고 하면(409) 지운다.
  const refusals = [[429, { error: "PC에서 기다리는 요청이 너무 많아요." }], [409, { error: "이미 PC에서 처리한 요청이에요.", duplicate: true }]];
  const busy = await open({ storage: page.storage, pc: url => url === "/api/ask" ? refusals.shift() || [200, { job: "x" }] : new Promise(() => {}) });
  assert.equal(busy.asks().length, 3);
  assert.deepEqual(busy.queue().map(item => [item.text, item.hold]), [["요청 1", "full"], ["요청 4", undefined], ["요청 5", undefined]]);
  assert.equal(busy.storage.get("luon.pending"), "x");  // 세 번째 것은 PC가 받았다
});

test("progress steps are shown in order and only a request that has not started can be cancelled", async () => {
  const states = [
    { version: 1, status: "working", stage: "queued", steps: [{ stage: "queued" }], works: [] },
    { version: 2, status: "working", stage: "tool", activity: "write_report", works: [],
      steps: [{ stage: "queued" }, { stage: "thinking" }, { stage: "tool", name: "write_report", count: 2 }, { stage: "tool", name: "unknown_tool" }] },
  ];
  const pc = fakePc({ states: [states[0]] });
  const page = await open({ pc: pc.handle });
  await page.say("보고서 써 줘");
  let trail = page.log.children.at(-1);
  assert.equal(trail.className, "trail");
  assert.deepEqual(trail.all(child => child.tag === "li").map(li => [li.className, li.text]),
    [["now", "PC가 다른 일을 하고 있어요. 차례를 기다리는 중…"]]);
  assert.equal(page.$("state").text, "PC가 다른 일을 하고 있어요. 차례를 기다리는 중…");
  await page.tap("보내기 취소");
  assert.deepEqual(pc.cancels, ["job1"]);

  const working = fakePc({ states: [states[1]] });
  const second = await open({ pc: working.handle });
  await second.say("보고서 써 줘");
  trail = second.log.children.at(-1);
  assert.deepEqual(trail.all(child => child.tag === "li").map(li => [li.className, li.text]), [
    ["done", "PC에 전달됨"], ["done", "생각하는 중"], ["done", "문서를 쓰는 중 (2번)"], ["now", "일하는 중…"]]);
  assert.equal(second.button("보내기 취소"), undefined);
});

test("a cancelled request ends with a note, not an answer", async () => {
  const pc = fakePc({ states: [{ version: 1, status: "done", stage: "cancelled", reply: "시작하기 전에 취소했어요.", works: [], steps: [] }] });
  const page = await open({ pc: pc.handle });
  await page.say("하지 마");
  assert.deepEqual([page.kinds().at(-1), page.texts().at(-1)], ["note", "시작하기 전에 취소했어요."]);
  assert.equal(page.storage.has("luon.pending"), false);
});

test("a page from before this update still works with a PC that sends no steps", async () => {
  const pc = fakePc({ states: [{ version: 1, status: "working", activity: "design_3d", works: [] }] });
  const page = await open({ pc: pc.handle, me: { signed_in: true, name: "루온" } });
  await page.say("컵 만들어 줘");
  assert.deepEqual(page.log.children.at(-1).all(child => child.tag === "li").map(li => li.text), ["3D 모델을 만드는 중…"]);
});

test("a dropped line during a job keeps the handle and resumes without sending the command again", async () => {
  const pc = fakePc();
  let cut = false;
  const page = await open({ pc: (url, body, net) => {
    if (cut && url.startsWith("/api/job")) { net.down = true; throw new TypeError("cut"); }
    return pc.handle(url, body);
  } });
  cut = true;
  await page.say("오래 걸리는 일");
  for (let i = 0; i < 6; i++) await page.tick();
  assert.equal(page.storage.get("luon.pending"), "job1");
  assert.ok(page.texts().some(text => text.includes("명령은 다시 보내지 않아요")));
  assert.equal(page.$("send").disabled, false);
  cut = false;
  page.net.down = false;
  await page.tick();
  assert.equal(page.asks().length, 1);
  assert.equal(page.texts().at(-1), "끝.");
  assert.equal(page.storage.has("luon.pending"), false);
});

test("a gateway error counts as a dropped line", async () => {
  const page = await open({ pc: () => [502, {}] });
  await page.say("안녕");
  assert.equal(page.$("linkState").hidden, false);
  assert.ok(page.button("연결되면 보내기"));
});

test("disconnecting takes two taps, tells the PC, and wipes what this tab kept", async () => {
  const pc = fakePc({ states: [] });
  const storage = new Map([["luon.queue", JSON.stringify([{ key: "c".repeat(36), text: "남은 일", session: "s9", boot: "b1" }])]]);
  const page = await open({ storage, pc: pc.handle });
  assert.equal(page.queue()[0].hold, "session");
  page.$("menuButton").click();
  assert.equal(page.$("menu").hidden, false);
  page.$("leaveAll").click();
  await settle();
  assert.equal(pc.left, undefined, "one tap must not disconnect");
  assert.equal(page.$("leaveAll").text, "한 번 더 누르면 해제");
  await page.tick();  // 4초가 지나면 원래대로
  assert.equal(page.$("leaveAll").text, "");
  page.$("leaveAll").click();
  page.$("leaveAll").click();
  await settle();
  assert.deepEqual(pc.left, { all: true });
  assert.equal(storage.size, 0);
  assert.equal(page.log.children.length, 0);
  assert.equal(page.$("login").hidden, false);
  assert.equal(page.$("menu").hidden, true);

  const one = await open({ pc: pc.handle });
  one.$("leave").click();
  one.$("leave").click();
  await settle();
  assert.deepEqual(pc.left, {});

  // PC에 닿지 않으면 해제하지 못했다고 알리고 아무것도 지우지 않는다.
  const cutOff = await open({ storage: new Map([["luon.pending", "job7"]]), pc: () => new Promise(() => {}) });
  cutOff.net.down = true;
  cutOff.$("leave").click();
  cutOff.$("leave").click();
  await settle();
  assert.ok(cutOff.$("menuNote").text.includes("해제하지 못했어요"));
  assert.equal(cutOff.storage.get("luon.pending"), "job7");
  assert.equal(cutOff.$("login").hidden, true);
});

test("the install file is linked only after sign-in and the install button uses the browser's own prompt", async () => {
  const stranger = await open({ me: { signed_in: false, name: "루온" } });
  assert.equal(stranger.head.children.length, 0);

  const page = await open({ pc: fakePc().handle });
  const [manifest, icon] = page.head.children;
  assert.deepEqual([manifest.rel, manifest.href, manifest.crossOrigin], ["manifest", "/manifest.webmanifest", "use-credentials"]);
  assert.deepEqual([icon.rel, icon.href], ["icon", "/icon-192.png"]);

  page.$("install").click();
  await settle();
  assert.ok(page.$("installHint").text.includes("홈 화면에 추가"));
  let prompted = 0;
  page.listeners.beforeinstallprompt({ prompt: () => { prompted++; }, userChoice: Promise.resolve({ outcome: "accepted" }) });
  page.$("install").click();
  await settle();
  assert.equal(prompted, 1);
  assert.equal(page.$("installRow").hidden, true);

  const plain = await open({ pc: fakePc().handle, secure: false });
  plain.$("install").click();
  assert.ok(plain.$("installHint").text.includes("https"));
  const installed = await open({ pc: fakePc().handle, standalone: true });
  installed.$("menuButton").click();
  assert.equal(installed.$("installRow").hidden, true);
});

test("전화 준비 stays on the phone: nothing is sent or stored, and the link appears only after the number is confirmed", async () => {
  const pc = fakePc();
  const page = await open({ pc: pc.handle });
  const before = page.net.requests.length;
  await page.say("전화 준비 010-1234-5678 병원 예약 변경");
  let card = page.log.children.at(-1);
  assert.equal(card.className, "call");
  assert.deepEqual(card.children.slice(0, 3).map(child => child.text), ["전화 준비", "010-1234-5678", "용건: 병원 예약 변경"]);
  assert.equal(card.all(child => child.tag === "a").length, 0, "no tel: link before the user confirms");
  await page.tap("맞아요");
  const [link] = card.all(child => child.tag === "a");
  assert.deepEqual([link.text, link.href], ["전화 앱 열기", "tel:01012345678"]);
  assert.equal(page.button("맞아요"), undefined);
  link.onclick();
  await page.tick();
  assert.equal(card.isConnected, false);

  await page.say("전화 준비 02-123-4567");
  await page.tap("취소");
  assert.equal(page.texts().at(-1), "전화 준비를 취소했어요.");

  assert.equal(page.net.requests.length, before, "no request of any kind");
  assert.deepEqual(pc.ran, []);
  assert.equal(page.storage.has("luon.queue"), false);
  assert.ok(![...page.storage.values()].some(value => /1234|병원/.test(value)));
});

test("전화 준비 reads Korean numbers and refuses everything else without telling the PC", async () => {
  const pc = fakePc();
  const page = await open({ pc: pc.handle });
  const before = page.net.requests.length;
  const good = [
    ["전화 준비 010-1234-5678", "010-1234-5678", "tel:01012345678", ""],
    ["전화준비 01012345678 택배 문의", "010-1234-5678", "tel:01012345678", "택배 문의"],
    ["  전화 준비   010 1234 5678 3시 예약", "010-1234-5678", "tel:01012345678", "3시 예약"],
    ["전화 준비 010.1234.5678병원", "010-1234-5678", "tel:01012345678", "병원"],
    ["전화 준비 +82 10-1234-5678", "010-1234-5678", "tel:01012345678", ""],
    ["전화 준비 +82-010-1234-5678 집", "010-1234-5678", "tel:01012345678", "집"],
    ["전화 준비 011-234-5678", "011-234-5678", "tel:0112345678", ""],
    ["전화 준비 02-123-4567 8층 관리실", "02-123-4567", "tel:021234567", "8층 관리실"],
    ["전화 준비 02 1234 5678", "02-1234-5678", "tel:0212345678", ""],
    ["전화 준비 031-123-4567", "031-123-4567", "tel:0311234567", ""],
    ["전화 준비 064-1234-5678", "064-1234-5678", "tel:06412345678", ""],
    ["전화 준비 070-1234-5678", "070-1234-5678", "tel:07012345678", ""],
    ["전화 준비 080-123-4567", "080-123-4567", "tel:0801234567", ""],
    ["전화 준비 0507-1234-5678", "0507-1234-5678", "tel:050712345678", ""],
    ["전화 준비 1588-1234 카드 분실", "1588-1234", "tel:15881234", "카드 분실"],
    ["전화 준비 010-1234-5678 #31# 눌러 보기", "010-1234-5678", "tel:01012345678", "#31# 눌러 보기"],
  ];
  for (const [said, shown, href, why] of good) {
    await page.say(said);
    const card = page.log.children.at(-1);
    assert.equal(card.className, "call", said);
    assert.equal(card.children[1].text, shown, said);
    assert.equal(card.children[2].text, why ? "용건: " + why : "이 번호가 맞나요? 번호와 용건은 PC로 보내지 않아요.", said);
    await page.tap("맞아요", card);
    assert.equal(card.all(child => child.tag === "a")[0].href, href, said);
    assert.match(href, /^tel:\d+$/);
  }
  const bad = [
    "전화 준비", "전화 준비 해 줘", "전화준비해줘 01012345678", "전화 준비 112", "전화 준비 119 불이야", "전화 준비 010-1234-567",
    "전화 준비 010-1234-56789", "전화 준비 *123#", "전화 준비 010-1234-5678#9", "전화 준비 010-1234-5678,,123", "전화 준비 010-1234-5678;ext=1",
    "전화 준비 *67 010-1234-5678", "전화 준비 +1 202 555 0100", "전화 준비 +44 20 7946 0958", "전화 준비 060-700-1234", "전화 준비 0012345678",
    "전화 준비 010-1234-5678x22", "전화 준비 tel:01012345678", "전화 준비 엄마", "전화 준비 010-1234 +82 5678", "전화 준비 ０１０-1234-5678",
  ];
  for (const said of bad) {
    const cards = page.log.all(child => child.tag === "a").length;
    await page.say(said);
    assert.equal(page.kinds().at(-1), "note", said);
    assert.ok(page.texts().at(-1).includes("PC로 보내지 않았어요"), said);
    assert.equal(page.log.all(child => child.tag === "a").length, cards, said);
  }
  assert.equal(page.net.requests.length, before, "nothing above reached the PC");
  assert.deepEqual(pc.ran, []);

  // "전화 준비"로 시작하면 번호가 없어도 PC로 보내지 않는다. 그 말로 시작하지 않는 말은 평소처럼 PC로 간다.
  await page.say("전화 준비물 챙기는 법 알려 줘");
  assert.deepEqual(pc.ran, []);
  await page.say("내일 준비물 챙기는 법 알려 줘");
  await page.say("010-1234-5678 번호 메모해 줘");
  assert.deepEqual(pc.ran, ["내일 준비물 챙기는 법 알려 줘", "010-1234-5678 번호 메모해 줘"]);
});

test("전화 준비 works while the PC is unreachable or busy with another request", async () => {
  const pc = fakePc({ states: [] });
  const page = await open({ pc: pc.handle });
  await page.say("오래 걸리는 일");  // 끝나지 않는 요청
  assert.equal(page.$("send").disabled, true);
  const before = page.net.requests.length;
  await page.say("전화 준비 010-1234-5678");
  assert.equal(page.log.children.at(-1).className, "call");
  assert.equal(page.$("text").value, "");
  page.net.down = true;
  await page.say("전화 준비 1588-1234");
  assert.equal(page.log.children.at(-1).children[1].text, "1588-1234");
  assert.equal(page.net.requests.length, before);
});
