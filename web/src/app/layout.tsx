import type { Metadata } from "next";
// Fonts ship inside the `geist` npm package (next/font/local under the hood), so builds
// never depend on reaching Google Fonts: works offline, in CI and behind proxies.
import { GeistMono } from "geist/font/mono";
import { GeistSans } from "geist/font/sans";
import "./globals.css";

export const metadata: Metadata = {
  title: "League Draft Analyzer",
  description: "Champion recommendations and draft win prediction for League of Legends.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html
      lang="en"
      className={`${GeistSans.variable} ${GeistMono.variable} h-full antialiased`}
    >
      <body className="flex min-h-full flex-col">{children}</body>
    </html>
  );
}
