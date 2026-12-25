const test = require('node:test');
const assert = require('node:assert');
const { tipFor } = require('../src/tip.js');

test('10% of 1000 is 100', () => { assert.strictEqual(tipFor(1000, 10), 100); });
test('0 bill is 0', () => { assert.strictEqual(tipFor(0, 15), 0); });
