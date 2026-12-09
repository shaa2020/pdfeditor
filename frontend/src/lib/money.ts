/**
 * Reading and writing figures the way the invoice writes them ("€ 1.234,56", "12,5 kg", "9%").
 * Mirrors backend/app/services/validation.py (parse_amount) and totals.py (format_like).
 */

/** Which of "," / "." is the decimal separator in a run of digits and separators (null: none). */
export function decimalSeparator(digits: string, hint?: string | null): "," | "." | null {
  const hasC = digits.includes(","), hasD = digits.includes(".");
  if (hasC && hasD) return digits.lastIndexOf(",") > digits.lastIndexOf(".") ? "," : ".";
  if (!hasC && !hasD) return null;
  const sep = hasC ? "," : ".";
  if (digits.split(sep).length > 2) return null; // 1.234.567
  const [head, tail] = digits.split(sep);
  if (tail.length !== 3) return sep; // 12,5 / 2,45 / 2,4500
  if (head === "" || head === "0") return sep; // 0,750
  if (hint) return hint === sep ? sep : null;
  return null;
}

export function parseAmount(text: string | null | undefined, hint?: string | null): number | null {
  if (!text) return null;
  const t = text.replace(/−/g, "-").replace(/EUR/g, "").replace(/ /g, " ");
  const negative = t.includes("-") || (t.includes("(") && t.includes(")"));
  const m = t.match(/\d[\d.,\s]*\d|\d/);
  if (!m) return null;
  let digits = m[0].replace(/[^\d.,]/g, "");
  const dec = decimalSeparator(digits, hint);
  if (dec) digits = digits.split(dec === "," ? "." : ",").join("").replace(dec, ".");
  else digits = digits.replace(/[.,]/g, "");
  const n = Number(digits);
  if (!Number.isFinite(n)) return null;
  return negative ? -n : n;
}

export function parsePercent(text: string | null | undefined): number | null {
  if (!text) return null;
  const m = text.match(/(\d{1,2}(?:[.,]\d+)?)/);
  return m ? Number(m[1].replace(",", ".")) : null;
}

/** Write `value` like `original` was written: same currency sign, unit, separators and decimals. */
export function formatLike(original: string, value: number, hint?: string | null): string {
  const m = original.match(/\d[\d.,\s ]*\d|\d/);
  if (!m || m.index === undefined) return value.toFixed(2);
  const num = m[0];
  const signInside = /\S\s*[-−]\s*$/.test(original.slice(0, m.index)); // "€-636,38": the minus goes after the €
  let prefix = original.slice(0, m.index).replace(/[-−]/g, "");
  const suffix = original.slice(m.index + num.length);
  const compact = num.replace(/[\s ]/g, "");
  let dec = decimalSeparator(compact, hint);
  let thousands: string | null = null;
  if (dec) {
    const other = dec === "," ? "." : ",";
    thousands = compact.includes(other) ? other : null;
  } else if (compact.includes(",") || compact.includes(".")) thousands = compact.includes(",") ? "," : ".";
  const space = num.match(/\d([\s ])\d{3}/);
  if (space) thousands = space[1];
  let decimals = dec ? compact.split(dec).pop()!.length : 0;
  if (!decimals && Math.round(value) !== value) {
    decimals = 2;
    dec = dec ?? (thousands === "." ? "," : ".");
  }
  const factor = 10 ** decimals;
  const q = Math.round(Math.abs(value) * factor + 1e-9) / factor;
  const sign = value < 0 && q !== 0 ? "-" : "";
  const [rawInt, frac = ""] = q.toFixed(decimals).split(".");
  let intPart = rawInt;
  if (thousands) intPart = intPart.replace(/\B(?=(\d{3})+(?!\d))/g, thousands);
  const body = intPart + (decimals ? (dec ?? ".") + frac : "");
  prefix = prefix || "";
  return prefix.trim() && !signInside ? `${sign}${prefix}${body}${suffix}` : `${prefix}${sign}${body}${suffix}`;
}

export const round2 = (n: number) => Math.round((n + Number.EPSILON) * 100) / 100;
