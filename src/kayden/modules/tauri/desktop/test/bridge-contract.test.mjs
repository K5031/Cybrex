import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { applyCaptureConfiguration, isBridgeEvent } from "../src/bridgeEvents.mjs";

const fixture = new URL("../../../../../../tests/fixtures/tauri_bridge_events.json", import.meta.url);
const events = JSON.parse(readFileSync(fixture, "utf8"));

test("the client recognizes every Python bridge event in the contract fixture", () => {
  assert.equal(events.length, 11);
  for (const event of events) assert.equal(isBridgeEvent(event), true, event.type);
  assert.equal(isBridgeEvent({ type: "permission", requestId: "x" }), false);
  assert.equal(isBridgeEvent({ type: "unrecognized" }), false);
});

test("capture availability updates the rendered frontend configuration", () => {
  const initial = { capture: false, captureLabel: "Capture" };
  const enabled = applyCaptureConfiguration(initial, events.find((event) =>
    event.type === "capture_config" && event.available));
  assert.deepEqual(enabled, { capture: true, captureLabel: "Mic" });
  const disabled = applyCaptureConfiguration(enabled, events.find((event) =>
    event.type === "capture_config" && !event.available));
  assert.deepEqual(disabled, initial);
});
