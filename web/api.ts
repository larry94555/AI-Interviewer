// Asks the app's server under /api.

class Refused extends Error {}

export async function ask<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  const response = await fetch(`/api${path}`, { method, body: JSON.stringify(body) });
  if (response.ok) return (await response.json()) as T;
  const answer = (await response.json().catch(() => ({}))) as { error?: string };
  throw new Refused(answer.error ?? "Something went wrong in the app. Its log says more.");
}

/** What to tell the user when `ask` fails. */
export function explain(error: unknown): string {
  if (error instanceof Refused) return error.message;
  console.error(error);
  return "The app does not answer. Is it still running?";
}
