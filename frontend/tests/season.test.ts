import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import { detectCurrentSeason, resolveSeason, SEASONS } from '../src/season.ts';

describe('season helpers', () => {
  it('defines metadata for all four seasons', () => {
    for (const key of ['winter', 'spring', 'summer', 'autumn'] as const) {
      assert.ok(SEASONS[key], `Missing season: ${key}`);
      assert.equal(SEASONS[key].id, key);
      assert.match(SEASONS[key].accentHex, /^#[0-9a-f]{6}$/i);
      assert.match(SEASONS[key].accentDarkHex, /^#[0-9a-f]{6}$/i);
    }
  });

  it('detects season for every month of the year', () => {
    assert.equal(detectCurrentSeason(new Date(2026, 0, 15)), 'winter');
    assert.equal(detectCurrentSeason(new Date(2026, 1, 15)), 'winter');
    assert.equal(detectCurrentSeason(new Date(2026, 2, 15)), 'spring');
    assert.equal(detectCurrentSeason(new Date(2026, 3, 15)), 'spring');
    assert.equal(detectCurrentSeason(new Date(2026, 4, 15)), 'spring');
    assert.equal(detectCurrentSeason(new Date(2026, 5, 15)), 'summer');
    assert.equal(detectCurrentSeason(new Date(2026, 6, 15)), 'summer');
    assert.equal(detectCurrentSeason(new Date(2026, 7, 15)), 'summer');
    assert.equal(detectCurrentSeason(new Date(2026, 8, 15)), 'autumn');
    assert.equal(detectCurrentSeason(new Date(2026, 9, 15)), 'autumn');
    assert.equal(detectCurrentSeason(new Date(2026, 10, 15)), 'autumn');
    assert.equal(detectCurrentSeason(new Date(2026, 11, 15)), 'winter');
  });

  it('resolves explicit preferences and auto mode', () => {
    assert.equal(resolveSeason('winter'), 'winter');
    assert.equal(resolveSeason('spring'), 'spring');
    assert.equal(resolveSeason('summer'), 'summer');
    assert.equal(resolveSeason('autumn'), 'autumn');
    assert.equal(resolveSeason('auto'), detectCurrentSeason());
  });
});
