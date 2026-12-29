export function newToken(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(24));
  return btoa(String.fromCharCode(...bytes)).replaceAll("+", "-").replaceAll("/", "_");
}

export async function sha256Hex(text: string): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0")).join("");
}

/** Compares hashes, so timing reveals nothing about the real key. */
export async function sameSecret(given: string | null, expected: string): Promise<boolean> {
  return given !== null && await sha256Hex(given) === await sha256Hex(expected);
}
