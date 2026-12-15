import { describe, expect, it } from "vitest";
import tokens from "../../tokens/tokens.json";

// WCAG 2.1, 1.4.3: todo texto a 4,5:1 como mínimo. `disabled` queda fuera: la norma lo exime.
const TEXTOS = [
  "text", "text-soft", "muted", "subtle", "faint", "accent-text", "accent-link", "nav-icon-active",
  "risk-destructive-text", "risk-read-fg", "risk-write-fg", "risk-destructive-fg", "success-fg",
];
const FONDOS = [
  "bg", "surface", "surface-2", "surface-3", "surface-overlay", "sidebar", "bubble",
  "accent-soft", "risk-write-panel", "risk-destructive-panel",
];
const PROPIOS = [
  ["risk-read-fg", "risk-read-bg"],
  ["risk-write-fg", "risk-write-bg"],
  ["risk-destructive-fg", "risk-destructive-bg"],
  ["success-fg", "success-bg"],
  ["toast-fg", "toast-bg"],
  ["on-accent", "accent"],
  ["on-accent", "accent-hover"],
];

function luminancia(hex: string): number {
  const [r, g, b] = [1, 3, 5]
    .map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
    .map((c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contraste(a: string, b: string): number {
  const [claro, oscuro] = [luminancia(a), luminancia(b)].sort((x, y) => y - x);
  return (claro + 0.05) / (oscuro + 0.05);
}

describe.each(["dark", "light"] as const)("contraste de los tokens (%s)", (tema) => {
  const color: Record<string, { $value: string }> = tokens.color[tema];
  const pares = [...TEXTOS.flatMap((t) => FONDOS.map((f) => [t, f])), ...PROPIOS];

  it("todo par texto/fondo llega a 4,5:1", () => {
    const fallan = pares
      .map(([t, f]) => ({ par: `${t} sobre ${f}`, ratio: contraste(color[t].$value, color[f].$value) }))
      .filter(({ ratio }) => !(ratio >= 4.5))
      .map(({ par, ratio }) => `${par}: ${ratio.toFixed(2)}`);
    expect(fallan).toEqual([]);
  });
});
