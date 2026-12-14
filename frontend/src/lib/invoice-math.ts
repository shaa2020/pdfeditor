/**
 * Invoice amounts computed the way the server does (backend nl_invoicing/vat.py): each line is
 * quantity x price minus its discount, rounded to the currency's cents; VAT is rounded per line.
 */

const ZERO_DECIMAL = new Set(["BIF", "CLP", "DJF", "GNF", "ISK", "JPY", "KMF", "KRW", "PYG", "RWF", "UGX", "UYI", "VND", "VUV", "XAF", "XOF", "XPF"]);
const THREE_DECIMAL = new Set(["BHD", "IQD", "JOD", "KWD", "LYD", "OMR", "TND"]);

export function currencyPlaces(currency: string): number {
  const code = currency.toUpperCase();
  if (ZERO_DECIMAL.has(code)) return 0;
  if (THREE_DECIMAL.has(code)) return 3;
  return 2;
}

/** Round half away from zero, like Python's ROUND_HALF_UP. */
export function roundMoney(value: number, currency: string): number {
  const f = 10 ** currencyPlaces(currency);
  const sign = value < 0 ? -1 : 1;
  return (sign * Math.round((Math.abs(value) + Number.EPSILON) * f)) / f;
}

const VAT_RATES: Record<string, number> = { "21": 21, "9": 9, "0": 0, exempt: 0 };

export interface MoneyLine {
  quantity: string;
  unit_price: string;
  tax_rate: string;
  vat_code?: string;
  discount_percent?: string;
}

/** The VAT code a line ends up with: under a treatment that charges no VAT, the treatment itself. */
export function effectiveCode(line: MoneyLine, chargesVat: boolean, treatment: string): string {
  if (!chargesVat) return treatment;
  return line.vat_code && (line.vat_code in VAT_RATES || line.vat_code === "custom") ? line.vat_code : "21";
}

export function lineAmounts(line: MoneyLine, currency: string, chargesVat = true, treatment = "standard") {
  const code = effectiveCode(line, chargesVat, treatment);
  const rate = code === "custom" ? Number(line.tax_rate || 0) : VAT_RATES[code] ?? 0;
  const gross = roundMoney(Number(line.quantity || 0) * Number(line.unit_price || 0), currency);
  const discount = roundMoney((gross * Number(line.discount_percent || 0)) / 100, currency);
  const net = roundMoney(gross - discount, currency);
  const tax = roundMoney((net * rate) / 100, currency);
  return { code, rate, gross, discount, net, tax, total: roundMoney(net + tax, currency) };
}

export interface VatGroup { code: string; rate: number; base: number; vat: number }

export function invoiceTotals(lines: MoneyLine[], currency: string, chargesVat = true, treatment = "standard") {
  let subtotal = 0;
  let tax = 0;
  let discount = 0;
  const groups = new Map<string, VatGroup>();
  for (const line of lines) {
    const a = lineAmounts(line, currency, chargesVat, treatment);
    subtotal += a.net;
    tax += a.tax;
    discount += a.discount;
    const key = a.code === "custom" ? `custom:${a.rate}` : a.code;
    const g = groups.get(key) ?? { code: a.code, rate: a.rate, base: 0, vat: 0 };
    g.base = roundMoney(g.base + a.net, currency);
    g.vat = roundMoney(g.vat + a.tax, currency);
    groups.set(key, g);
  }
  const order: Record<string, number> = { "21": 0, "9": 1, "0": 2, exempt: 3 };
  const breakdown = [...groups.values()].sort((a, b) => (order[a.code] ?? 9) - (order[b.code] ?? 9));
  subtotal = roundMoney(subtotal, currency);
  tax = roundMoney(tax, currency);
  return { subtotal, tax, discount: roundMoney(discount, currency), total: roundMoney(subtotal + tax, currency), breakdown };
}
