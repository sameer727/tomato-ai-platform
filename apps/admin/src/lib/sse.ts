/** The one SSE parser in the application.
 *
 * Handles frames split across arbitrary network chunks, UTF-8 boundaries via a
 * streaming TextDecoder, `data:` multi-line payloads, comment keep-alives, tool-call
 * argument fragments and the terminal `[DONE]` marker. Only the gateway playground
 * consumes it.
 */

export interface ChatDelta {
  content: string;
  toolCalls: { index: number; id?: string; name?: string; arguments: string }[];
  finishReason: string | null;
}

export interface ChatUsage {
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
}

export interface StreamHandlers {
  onDelta?: (delta: ChatDelta) => void;
  onUsage?: (usage: ChatUsage) => void;
  onError?: (code: string, message: string) => void;
}

export async function consumeSse(
  reader: ReadableStreamDefaultReader<Uint8Array>,
  decoder: TextDecoder,
  handlers: StreamHandlers,
): Promise<{ done: boolean; raw: string[] }> {
  let buffer = "";
  const raw: string[] = [];
  let sawDone = false;

  const dispatch = (block: string) => {
    const lines = block.split(/\r?\n/);
    const dataLines = lines.filter((l) => l.startsWith("data:")).map((l) => l.slice(5).trimStart());
    if (dataLines.length === 0) return;
    const payload = dataLines.join("\n");
    raw.push(payload);
    if (payload.trim() === "[DONE]") {
      sawDone = true;
      return;
    }
    let obj: any;
    try {
      obj = JSON.parse(payload);
    } catch {
      return;
    }
    if (obj?.error) {
      handlers.onError?.(obj.error.code || "stream_error", obj.error.message || "Stream error");
      return;
    }
    if (obj?.usage) {
      handlers.onUsage?.(obj.usage as ChatUsage);
    }
    const choices: any[] = obj?.choices || [];
    for (const choice of choices) {
      const delta = choice?.delta || {};
      const calls = (delta.tool_calls || []).map((tc: any) => ({
        index: Number(tc.index ?? 0),
        id: tc.id,
        name: tc.function?.name,
        arguments: tc.function?.arguments || "",
      }));
      if (delta.content || calls.length || choice.finish_reason) {
        handlers.onDelta?.({
          content: delta.content || "",
          toolCalls: calls,
          finishReason: choice.finish_reason ?? null,
        });
      }
    }
  };

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let idx = buffer.indexOf("\n\n");
    while (idx !== -1) {
      const block = buffer.slice(0, idx);
      buffer = buffer.slice(idx + 2);
      dispatch(block);
      idx = buffer.indexOf("\n\n");
    }
  }
  buffer += decoder.decode();
  if (buffer.trim()) dispatch(buffer);
  return { done: sawDone, raw };
}
