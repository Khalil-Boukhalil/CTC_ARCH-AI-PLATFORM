import test from "node:test";
import assert from "node:assert/strict";

import {
  buildEmployeeModelChartData,
  modelNames,
  requestsForModel,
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

