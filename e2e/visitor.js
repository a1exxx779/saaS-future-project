// @ts-check
// The `test` of every spec here: each test is a visitor with an address of its own.
//
// The server allows an address a number of requests a minute (600, or 30 for signing in). Sent from one address, all the
// tests together pass that, and pages then stay empty: tests failed, or passed on a page without its data.
const base = require('@playwright/test');
const { createHash } = require('node:crypto');

/** An address from 198.18.0.0/16, a range reserved for tests (RFC 2544). A retry is another visitor. */
function addressOf(testInfo) {
  const [a, b] = createHash('sha256').update(`${testInfo.testId} ${testInfo.retry}`).digest();
  return `198.18.${a}.${b}`;
}

const test = base.test.extend({
  // The server reads the header because the tests reach it from 127.0.0.1, a proxy it trusts (TRUSTED_PROXY_IPS).
  extraHTTPHeaders: async ({}, use, testInfo) => {
    await use({ 'X-Forwarded-For': addressOf(testInfo) });
  },
  noRefusedRequests: [
    async ({ context }, use) => {
      /** @type {string[]} */
      const refused = [];
      context.on('response', (res) => {
        if (res.status() === 429) refused.push(new URL(res.url()).pathname);
      });
      await use(undefined);
      base.expect(refused, 'requests the server refused with 429 (too many from one address)').toEqual([]);
    },
    { auto: true },
  ],
});

module.exports = { test, expect: base.expect };
