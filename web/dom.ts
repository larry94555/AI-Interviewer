// What the parts of the page share.

export const find = <E extends HTMLElement>(selector: string) => document.querySelector<E>(selector)!;

/** Text is only ever set as text, never as HTML: it comes from Claude and from the content. */
export function element<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  properties: Partial<HTMLElementTagNameMap[K]> = {},
  ...children: (Node | string)[]
): HTMLElementTagNameMap[K] {
  const made = Object.assign(document.createElement(tag), properties);
  made.append(...children);
  return made;
}
