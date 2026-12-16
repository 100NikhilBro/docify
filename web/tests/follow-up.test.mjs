import assert from "node:assert/strict";
import test from "node:test";
import { nextQuestions, questionKey } from "../lib/follow-up.ts";

test("follow-ups favor the latest topic and exclude shown and asked questions", () => {
  const file = "Warranty.pdf";
  const topics = ["warranty", "repairs", "returns"];
  const first = nextQuestions(file, topics, [], []);
  assert.equal(first.length, 3);
  const next = nextQuestions(file, topics, ["Are REPAIRS covered?"], first.map(questionKey));
  assert.match(next[0], /repairs/);
  assert.ok(next.every((item) => !first.includes(item)));
  const asked = next[0].toUpperCase().replace("?", "!");
  assert.ok(!nextQuestions(file, topics, [asked], first.map(questionKey)).includes(next[0]));
});

test("an exhausted suggestion pool stays empty", () => {
  const seen = [];
  for (let turn = 0; turn < 3; turn++) {
    const batch = nextQuestions("Policy.pdf", [], [], seen);
    seen.push(...batch.map(questionKey));
  }
  assert.equal(seen.length, new Set(seen).size);
  assert.deepEqual(nextQuestions("Policy.pdf", [], [], seen), []);
});
