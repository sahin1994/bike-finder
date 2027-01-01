import type { components } from "./schema";

export type City = components["schemas"]["City"];
export type Station = components["schemas"]["Station"];
export type Record = components["schemas"]["Record"];
export type Score = components["schemas"]["Score"];
export type Studio = components["schemas"]["Studio"];
export type ModelStory = components["schemas"]["ModelStory"];
export type Version = components["schemas"]["Version"];
export type Marks = components["schemas"]["Marks"];
export type Run = components["schemas"]["Run"];
export type Pipeline = components["schemas"]["Pipeline"];

export const get = <Answer>(path: string) => ask<Answer>(path);

/** For buttons. The extra header proves to the server that the click came from this page. */
export const post = (path: string) =>
  ask<{ run: string }>(path, { method: "POST", headers: { "X-Bike-Finder": "1" } });

async function ask<Answer>(path: string, how?: RequestInit): Promise<Answer> {
  const answer = await fetch(path, how);
  if (answer.ok) return answer.json();
  const body = await answer.json().catch(() => null);
  throw new Error(body?.detail ?? `The server answered ${answer.status}.`);
}
