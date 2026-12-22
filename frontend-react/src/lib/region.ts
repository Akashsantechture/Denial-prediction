import type { RegionCode } from '../types';

export interface RegionConfig {
  code: RegionCode;
  name: string;
  fullName: string;
  regulator: string;
  currency: 'AED' | 'SAR';
  locale: string;
}

export const REGIONS: Record<RegionCode, RegionConfig> = {
  uae: { code: 'uae', name: 'UAE', fullName: 'United Arab Emirates', regulator: 'CHI', currency: 'AED', locale: 'en-AE' },
  ksa: { code: 'ksa', name: 'KSA', fullName: 'Kingdom of Saudi Arabia', regulator: 'CCHI', currency: 'SAR', locale: 'en-SA' },
};

const REGION_KEY = 'claimai-region';

/** The region is fixed for the life of the page: switching saves it and reloads. */
export function currentRegion(): RegionCode {
  const saved = localStorage.getItem(REGION_KEY);
  return saved === 'ksa' ? 'ksa' : 'uae';
}

export function switchRegion(next: RegionCode) {
  if (next === currentRegion()) return;
  localStorage.setItem(REGION_KEY, next);
  window.location.reload();
}

// Analyst pipeline switches, read before each session and chat call.
const K_THYNK = 'analyst-use-thynk';
const K_RAG = 'analyst-use-rag';
export const settings = {
  useThynk: () => localStorage.getItem(K_THYNK) !== 'false',
  useRag: () => localStorage.getItem(K_RAG) !== 'false',
  setThynk: (v: boolean) => localStorage.setItem(K_THYNK, String(v)),
  setRag: (v: boolean) => localStorage.setItem(K_RAG, String(v)),
};

export function formatMoney(amount: number, region: RegionCode, minDigits = 2) {
  const r = REGIONS[region];
  return `${r.currency} ${amount.toLocaleString(r.locale, { minimumFractionDigits: minDigits, maximumFractionDigits: 2 })}`;
}
