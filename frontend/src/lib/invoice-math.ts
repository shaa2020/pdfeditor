/** Invoice amounts computed the way the server does: each line is rounded to the currency's cents. */

const ZERO_DECIMAL = new Set(["BIF", "CLP", "DJF", "GNF", "ISK", "JPY", "KMF", "KRW", "PYG", "RWF", "UGX", "UYI", "VND", "VUV", "XAF", "XOF", "XPF"]);
const THREE_DECIMAL = new Set(["BHD", "IQD", "JOD", "KWD", "LYD", "OMR", "TND"]);

export function currencyPlaces(currency: string): number {
  const code = currency.toUpperCase();
  if (ZERO_DECIMAL.has(code)) return 0;
  if (THREE_DECIMAL.has(code)) return 3;
  return 2;
}

/** Round half up (away from zero for positives), like Python's ROUND_HALF_UP. */
export function roundMoney(value: number, currency: string): number {
  const f = 10 ** currencyPlaces(currency);
  return Math.round((value + Number.EPSILON) * f) / f;
}

export interface MoneyLine { quantity: string; unit_price: string; tax_rate: string }

export function lineAmounts(line: MoneyLine, currency: string) {
  const net = roundMoney(Number(line.quantity || 0) * Number(line.unit_price || 0), currency);
  const tax = roundMoney(net * Number(line.tax_rate || 0) / 100, currency);
  return { net, tax, total: net + tax };
}

export function invoiceTotals(lines: MoneyLine[], currency: string) {
  let subtotal = 0;
  let tax = 0;
  for (const line of lines) {
    const a = lineAmounts(line, currency);
    subtotal += a.net;
    tax += a.tax;
  }
  subtotal = roundMoney(subtotal, currency);
  tax = roundMoney(tax, currency);
  return { subtotal, tax, total: roundMoney(subtotal + tax, currency) };
}
