import assert from "node:assert/strict";
import test from "node:test";

import { lanActionLabel, lanStateLabel } from "../src/lanAccess.js";

test("LAN labels reflect the verified controller lifecycle", () => {
  assert.equal(lanStateLabel({ display_status: "disabled" }), "Disabled");
  assert.equal(lanStateLabel({ display_status: "enabling" }), "Enabling…");
  assert.equal(lanStateLabel({ display_status: "enabled" }), "Enabled");
  assert.equal(lanStateLabel({ display_status: "disabling" }), "Disabling…");
  assert.equal(lanStateLabel({ display_status: "error" }), "Error");
});

test("LAN action reverses the requested state rather than claiming immediate host effect", () => {
  assert.equal(lanActionLabel({ requested_enabled: false }), "Enable LAN Access");
  assert.equal(lanActionLabel({ requested_enabled: true }), "Disable LAN Access");
});
