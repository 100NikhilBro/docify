export const CHAT_STREAM_TYPE = "application/x-ndjson";

export async function readChatStream(response: Response, onText: (text: string) => void) {
  if (!response.body) throw new Error("The response body was empty.");

  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  const framed = response.headers.get("content-type")?.includes(CHAT_STREAM_TYPE);
  let buffer = "";
  let confirmed = false;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      if (!framed) {
        onText(value);
        continue;
      }
      buffer += value;
      const lines = buffer.split("\n");
      buffer = lines.pop() ?? "";
      for (const line of lines) {
        if (!line) continue;
        const event = JSON.parse(line);
        if (event.type === "delta" && typeof event.text === "string") onText(event.text);
        if (event.type === "error") throw new Error(event.text);
        if (event.type === "done") confirmed = true;
      }
    }
    if (framed && !confirmed) throw new Error("The connection ended before Docify confirmed the reply was saved.");
  } finally {
    await reader.cancel().catch(() => {});
  }
}
