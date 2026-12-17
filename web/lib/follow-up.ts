export function questionKey(text: string) {
  return text.normalize("NFKC").toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim();
}

function topicKey(text: string) {
  return questionKey(text)
    .replace(/\bmcp servers?\b/g, "model context protocol server")
    .replace(/^the /, "");
}

function intentKey(question: string, title: string) {
  const key = questionKey(question);
  const source = questionKey(title);
  const unscoped = source ? key.replaceAll(source, " ").replace(/\s+/g, " ").trim() : key;
  if (/^(?:summarize|give me a summary of) (?:the )?(?:key points|document|report|main points|source)$/.test(unscoped)
    || /^what are the main conclusions(?: in (?:this|the) (?:document|report|source))?(?: in)?$/.test(unscoped)
    || unscoped === "summarize the key points in"
    || (key !== unscoped && unscoped === "summarize")) return "summary";
  const patterns = [
    ["overview", /^(?:what does (?:the document |this document )?say about|what is|what are|explain|describe|tell me about) (.+)$/],
    ["evidence", /^(?:what examples or evidence does give for|what examples are there of|give (?:me )?examples of) (.+)$/],
    ["limits", /^(?:what limits or exceptions does mention for|what are the limitations of|what are the exceptions to) (.+)$/],
  ] as const;
  for (const [intent, pattern] of patterns) {
    const match = unscoped.match(pattern);
    if (match) return `${intent}:${topicKey(match[1])}`;
  }
  return null;
}

function constraints(key: string) {
  const scopes = key.match(
    /\b(?:for|without|except|excluding|only|before|after|during|under|within|since|until|when|if|versus|vs)\b.+$|\b\d+(?:\s+\d+)*\b|\b(?:not|never|no)\b/g,
  );
  return scopes?.join("|") ?? "";
}

export function compareFollowUps(left: string, right: string, title: string) {
  const leftKey = questionKey(left);
  const rightKey = questionKey(right);
  if (leftKey === rightKey) return "duplicate";
  const leftIntent = intentKey(left, title);
  const rightIntent = intentKey(right, title);
  if (leftIntent && rightIntent) {
    if (leftIntent === rightIntent) return "duplicate";
    if (leftIntent.split(":")[0] !== rightIntent.split(":")[0]) return "distinct";
  }

  const source = questionKey(title);
  const leftContent = leftIntent?.split(":")[1] ?? leftKey.replaceAll(source, " ");
  const rightContent = rightIntent?.split(":")[1] ?? rightKey.replaceAll(source, " ");
  const leftTokens = new Set(topicKey(leftContent).split(" ").filter(Boolean));
  const rightTokens = new Set(topicKey(rightContent).split(" ").filter(Boolean));
  const common = [...leftTokens].filter((token) => rightTokens.has(token)).length;
  const total = leftTokens.size + rightTokens.size - common;
  if (!total || common / total < 0.6) return "distinct";
  return constraints(leftContent) === constraints(rightContent) ? "borderline" : "distinct";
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
  const latest = ` ${topicKey(questionKey(asked.at(-1) ?? "").replaceAll(questionKey(title), " "))} `;
  const titleWords = new Set(questionKey(title).split(" ").map((word) => word.replace(/s$/, "")));
  const isTitleWord = (topic: string) => titleWords.has(questionKey(topic).replace(/s$/, ""));
  const uniqueTopics = new Map<string, string>();
  for (const topic of topics) {
    const key = topicKey(topic);
    if (key && !uniqueTopics.has(key)) uniqueTopics.set(key, topic);
  }
  const ranked = [...uniqueTopics.values()].sort((left, right) =>
    Number(latest.includes(` ${topicKey(right)} `)) - Number(latest.includes(` ${topicKey(left)} `))
    || Number(isTitleWord(left)) - Number(isTitleWord(right)));
  const angles = [
    (topic: string) => `What does ${title} say about ${topic}?`,
    (topic: string) => `What examples or evidence does ${title} give for ${topic}?`,
    (topic: string) => `What limits or exceptions does ${title} mention for ${topic}?`,
  ];
  const specificTopics = ranked.filter((topic) => !isTitleWord(topic));
  const broadTopics = ranked.filter(isTitleWord);
  const topical = [specificTopics, broadTopics].flatMap((group) => {
    if (related.length) {
      return angles.flatMap((_, round) => group.map((topic, index) => angles[(round + index) % angles.length](topic)));
    }
    if (asked.length) return group.flatMap((topic) => angles.map((angle) => angle(topic)));
    return angles.flatMap((angle) => group.map(angle));
  });
  const summary = `Summarize the key points in ${title}.`;
  const general = [
    `What are the main conclusions in ${title}?`,
    `What actions does ${title} recommend?`,
    `What assumptions or limitations does ${title} describe?`,
    `Which points in ${title} need clarification?`,
  ];
  const candidates = asked.length ? [...topical, ...general, summary] : [summary, ...topical, ...general];
  const previous = [...asked, ...seen];
  const excluded = new Set(previous.map(questionKey));
  return candidates.filter((candidate) => {
    const key = questionKey(candidate);
    if (excluded.has(key) || previous.some((question) => compareFollowUps(candidate, question, title) === "duplicate")) return false;
    excluded.add(key);
    previous.push(candidate);
    return true;
  }).slice(0, 3);
}
