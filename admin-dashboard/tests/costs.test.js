import test from "node:test";
import assert from "node:assert/strict";

import {
  STATUS_LABELS,
  limitSourceLabel,
  meterWidth,
  monthOptions,
  parseBudgetInput,
  parseThresholdInput,
  statusLabel,
} from "../src/costs.js";

test("every budget status has a text label, not only a colour", () => {
  for (const status of ["normal", "warning", "blocked", "unlimited", "disabled"]) {
    assert.ok(STATUS_LABELS[status], status);
  }
  assert.equal(statusLabel("warning"), "Warning");
});

test("budget input accepts amounts, empty for no limit, and rejects junk", () => {
  assert.deepEqual(parseBudgetInput("20"), { ok: true, value: 20 });
  assert.deepEqual(parseBudgetInput("$12.50"), { ok: true, value: 12.5 });
  assert.deepEqual(parseBudgetInput("0"), { ok: true, value: 0 });
  assert.deepEqual(parseBudgetInput("  "), { ok: true, value: null });
  assert.equal(parseBudgetInput("-5").ok, false);
  assert.equal(parseBudgetInput("abc").ok, false);
  assert.equal(parseBudgetInput("2000000").ok, false);
});

test("threshold input must be a percentage between 1 and 100", () => {
  assert.deepEqual(parseThresholdInput("80"), { ok: true, value: 80 });
  assert.deepEqual(parseThresholdInput("75%"), { ok: true, value: 75 });
  assert.equal(parseThresholdInput("0").ok, false);
  assert.equal(parseThresholdInput("120").ok, false);
});

test("meters are capped and month options include the current period", () => {
  assert.equal(meterWidth(140), "100%");
  assert.equal(meterWidth(null), "0%");
  assert.equal(meterWidth(63.2), "63.2%");
  assert.deepEqual(monthOptions([{ month: "2026-08" }], "2026-09"), ["2026-09", "2026-08"]);
  assert.equal(limitSourceLabel({ limit_source: "default" }), "Company default");
});
