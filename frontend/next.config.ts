import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Suppress the "GET /... 200 in Xms" access log lines in dev.
  // Errors and compilation messages are still shown.
  logging: {
    incomingRequests: false,
  },
  async rewrites() {
    return [
      {
        source: "/api/:path*",
        destination: "http://127.0.0.1:8003/api/:path*",
      },
    ];
  },
};

export default nextConfig;
