// Padel Racket Finder — scoring core.
// Mirrors the JS in index.html; keep both in sync until the move to Next.js/Astro.

export type Lang = "ru" | "sr";
export type Shape = "round" | "teardrop" | "diamond";
export type Level3 = "low" | "medium" | "high";
export type Core = "soft" | "medium" | "hard";
export type RatingKey = "power" | "control" | "maneuver" | "comfort" | "sweetSpot";
export type Ratings = Record<RatingKey, number>; // 1–10

export interface Racket {
  id: string; // also the slug
  brand: string;
  model: string;
  year?: number | null;
  shape: Shape;
  balance: Level3;
  weightG: [number, number];
  core: Core;
  surface: string;
  ratings: Ratings;
  minLevel: 1 | 2 | 3 | 4;
  why: Record<Lang, string>;
  image?: string; // e.g. img/rackets/<id>.webp
  imageCredit?: string; // photo source, shown on the card
  forWomen?: boolean; // women's model: hidden for "male", +4 for "female"
  draft?: boolean; // ratings/why not yet reviewed by Vlad
  source?: string; // where specs came from: "padelmanija", "manual"
}

export interface Shop {
  id: string;
  name: string;
  city: string;
  url: string;
  hasTestRackets: boolean;
}

export interface Offer {
  racketId: string;
  shopId: string;
  priceRsd: number;
  inStock: boolean;
  url: string;
  checkedAt: string; // ISO date
  shopsCount?: number; // demo: aggregated offer from a price comparator
  preorder?: boolean;
}

export interface Answers {
  level: 1 | 2 | 3 | 4;
  gender: "male" | "female" | "any";
  style: "attack" | "defense" | "allround";
  side: "left" | "right" | "any";
  pain: "no" | "sometimes" | "yes";
  weight: "light" | "medium" | "heavy" | "any";
  core: Core | "any";
  budget: number; // RSD, Infinity = no limit
}

export interface Question {
  id: keyof Answers;
  options: { value: Answers[keyof Answers] }[];
}

export const QUESTIONS: Question[] = [
  { id: "level", options: [{ value: 1 }, { value: 2 }, { value: 3 }, { value: 4 }] },
  { id: "gender", options: [{ value: "male" }, { value: "female" }, { value: "any" }] },
  { id: "style", options: [{ value: "attack" }, { value: "defense" }, { value: "allround" }] },
  { id: "side", options: [{ value: "left" }, { value: "right" }, { value: "any" }] },
  { id: "pain", options: [{ value: "no" }, { value: "sometimes" }, { value: "yes" }] },
  { id: "weight", options: [{ value: "light" }, { value: "medium" }, { value: "heavy" }, { value: "any" }] },
  { id: "core", options: [{ value: "soft" }, { value: "medium" }, { value: "hard" }, { value: "any" }] },
  { id: "budget", options: [{ value: 15000 }, { value: 25000 }, { value: 35000 }, { value: Infinity }] },
];

const avgWeight = (r: Racket) => (r.weightG[0] + r.weightG[1]) / 2;

export function weightsFor(a: Answers): Ratings {
  const w: Ratings = { power: 1, control: 1, maneuver: 1, comfort: 0.5, sweetSpot: 0.5 };
  if (a.style === "attack") { w.power += 1.5; w.control -= 0.3; }
  if (a.style === "defense") { w.control += 1.5; w.power -= 0.5; }
  if (a.side === "left") w.power += 0.5;
  if (a.side === "right") w.control += 0.5;
  if (a.level <= 2) { w.sweetSpot += 1.5; w.comfort += 0.5; w.maneuver += 0.5; }
  if (a.pain === "sometimes") w.comfort += 1;
  if (a.pain === "yes") w.comfort += 2.5;
  if (a.weight === "light") w.maneuver += 1;
  if (a.gender === "female") { w.maneuver += 0.5; w.comfort += 0.5; }
  return w;
}

export function passesHardFilters(r: Racket, a: Answers, offer?: Offer, checkBudget = true): boolean {
  if (!offer || !offer.inStock) return false;
  if (checkBudget && offer.priceRsd > a.budget * 1.1) return false;
  if (r.minLevel > a.level + 1) return false;
  if (a.gender === "male" && r.forWomen) return false;
  if (a.pain === "yes" && (r.core === "hard" || (r.balance === "high" && avgWeight(r) > 370))) return false;
  return true;
}

export function scoreRacket(r: Racket, a: Answers): number {
  const w = weightsFor(a);
  const keys = Object.keys(w) as RatingKey[];
  const sumW = keys.reduce((s, k) => s + w[k], 0);
  let score = (keys.reduce((s, k) => s + w[k] * r.ratings[k], 0) / sumW) * 10;

  if (r.minLevel === a.level + 1) score -= 8;
  if (r.shape === "diamond" && a.level <= 2) score -= 10;
  if (r.shape === "round" && a.style === "attack" && a.level >= 3) score -= 5;
  if (a.core !== "any" && r.core !== a.core) score -= 6;
  if (a.weight === "light" && avgWeight(r) > 365) score -= 8;
  if (a.weight === "heavy" && avgWeight(r) < 360) score -= 5;
  if (a.pain === "sometimes" && r.core === "hard") score -= 8;
  if (a.gender === "female" && r.forWomen) score += 4;

  return Math.max(0, Math.min(100, Math.round(score)));
}

export interface Match {
  racket: Racket;
  offer: Offer;
  score: number;
  overBudget: boolean;
}

/** Best offer (cheapest in stock) per racket. */
export function bestOffers(offers: Offer[]): Map<string, Offer> {
  const m = new Map<string, Offer>();
  for (const o of offers) {
    if (!o.inStock) continue;
    const cur = m.get(o.racketId);
    if (!cur || o.priceRsd < cur.priceRsd) m.set(o.racketId, o);
  }
  return m;
}

/** Top-N rackets. If fewer than N fit the budget, fill with the closest over-budget ones (flagged). */
export function findRackets(rackets: Racket[], offers: Offer[], a: Answers, n = 3): Match[] {
  const best = bestOffers(offers);
  const scored = (checkBudget: boolean) =>
    rackets
      .filter((r) => passesHardFilters(r, a, best.get(r.id), checkBudget))
      .map((r) => {
        const offer = best.get(r.id)!;
        return { racket: r, offer, score: scoreRacket(r, a), overBudget: offer.priceRsd > a.budget * 1.1 };
      })
      .sort((x, y) => y.score - x.score);

  const inBudget = scored(true);
  if (inBudget.length >= n) return inBudget.slice(0, n);
  const extra = scored(false)
    .filter((m) => m.overBudget)
    .sort((x, y) => x.offer.priceRsd - y.offer.priceRsd)
    .slice(0, n - inBudget.length);
  return [...inBudget, ...extra];
}
