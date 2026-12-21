import { useState } from 'react';

/**
 * Official brand logos fetched directly from each provider's official domain
 * via Google's high-resolution favicon service (with a clean fallback badge).
 */

export interface BrandMeta {
  id: string;
  name: string;
  domain: string;
  category: 'Commute' | 'Broadband';
  tagline: string;
  website: string;
}

export const KOLKATA_BRANDS: BrandMeta[] = [
  {
    id: 'uber',
    name: 'Uber',
    domain: 'www.uber.com',
    category: 'Commute',
    tagline: 'Cab & Auto',
    website: 'https://www.uber.com/in/en/',
  },
  {
    id: 'ola',
    name: 'Ola',
    domain: 'book.olacabs.com',
    category: 'Commute',
    tagline: 'Cabs & Mini',
    website: 'https://book.olacabs.com/',
  },
  {
    id: 'yatri',
    name: 'Yatri Sathi',
    domain: 'yatrisathi.in',
    category: 'Commute',
    tagline: 'WB Govt Cab',
    website: 'https://yatrisathi.in/',
  },
  {
    id: 'rapido',
    name: 'Rapido',
    domain: 'www.rapido.bike',
    category: 'Commute',
    tagline: 'Bike & Auto',
    website: 'https://www.rapido.bike/',
  },
  {
    id: 'indrive',
    name: 'inDrive',
    domain: 'indrive.com',
    category: 'Commute',
    tagline: 'Fair Ride',
    website: 'https://indrive.com/en-in',
  },
  {
    id: 'snape',
    name: 'Snap-E',
    domain: 'snapecabs.com',
    category: 'Commute',
    tagline: 'EV Cabs',
    website: 'https://snapecabs.com/',
  },
  {
    id: 'jiofiber',
    name: 'JioFiber',
    domain: 'www.jio.com',
    category: 'Broadband',
    tagline: 'Fiber Wi-Fi',
    website: 'https://www.jio.com/selfcare/plans/fiber/fiber-prepaid-plans-home/',
  },
  {
    id: 'airtel',
    name: 'Airtel Xstream',
    domain: 'www.airtelxstream.in',
    category: 'Broadband',
    tagline: 'Xstream Fiber',
    website: 'https://www.airtelxstream.in/',
  },
];

export function matchBrand(provider: string): BrandMeta | null {
  const key = (provider || '').toLowerCase();
  if (key.includes('uber')) return KOLKATA_BRANDS[0];
  if (key.includes('ola')) return KOLKATA_BRANDS[1];
  if (key.includes('yatri')) return KOLKATA_BRANDS[2];
  if (key.includes('rapido')) return KOLKATA_BRANDS[3];
  if (key.includes('indrive') || key.includes('in drive')) return KOLKATA_BRANDS[4];
  if (key.includes('snap')) return KOLKATA_BRANDS[5];
  if (key.includes('jio')) return KOLKATA_BRANDS[6];
  if (key.includes('airtel')) return KOLKATA_BRANDS[7];
  return null;
}

interface LogoProps {
  provider: string;
  size?: 'sm' | 'md' | 'lg';
  className?: string;
}

export function BrandLogo({ provider, size = 'md', className = '' }: LogoProps) {
  const [failed, setFailed] = useState(false);
  const brand = matchBrand(provider);

  const dims =
    size === 'sm'
      ? 'h-8 w-8 rounded-lg'
      : size === 'lg'
      ? 'h-11 w-11 rounded-2xl'
      : 'h-10 w-10 rounded-xl';

  const base = `inline-flex items-center justify-center shrink-0 overflow-hidden bg-white border border-black/[0.07] dark:bg-white dark:border-white/15 shadow-sm select-none ${dims} ${className}`;

  // Ola's favicon is white/light on many domains — render its crisp official dark + lime ring mark
  if (brand?.id === 'ola') {
    return (
      <div
        className={`inline-flex items-center justify-center shrink-0 overflow-hidden bg-black shadow-sm select-none ${dims} ${className}`}
        title="Ola"
      >
        <svg viewBox="0 0 40 40" className="w-[74%] h-[74%]" aria-label="Ola">
          <circle cx="20" cy="20" r="12" fill="none" stroke="#c8f200" strokeWidth="5.2" />
          <circle cx="20" cy="20" r="4.2" fill="#ffffff" />
        </svg>
      </div>
    );
  }

  if (brand && !failed) {
    const logoUrl = `https://www.google.com/s2/favicons?domain=${encodeURIComponent(
      brand.domain
    )}&sz=128`;
    return (
      <div className={base} title={brand.name}>
        <img
          src={logoUrl}
          alt={brand.name}
          loading="lazy"
          referrerPolicy="no-referrer"
          onError={() => setFailed(true)}
          className="h-[72%] w-[72%] object-contain"
        />
      </div>
    );
  }

  const initials = (provider || '??')
    .trim()
    .split(/\s+/)
    .slice(0, 2)
    .map((w) => w[0]?.toUpperCase() || '')
    .join('');

  return (
    <div
      className={`inline-flex items-center justify-center shrink-0 font-bold text-[11px] bg-slate-200 text-slate-700 dark:bg-white/10 dark:text-white ${dims} ${className}`}
      title={provider}
    >
      {initials || '??'}
    </div>
  );
}
