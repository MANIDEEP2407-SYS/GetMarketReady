import type { NextConfig } from "next";

const apiOrigin = process.env.API_ORIGIN ?? "http://127.0.0.1:8000";

// Cache Components stay off: almost every route shows private data, which must render per request.
const nextConfig: NextConfig = {
  poweredByHeader: false,
  output: "standalone", // apps/web/Dockerfile
  devIndicators: { position: "bottom-right" },
  // Next cuts proxied bodies off at 10 MB by default. This must stay above the API's own upload
  // limit (VIBE_MAX_ARCHIVE_BYTES plus 1 MB), so that the API is the one to refuse large files.
  experimental: { proxyClientMaxBodySize: "52mb" },
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
  // The browser only talks to this origin, so the session cookie stays first-party.
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${apiOrigin}/api/:path*` }];
  },
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "Content-Security-Policy", value: "frame-ancestors 'none'; base-uri 'self'; object-src 'none'" },
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "same-origin" },
        ],
      },
    ];
  },
};

export default nextConfig;
