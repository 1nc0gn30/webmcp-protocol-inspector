/**
 * WebMCP shareable preset links (pure, no DOM).
 *
 * Encodes the schema preset into a shareable query string (?preset=0|1|2)
 * and parses it back with a strict allowlist. Prefill only — pure
 * client-side render through the app's own loader.
 *
 * UMD: works as window.WebmcpShare in the browser and as a CommonJS module
 * under node for unit tests.
 */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) {
    module.exports = factory();
  } else {
    root.WebmcpShare = factory();
  }
}(typeof self !== 'undefined' ? self : this, function () {
  'use strict';

  var PRESET_COUNT = 3;

  function isValidPreset(s) {
    if (typeof s !== 'string' || s === '') return false;
    if (!/^[0-2]$/.test(s)) return false;
    return parseInt(s, 10) < PRESET_COUNT;
  }

  function parsePresetView(search) {
    var p;
    try {
      p = new URLSearchParams(search || '');
    } catch (e) {
      return null;
    }
    if (!p.has('preset')) return null;
    var v = p.get('preset');
    return isValidPreset(v) ? { preset: parseInt(v, 10) } : null;
  }

  function buildPresetQuery(idx) {
    if (typeof idx !== 'number' || idx < 0 || idx >= PRESET_COUNT) return '';
    return '?preset=' + idx;
  }

  return {
    PRESET_COUNT: PRESET_COUNT,
    isValidPreset: isValidPreset,
    parsePresetView: parsePresetView,
    buildPresetQuery: buildPresetQuery
  };
}));
