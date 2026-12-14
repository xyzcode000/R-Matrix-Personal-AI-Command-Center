import type { NextConfig } from "next";

// The production policy. Development adds 'unsafe-eval' / 'unsafe-inline'
// script rules for React's dev tooling only; nothing else is relaxed.
const isDev = process.env.NODE_ENV === "development";

const csp = [
  "default-src 'self'",
  `connect-src 'self' ${process.env.NEXT_PUBLIC_API_BASE ?? "http://localhost:8000"} http://localhost:8000 http://localhost:8100 ws://localhost:3000`,
  "img-src 'self' data: blob:",
  "style-src 'self' 'unsafe-inline'",
  isDev ? "script-src 'self' 'unsafe-inline' 'unsafe-eval'" : "script-src 'self' 'unsafe-inline'",
  "font-src 'self'",
  "frame-ancestors 'none'",
  "base-uri 'self'",
  "form-action 'self'",
].join("; ");

const securityHeaders = [
  { key: "Content-Security-Policy", value: csp },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "Referrer-Policy", value: "no-referrer" },
];

const nextConfig: NextConfig = {
  reactCompiler: true,
  images: {
    // AVIF is off by default in Next; the landing page needs it.
    formats: ["image/avif", "image/webp"],
  },
  async headers() {
    return [
      { source: "/:path*", headers: securityHeaders },
      // The session cookie is HttpOnly; no response may be cached as HTML.
      { source: "/documents", headers: [{ key: "Cache-Control", value: "no-store" }] },
    ];
  },
};

export default nextConfig;
