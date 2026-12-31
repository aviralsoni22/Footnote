import type { NextConfig } from 'next';

const BACKEND_URL = process.env.BACKEND_URL ?? 'http://127.0.0.1:8000';

const config: NextConfig = {
  // The browser only ever talks to this site, so the login cookie needs no cross-site rules.
  rewrites: async () => [
    { source: '/about', destination: '/about/index.html' }, // a plain page, in public
    { source: '/api/:path*', destination: `${BACKEND_URL}/:path*` },
  ],

  // No other site may show this one inside itself, to trick people into clicking.
  headers: async () => [
    { source: '/:path*', headers: [{ key: 'X-Frame-Options', value: 'DENY' }] },
  ],

  experimental: {
    // A single step of an answer can be silent for longer than the usual 30 seconds.
    proxyTimeout: 120_000,
    // More than proxy.ts lets through, so that no file is cut short.
    proxyClientMaxBodySize: `${Number(process.env.UPLOAD_MEGABYTES ?? 50) + 1}mb`,
  },

  // Compressing would hold back the live steps until the answer is complete.
  compress: false,
};

export default config;
