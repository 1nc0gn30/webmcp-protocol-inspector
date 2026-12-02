import assert from 'node:assert/strict';
import test from 'node:test';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const WebmcpShare = require('../public/webmcp_share.js');

test('isValidPreset accepts 0-2 only', () => {
  assert.equal(WebmcpShare.isValidPreset('0'), true);
  assert.equal(WebmcpShare.isValidPreset('2'), true);
  assert.equal(WebmcpShare.isValidPreset('3'), false);
  assert.equal(WebmcpShare.isValidPreset('-1'), false);
  assert.equal(WebmcpShare.isValidPreset('01'), false);
  assert.equal(WebmcpShare.isValidPreset(''), false);
  assert.equal(WebmcpShare.isValidPreset(null), false);
});

test('parsePresetView reads preset index, drops invalid', () => {
  assert.deepEqual(WebmcpShare.parsePresetView('?preset=1'), { preset: 1 });
  assert.deepEqual(WebmcpShare.parsePresetView('?preset=0'), { preset: 0 });
  assert.equal(WebmcpShare.parsePresetView('?preset=5'), null);
  assert.equal(WebmcpShare.parsePresetView('?preset=x'), null);
  assert.equal(WebmcpShare.parsePresetView(''), null);
});

test('buildPresetQuery round-trips through parsePresetView', () => {
  assert.deepEqual(WebmcpShare.parsePresetView(WebmcpShare.buildPresetQuery(2)), { preset: 2 });
});

test('buildPresetQuery drops invalid indices', () => {
  assert.equal(WebmcpShare.buildPresetQuery(-1), '');
  assert.equal(WebmcpShare.buildPresetQuery(3), '');
  assert.equal(WebmcpShare.buildPresetQuery('x'), '');
  assert.equal(WebmcpShare.buildPresetQuery(0), '?preset=0');
});

test('PRESET_COUNT matches the three studio presets', () => {
  assert.equal(WebmcpShare.PRESET_COUNT, 3);
});
