export function questionKey(text: string) {
  return text.normalize("NFKC").toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim();
}

type Turn = { role: "user" | "assistant"; content: string };

export function recentSourceFiles(files: string[], turns: Turn[]) {
  for (const { role, content } of turns.slice(-6).reverse()) {
    const matches = files.filter((file) => role === "assistant"
      ? content.includes(`[${file},`)
      : content.toLowerCase().includes(file.toLowerCase()));
    if (matches.length) return matches;
  }
  return [];
}

export function chatSourceFiles(
  indexed: string[], selected: string[] | null | undefined, turns: Turn[], original?: string | null,
) {
  if (selected) return selected.filter((file) => indexed.includes(file));
  const recent = recentSourceFiles(indexed, turns);
  if (recent.length) return recent;
  return original && indexed.includes(original) ? [original] : [];
}

export function conversationQuestions(
  files: string[], topics: Record<string, string[]>, turns: Turn[], seen: string[],
) {
  const cited = recentSourceFiles(files, turns);
  const ranked = [...new Set([...cited, ...files])];
  const asked = turns.filter(({ role }) => role === "user").map(({ content }) => content);
  const recentAnswer = turns.slice(-2).findLast(({ role }) => role === "assistant")?.content ?? "";
  const excluded = new Set(seen);
  const perFile = ranked.map((file) => {
    const related = recentAnswer.includes(`[${file},`) && cited.length === 1
      ? Array.from(recentAnswer.matchAll(/\*\*([^*\n]{3,60})\*\*|`([\w.-]{3,45})`/g),
        (match) => match[1] ?? match[2]).filter((topic) => /\p{L}/u.test(topic) && !/[?<>:]/.test(topic)).slice(0, 5)
      : [];
    return nextQuestions(file, [...related, ...(topics[file] ?? [])], asked, seen, related);
  });
  const ordered = cited.length === 1 ? perFile.flat() : [0, 1, 2].flatMap((index) =>
    perFile.flatMap((questions) => questions[index] ? [questions[index]] : []));
  return ordered.filter((question) => {
    const key = questionKey(question);
    if (excluded.has(key)) return false;
    excluded.add(key);
    return true;
  }).slice(0, 3);
}

export function nextQuestions(file: string, topics: string[], asked: string[], seen: string[], related: string[] = []) {
  const title = file.slice(0, 160);
  const latest = ` ${questionKey(asked.at(-1) ?? "").replaceAll(questionKey(title), " ")} `;
  const ranked = [...topics].sort((left, right) =>
    Number(latest.includes(` ${questionKey(right)} `)) - Number(latest.includes(` ${questionKey(left)} `)));
  const angles = [
    (topic: string) => `What does ${title} say about ${topic}?`,
    (topic: string) => `What examples or evidence does ${title} give for ${topic}?`,
    (topic: string) => `What limits or exceptions does ${title} mention for ${topic}?`,
  ];
  const topical = asked.length && !related.length
    ? ranked.flatMap((topic) => angles.map((angle) => angle(topic)))
    : angles.flatMap((angle) => ranked.map(angle));
  const summary = `Summarize the key points in ${title}.`;
  const general = [
    `What are the main conclusions in ${title}?`,
    `What actions does ${title} recommend?`,
    `What assumptions or limitations does ${title} describe?`,
    `Which points in ${title} need clarification?`,
  ];
  const candidates = asked.length ? [...topical, ...general, summary] : [summary, ...topical, ...general];
  const excluded = new Set([...asked.map(questionKey), ...seen]);
  return candidates.filter((candidate) => {
    const key = questionKey(candidate);
    if (excluded.has(key)) return false;
    excluded.add(key);
    return true;
  }).slice(0, 3);
}
