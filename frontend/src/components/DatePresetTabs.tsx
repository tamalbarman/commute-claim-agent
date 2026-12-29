import { useCallback, useLayoutEffect, useRef, useState } from 'react';

export interface PresetOption<T extends string> {
  id: T;
  label: string;
}

interface DatePresetTabsProps<T extends string> {
  options: PresetOption<T>[];
  value: T;
  onChange: (id: T) => void;
  loading?: boolean;
}

/**
 * Segmented control with a hardware-accelerated sliding active pill indicator.
 */
export function DatePresetTabs<T extends string>({
  options,
  value,
  onChange,
  loading = false,
}: DatePresetTabsProps<T>) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const btnRefs = useRef<Partial<Record<T, HTMLButtonElement | null>>>({});
  const [indicator, setIndicator] = useState<{
    left: number;
    width: number;
    ready: boolean;
  }>({ left: 0, width: 0, ready: false });
  const [animateSlide, setAnimateSlide] = useState(false);

  const measure = useCallback(() => {
    const container = containerRef.current;
    const activeBtn = btnRefs.current[value];
    if (!container || !activeBtn) {
      setIndicator((prev) => (prev.ready ? { ...prev, ready: false } : prev));
      return;
    }
    const left = activeBtn.offsetLeft;
    const width = activeBtn.offsetWidth;
    setIndicator((prev) => {
      if (prev.ready && prev.left === left && prev.width === width) {
        return prev;
      }
      return { left, width, ready: true };
    });
  }, [value]);

  useLayoutEffect(() => {
    measure();
    // Enable glide transition only after initial position has painted
    const raf = window.requestAnimationFrame(() => setAnimateSlide(true));
    return () => window.cancelAnimationFrame(raf);
  }, [measure]);

  useLayoutEffect(() => {
    const container = containerRef.current;
    if (!container || typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver(() => measure());
    ro.observe(container);
    return () => ro.disconnect();
  }, [measure]);

  return (
    <div
      ref={containerRef}
      role="tablist"
      aria-label="Date range presets"
      className="relative inline-flex max-w-full items-center overflow-x-auto no-scrollbar rounded-full bg-white dark:bg-[#12151c] p-1 border border-black/[0.06] dark:border-white/[0.07] shadow-sm select-none"
    >
      {/* Sliding active pill */}
      <span
        aria-hidden="true"
        style={{
          width: `${indicator.width}px`,
          transform: `translate3d(${indicator.left}px, 0, 0)`,
          transition: animateSlide
            ? 'transform 0.34s cubic-bezier(0.22, 1, 0.36, 1), width 0.34s cubic-bezier(0.22, 1, 0.36, 1), opacity 0.2s ease'
            : 'none',
        }}
        className={`pointer-events-none absolute top-1 bottom-1 left-0 rounded-full bg-[#0d1117] dark:bg-white shadow-[0_2px_8px_rgba(13,17,23,0.18)] dark:shadow-[0_2px_10px_rgba(0,0,0,0.35)] will-change-transform ${
          indicator.ready ? 'opacity-100' : 'opacity-0'
        } ${loading ? 'ring-2 ring-emerald-500/35 dark:ring-emerald-400/40' : ''}`}
      />

      {options.map((opt) => {
        const active = value === opt.id;
        return (
          <button
            key={opt.id}
            ref={(el) => {
              btnRefs.current[opt.id] = el;
            }}
            type="button"
            role="tab"
            aria-selected={active}
            onClick={() => onChange(opt.id)}
            className={`relative z-10 whitespace-nowrap shrink-0 rounded-full px-3 sm:px-3.5 py-1.5 sm:py-1 text-[11px] font-semibold transition-[color,transform] duration-200 ease-out active:scale-[0.94] focus:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500/60 ${
              active
                ? 'text-white dark:text-[#0d1117]'
                : 'text-slate-500 hover:text-[#0d1117] dark:text-slate-400 dark:hover:text-white'
            }`}
          >
            {opt.label}
          </button>
        );
      })}
    </div>
  );
}
