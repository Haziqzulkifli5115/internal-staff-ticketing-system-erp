/**
 * Security headers for every page (Step 8).
 *
 * Content-Security-Policy tells the browser what the page may load and talk to: only our own files and
 * the PartsDesk API. If an attacker ever got text onto a page, it still could not load a script from
 * elsewhere, send data to another site, or show PartsDesk inside a hidden frame.
 *
 * One trade-off: Next.js puts small inline scripts in every page, so script-src needs 'unsafe-inline'.
 * The real protection against injected scripts is that React escapes everything it shows, and PartsDesk
 * never inserts raw HTML (no dangerouslySetInnerHTML). Nonce-based CSP would remove 'unsafe-inline' but
 * forces every page to be rendered per request; not worth it for an internal tool.
 */
const isDev = process.env.NODE_ENV !== "production";
const api = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

const csp = [
  "default-src 'self'",
  `script-src 'self' 'unsafe-inline'${isDev ? " 'unsafe-eval'" : ""}`, // dev server needs eval for hot reload
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob:",
  "font-src 'self'",
  `connect-src 'self' ${api}${isDev ? " ws://localhost:3000" : ""}`,
  "frame-ancestors 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  "object-src 'none'",
].join("; ");

const securityHeaders = [
  { key: "Content-Security-Policy", value: csp },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
  { key: "Cross-Origin-Opener-Policy", value: "same-origin" },
  // Browsers only obey this over HTTPS, so it is harmless on http://localhost
  ...(isDev ? [] : [{ key: "Strict-Transport-Security", value: "max-age=31536000; includeSubDomains" }]),
];

/** @type {import('next').NextConfig} */
const nextConfig = {
  poweredByHeader: false,
  output: "standalone",   // a small self-contained server for the Docker image (Step 10)
  async headers() {
    return [{ source: "/:path*", headers: securityHeaders }];
  },
};

export default nextConfig;
