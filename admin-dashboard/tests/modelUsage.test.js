import test from "node:test";
import assert from "node:assert/strict";

import {
  buildEmployeeModelChartData,
  modelNames,
  requestsForModel,
  summariseProviders,
} from "../src/modelUsage.js";


test("an additional model is discovered without frontend code changes", () => {
  const models = [
    { model: "ctc-qwen-small" },
    { model: "ctc-qwen-strong" },
    { model: "future-gemini" },
  ];
  const users = [
    {
      name: "Employee A",
      models: [
        { model: "ctc-qwen-small", requests: 2 },
        { model: "future-gemini", requests: 4 },
      ],
    },
  ];

  assert.deepEqual(modelNames(models), ["ctc-qwen-small", "ctc-qwen-strong", "future-gemini"]);
  assert.equal(requestsForModel(users[0], "future-gemini"), 4);
  assert.deepEqual(buildEmployeeModelChartData(users, models), [
    {
      name: "Employee A",
      "ctc-qwen-small": 2,
      "ctc-qwen-strong": 0,
      "future-gemini": 4,
    },
  ]);
});

test("provider spend uses exact backend aggregates and reconciles", () => {
  const summary = summariseProviders([
    { provider: "openai", requests: 1, total_tokens: 100, cost: 0.01, models: ["ctc-openai"] },
    {
      provider: "openrouter",
      requests: 3,
      total_tokens: 900,
      cost: 0.09,
      models: ["ctc-qwen-flash", "ctc-gemini", "ctc-claude-sonnet"],
    },
    { provider: "ollama", requests: 1, total_tokens: 50, cost: 0, models: ["ctc-local"] },
  ]);

  assert.ok(Math.abs(summary.totalCost - 0.1) < 1e-12);
  assert.equal(summary.totalRequests, 5);
  assert.equal(summary.externalRequests, 4);
  assert.equal(summary.localRequests, 1);
  assert.equal(summary.list.find((item) => item.provider === "ollama").cost, 0);
});
