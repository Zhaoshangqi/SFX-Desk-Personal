import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { NativeTransfers } from "../src/lib/native-transfer.ts";

const model = () => import("../src/quick-search-model.ts");

test("sends inline filters and quoted text unchanged to the worker's keyword search", async () => {
  const { searchInput } = await model();
  assert.deepEqual(searchInput('  "door slam" dur:<2s type:WAV  ', "keyword"), {
    query: '"door slam" dur:<2s type:WAV', mode: "keyword", limit: 60,
  });
  assert.equal(searchInput("  ", "hybrid"), null);
});

test("fixed pins keep their query and mode, preserve order and never evict a pin", async () => {
  const { readPins, addPin } = await model();
  const first = { query: "dur:>=250ms type:wav", mode: "keyword" };
  let pins = addPin([], first);
  assert.deepEqual(addPin(pins, { ...first, query: "  dur:>=250ms type:wav" }), pins);
  pins = addPin(pins, { ...first, mode: "hybrid" });
  for (let i = 0; i < 8; i++) pins = addPin(pins, { query: "wind " + i, mode: "keyword" });
  assert.equal(pins.length, 6);
  assert.deepEqual(readPins(JSON.stringify([null, { query: "invalid", mode: "fake" }, ...pins])), pins);
  assert.deepEqual(pins.slice(0, 2), [first, { ...first, mode: "hybrid" }]);
  assert.deepEqual(readPins("{bad storage"), []);
});

test("new search cancels old search without interfering with preview, and late replies are discarded", async () => {
  const { QuickRequests } = await model();
  const requests = new QuickRequests();
  const makeRequest = () => {
    let resolve;
    let cancels = 0;
    const operation = Object.assign(new Promise((done) => { resolve = done; }), {
      cancel: async () => { cancels++; },
    });
    return { operation, resolve, cancels: () => cancels };
  };
  const old = makeRequest();
  const next = makeRequest();
  const preview = makeRequest();
  const values = [];
  const fail = (error) => assert.fail(error);
  const accept = (value) => values.push(value);
  requests.run("search", () => old.operation, accept, fail);
  requests.run("preview", () => preview.operation, accept, fail);
  requests.run("search", () => next.operation, accept, fail);
  assert.equal(old.cancels(), 1);
  assert.equal(preview.cancels(), 0);
  old.resolve("stale results");
  next.resolve("fresh results");
  await Promise.all([old.operation, next.operation]);
  requests.clear();
  assert.equal(preview.cancels(), 1);
  preview.resolve("late audio");
  await preview.operation;
  assert.deepEqual(values, ["fresh results"]);
});

test("an active worker error reaches the UI even when starting the request throws", async () => {
  const { QuickRequests } = await model();
  const errors = [];
  new QuickRequests().run("search", () => { throw new Error("Invalid inline filter"); },
    () => assert.fail("unexpected results"), (error) => errors.push(error.message));
  assert.deepEqual(errors, ["Invalid inline filter"]);
});

test("keyboard selection stays in the result list and mouse drag requires a held button and movement", async () => {
  const { stepResult, isDragMovement } = await model();
  assert.equal(stepResult(-1, -1, 3), 2);
  assert.equal(stepResult(2, 1, 3), 2);
  assert.equal(stepResult(0, -1, 0), -1);
  const origin = { x: 10, y: 15 };
  assert.equal(isDragMovement(origin, { x: 12, y: 16, buttons: 1 }), false);
  assert.equal(isDragMovement(origin, { x: 13, y: 19, buttons: 0 }), false);
  assert.equal(isDragMovement(origin, { x: 13, y: 19, buttons: 1 }), true);
});

test("quick drag uses the original file ID and cancels if the pointer is released before native registration", async () => {
  const { startWholeFileDrag } = await model();
  const events = new EventTarget();
  const calls = [];
  const intent = { id: "be38aea5-ddeb-42c2-92ff-b4de1a04a1ba" };
  let register;
  const transfers = new NativeTransfers(async (name, params) => {
    calls.push([name, params]);
    if (name === "create_transfer_intent") return new Promise((resolve) => { register = resolve; });
    return { status: "dropped", effect: 1 };
  }, events);
  const transfer = (ids, clipboard) => transfers.transfer("transfer_files", { fileIds: ids, clipboard });
  const first = startWholeFileDrag(transfer, { id: 74, available: true });
  events.dispatchEvent(new Event("pointerup"));
  register(intent);
  assert.equal((await first).status, "not_started");
  assert.deepEqual(calls.splice(0), [["create_transfer_intent", {}], ["cancel_transfer_intent", { intent }]]);
  const second = startWholeFileDrag(transfer, { id: 74, available: true });
  register(intent);
  assert.equal((await second).status, "dropped");
  assert.deepEqual(calls[1], ["transfer_files", { fileIds: [74], clipboard: false, dragIntent: intent }]);
  assert.throws(() => startWholeFileDrag(transfer, { id: 74, available: false }), /offline/i);
});

test("the standalone floating route loads its own entry and does not grant main-window permissions", () => {
  const html = readFileSync(new URL("../quick-search.html", import.meta.url), "utf8");
  assert.match(html, /src="\/src\/quick-search-entry\.tsx"/);
  const capability = JSON.parse(readFileSync(
    new URL("../src-tauri/capabilities/quick-search.json", import.meta.url), "utf8"));
  assert.deepEqual(capability.windows, ["quick-search"]);
  assert.deepEqual(capability.permissions.sort(), ["core:event:allow-listen", "core:event:allow-unlisten"]);
});

test("Tauri exposes an explicit launcher even when native hotkey registration fails", () => {
  const boot = readFileSync(new URL("../src-tauri/src/lib.rs", import.meta.url), "utf8");
  assert.match(boot, /quick_search::attach\(&main\);/);
  assert.match(boot, /generate_handler!\[[\s\S]*quick_search::open_quick_search,/);
  const native = readFileSync(new URL("../src-tauri/src/quick_search.rs", import.meta.url), "utf8");
  assert.match(native, /get_webview_window\(LABEL\)/);
  assert.match(native, /WebviewUrl::App\("quick-search\.html"\.into\(\)\)/);
  assert.doesNotMatch(native, /Command::new|SetWindowsHookEx/);
});
