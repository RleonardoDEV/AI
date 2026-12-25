const LETTERS = "abcdefghijklmnopqrstuvwxyz0123456789";

/** Identificador corto. No usa `randomUUID` porque no existe si se entra por http en la red local. */
export function newId(length = 10): string {
  return Array.from(
    crypto.getRandomValues(new Uint8Array(length)),
    (byte) => LETTERS[byte % LETTERS.length],
  ).join("");
}
