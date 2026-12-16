export function questionKey(text: string) {
  return text.normalize("NFKC").toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim();
}

export function nextQuestions(file: string, topics: string[], asked: string[], seen: string[]) {
  const title = file.slice(0, 160);
  const latest = ` ${questionKey(asked.at(-1) ?? "").replaceAll(questionKey(title), " ")} `;
  const ranked = [...topics].sort((left, right) =>
    Number(latest.includes(` ${questionKey(right)} `)) - Number(latest.includes(` ${questionKey(left)} `)));
  const angles = [
    (topic: string) => `What does ${title} say about ${topic}?`,
    (topic: string) => `What examples or evidence does ${title} give for ${topic}?`,
    (topic: string) => `What limits or exceptions does ${title} mention for ${topic}?`,
  ];
  const topical = asked.length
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
