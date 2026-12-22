import type { NextConfig } from "next";

// A second instance can run beside the installed one with its own API and build folder.
const api = process.env.VIDEOFORGE_API ?? "http://127.0.0.1:8003";

const nextConfig: NextConfig = {
  // The development badge sits on top of "Settings" in the lower left corner.
  devIndicators: false,
  distDir: process.env.VIDEOFORGE_DIST ?? ".next",
  // Local language models can think for minutes. The default proxy limit is 30 seconds.
  experimental: { proxyTimeout: 400_000 },
  // Suppress the "GET /... 200 in Xms" access log lines in dev.
  // Errors and compilation messages are still shown.
  logging: {
    incomingRequests: false,
  },
  async rewrites() {
    return [
      {
        source: "/api/:path*",
        destination: `${api}/api/:path*`,
      },
    ];
  },
};

export default nextConfig;
