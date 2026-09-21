import assert from "node:assert/strict";
import test from "node:test";

import { lanActionLabel, lanStateLabel } from "../src/lanAccess.js";

test("LAN labels distinguish effective state from a pending host request", () => {
  assert.equal(lanStateLabel({ effective_enabled: false, requested_enabled: false, host_action_required: false }), "Disabled");
  assert.equal(lanStateLabel({ effective_enabled: false, requested_enabled: true, host_action_required: true }), "Enable requested");
  assert.equal(lanStateLabel({ effective_enabled: true, requested_enabled: false, host_action_required: true }), "Disable requested");
});

test("LAN action reverses the requested state rather than claiming immediate host effect", () => {
  assert.equal(lanActionLabel({ requested_enabled: false }), "Enable LAN Access");
  assert.equal(lanActionLabel({ requested_enabled: true }), "Disable LAN Access");
});
