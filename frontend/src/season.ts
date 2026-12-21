export type SeasonId = 'winter' | 'spring' | 'summer' | 'autumn';
export type SeasonPref = 'auto' | SeasonId;

export interface SeasonMeta {
  id: SeasonId;
  label: string;
  emoji: string;
  months: string;
  accentHex: string;
  accentDarkHex: string;
  secondaryHex: string;
}

export const SEASONS: Record<SeasonId, SeasonMeta> = {
  winter: {
    id: 'winter',
    label: 'Winter',
    emoji: '❄️',
    months: 'Dec – Feb',
    accentHex: '#2563eb',
    accentDarkHex: '#60a5fa',
    secondaryHex: '#0ea5e9',
  },
  spring: {
    id: 'spring',
    label: 'Spring',
    emoji: '🌿',
    months: 'Mar – May',
    accentHex: '#059669',
    accentDarkHex: '#34d399',
    secondaryHex: '#10b981',
  },
  summer: {
    id: 'summer',
    label: 'Summer',
    emoji: '☀️',
    months: 'Jun – Aug',
    accentHex: '#d97706',
    accentDarkHex: '#fbbf24',
    secondaryHex: '#0d9488',
  },
  autumn: {
    id: 'autumn',
    label: 'Autumn',
    emoji: '🍂',
    months: 'Sep – Nov',
    accentHex: '#c2410c',
    accentDarkHex: '#fb923c',
    secondaryHex: '#e11d48',
  },
};

export function detectCurrentSeason(date = new Date()): SeasonId {
  const m = date.getMonth(); // 0=Jan ... 11=Dec
  if (m === 11 || m <= 1) return 'winter';
  if (m >= 2 && m <= 4) return 'spring';
  if (m >= 5 && m <= 7) return 'summer';
  return 'autumn';
}

export function resolveSeason(pref: SeasonPref): SeasonId {
  return pref === 'auto' ? detectCurrentSeason() : pref;
}
