import { useEffect, useRef } from 'react';
import type { SeasonId } from '../season';

interface Particle {
  x: number;
  y: number;
  size: number;
  vy: number;
  vx: number;
  alpha: number;
  phase: number;
  angle: number;
  spin: number;
  colorIdx: number;
}

const SEASON_COLORS = {
  winter: {
    light: ['59,130,246', '14,165,233', '148,163,184'],
    dark: ['219,234,254', '186,230,253', '226,232,240'],
  },
  spring: {
    light: ['244,114,182', '16,185,129', '251,146,180'],
    dark: ['249,168,212', '110,231,183', '253,164,175'],
  },
  summer: {
    light: ['245,158,11', '251,191,36', '20,184,166'],
    dark: ['253,224,71', '251,191,36', '94,234,212'],
  },
  autumn: {
    light: ['194,65,12', '217,119,6', '225,29,72'],
    dark: ['251,146,60', '252,211,77', '251,113,133'],
  },
} as const;

/**
 * Feather-light 60fps ambient particle canvas for all 4 seasons:
 * - Winter: soft drifting frost snowflakes
 * - Spring: spiraling blossom petals
 * - Summer: rising golden sun-motes & bokeh
 * - Autumn: tumbling amber/terracotta leaves
 */
export function SeasonAmbient({ season }: { season: SeasonId }) {
  const canvasRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    if (reduced) return;

    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    let rafId = 0;
    let width = (canvas.width = window.innerWidth);
    let height = (canvas.height = window.innerHeight);

    const count = width < 640 ? 22 : 40;
    const particles: Particle[] = Array.from({ length: count }, () => ({
      x: Math.random() * width,
      y: Math.random() * height,
      size:
        season === 'winter'
          ? 1.4 + Math.random() * 2.4
          : season === 'summer'
          ? 2 + Math.random() * 4.5
          : 4 + Math.random() * 4.5,
      vy:
        season === 'summer'
          ? -(0.22 + Math.random() * 0.45) // gentle rising warm motes
          : season === 'winter'
          ? 0.35 + Math.random() * 0.65
          : 0.45 + Math.random() * 0.75,
      vx: -0.2 + Math.random() * 0.4,
      alpha: season === 'summer' ? 0.18 + Math.random() * 0.28 : 0.24 + Math.random() * 0.38,
      phase: Math.random() * Math.PI * 2,
      angle: Math.random() * Math.PI * 2,
      spin: (Math.random() - 0.5) * 0.035,
      colorIdx: Math.floor(Math.random() * 3),
    }));

    const onResize = () => {
      width = canvas.width = window.innerWidth;
      height = canvas.height = window.innerHeight;
    };
    window.addEventListener('resize', onResize, { passive: true });

    let t = 0;
    const draw = () => {
      t += 0.014;
      ctx.clearRect(0, 0, width, height);
      const isDark = document.documentElement.classList.contains('dark');
      const palette = SEASON_COLORS[season][isDark ? 'dark' : 'light'];

      for (const p of particles) {
        p.y += p.vy;
        p.x += p.vx + Math.sin(t + p.phase) * (season === 'autumn' ? 0.65 : 0.32);
        p.angle += p.spin;

        if (season === 'summer') {
          if (p.y < -12) {
            p.y = height + 12;
            p.x = Math.random() * width;
          }
        } else if (p.y > height + 12) {
          p.y = -12;
          p.x = Math.random() * width;
        }
        if (p.x > width + 14) p.x = -14;
        if (p.x < -14) p.x = width + 14;

        const rgb = palette[p.colorIdx];
        ctx.save();
        ctx.translate(p.x, p.y);
        ctx.rotate(p.angle);

        if (season === 'winter') {
          ctx.beginPath();
          ctx.arc(0, 0, p.size, 0, Math.PI * 2);
          ctx.fillStyle = `rgba(${rgb}, ${p.alpha})`;
          ctx.fill();
        } else if (season === 'summer') {
          const twinkle = 0.75 + 0.25 * Math.sin(t * 2.2 + p.phase);
          const grad = ctx.createRadialGradient(0, 0, 0, 0, 0, p.size * 1.8);
          grad.addColorStop(0, `rgba(${rgb}, ${p.alpha * twinkle})`);
          grad.addColorStop(1, `rgba(${rgb}, 0)`);
          ctx.fillStyle = grad;
          ctx.beginPath();
          ctx.arc(0, 0, p.size * 1.8, 0, Math.PI * 2);
          ctx.fill();
        } else if (season === 'spring') {
          // Delicate blossom petal
          ctx.beginPath();
          ctx.ellipse(0, 0, p.size, p.size * 0.55, 0, 0, Math.PI * 2);
          ctx.fillStyle = `rgba(${rgb}, ${p.alpha})`;
          ctx.fill();
        } else {
          // Tumbling autumn leaf
          ctx.beginPath();
          ctx.moveTo(0, -p.size);
          ctx.quadraticCurveTo(p.size * 0.85, 0, 0, p.size);
          ctx.quadraticCurveTo(-p.size * 0.85, 0, 0, -p.size);
          ctx.fillStyle = `rgba(${rgb}, ${p.alpha})`;
          ctx.fill();
        }

        ctx.restore();
      }

      rafId = requestAnimationFrame(draw);
    };

    rafId = requestAnimationFrame(draw);
    return () => {
      cancelAnimationFrame(rafId);
      window.removeEventListener('resize', onResize);
    };
  }, [season]);

  return (
    <canvas
      ref={canvasRef}
      aria-hidden="true"
      className="pointer-events-none fixed inset-0 z-0"
    />
  );
}
