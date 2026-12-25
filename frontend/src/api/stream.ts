// Lectura de eventos enviados por el servidor (SSE) sobre `fetch`. `EventSource` no deja
// mandar cabeceras ni hacer POST, y aquí hacen falta las dos cosas.

export interface ServerEvent {
  name: string;
  data: unknown;
}

export async function* readEvents(response: Response): AsyncGenerator<ServerEvent> {
  if (!response.body) return;
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let pending = "";
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) return;
      pending += value;
      const blocks = pending.split("\n\n");
      pending = blocks.pop() ?? "";
      for (const block of blocks) {
        const event = parse(block);
        if (event) yield event;
      }
    }
  } finally {
    // Quien deja de leer a medias también cierra la conexión.
    await reader.cancel().catch(() => undefined);
  }
}

export function parse(block: string): ServerEvent | null {
  let name = "message";
  const data: string[] = [];
  for (const line of block.split("\n")) {
    if (line.startsWith("event:")) name = line.slice(6).trim();
    else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
  }
  // Los comentarios («: ping») solo mantienen viva la conexión.
  return data.length ? { name, data: JSON.parse(data.join("\n")) } : null;
}
