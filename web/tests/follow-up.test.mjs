import assert from "node:assert/strict";
import test from "node:test";
import { chatSourceFiles, compareFollowUps, conversationQuestions, nextQuestions, questionKey, recentSourceFiles } from "../lib/follow-up.ts";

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

test("checks wording, intent, and constraints and keeps borderline pairs", () => {
  const compare = (left, right) => compareFollowUps(left, right, "Guide.pdf");
  assert.equal(compare("Explain MCP server?", "explain mcp-server!"), "duplicate");
  assert.equal(compare("Explain the MCP server", "What does Guide.pdf say about Model Context Protocol server?"), "duplicate");
  assert.equal(compare("Explain refund policy for students", "Explain refund policy for staff"), "distinct");
  assert.equal(compare("Explain eligibility before 2025", "Explain eligibility after 2025"), "distinct");
  assert.equal(compare("Explain standard consumer product warranty policy", "Explain standard consumer product warranty terms"), "borderline");
  assert.equal(compare("Explain refund policy", "What examples or evidence does Guide.pdf give for refund policy?"), "distinct");
});

test("filters paraphrases and topic aliases while preserving distinct intents", () => {
  const file = "Claude Skills.pdf";
  const topics = ["mcp-server", "Model Context Protocol server", "claude", "skills"];
  const questions = nextQuestions(file, topics, ["What is an unrelated feature?", "Explain the MCP server."], []);
  assert.ok(!questions.some((question) => /say about.*server/i.test(question)));
  assert.match(questions[0], /examples or evidence.*server/i);
  assert.ok(questions.some((question) => /limits or exceptions.*server/i.test(question)));
  const alreadySeen = questionKey("Summarize the key points in Claude Skills.pdf.");
  assert.ok(!nextQuestions(file, [], [], [alreadySeen]).some((question) => /main conclusions/.test(question)));
  assert.match(nextQuestions("Other.pdf", ["MCP server"], [], [
    questionKey("What does Claude Skills.pdf say about MCP server?"),
  ])[1], /Other\.pdf.*MCP server/);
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
