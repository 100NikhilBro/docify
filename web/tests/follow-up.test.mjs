import assert from "node:assert/strict";
import test from "node:test";
import { chatSourceFiles, conversationQuestions, nextQuestions, questionKey, recentSourceFiles } from "../lib/follow-up.ts";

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

test("PDF and transcript chats rank their own cited documents and recent subjects", () => {
  const pdf = "Skills.pdf";
  const transcript = "YouTube - Transcript.txt";
  const catalog = [pdf, transcript];
  const topics = { [pdf]: ["progressive disclosure"], [transcript]: ["load balancing"] };
  const pdfTurns = [{ role: "user", content: "Summarize the guide" },
    { role: "assistant", content: "**Skill structure** [Skills.pdf, page 1]" }];
  const videoTurns = [{ role: "user", content: "Explain system design" },
    { role: "assistant", content: "**Load balancing** [YouTube - Transcript.txt, 02:30]" }];
  assert.deepEqual(recentSourceFiles(catalog, pdfTurns), [pdf]);
  assert.match(conversationQuestions(catalog, topics, pdfTurns, [])[0], /Skills\.pdf.*Skill structure/);
  assert.match(conversationQuestions(catalog, topics, videoTurns, [])[0], /Transcript\.txt.*Load balancing/);
  assert.ok(conversationQuestions([pdf], topics, videoTurns, []).every((question) => question.includes(pdf)));
  assert.deepEqual(conversationQuestions([], topics, videoTurns, []), []);
  const fresh = conversationQuestions(catalog, topics, [], []);
  assert.match(fresh[0], /Skills\.pdf/);
  assert.match(fresh[1], /Transcript\.txt/);
});

test("explicit selection wins over history, and clearing or deleting sources cannot reselect them", () => {
  const history = [{ role: "assistant", content: "The guide states this. [Guide.pdf, page 2]" }];
  const files = ["Guide.pdf", "Slides.pptx", "Notes.docx"];
  assert.deepEqual(chatSourceFiles(files, undefined, history, "Slides.pptx"), ["Guide.pdf"]);
  assert.deepEqual(chatSourceFiles(files, ["Slides.pptx"], history), ["Slides.pptx"]);
  assert.deepEqual(chatSourceFiles(files, [], history, "Guide.pdf"), []);
  assert.deepEqual(chatSourceFiles(["Notes.docx"], ["Guide.pdf"], history), []);
  assert.deepEqual(chatSourceFiles(files, undefined, [], "Notes.docx"), ["Notes.docx"]);
  assert.deepEqual(chatSourceFiles(files, undefined, []), []);
});
