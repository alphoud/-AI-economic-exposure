import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Labor Exposure & Layered Oversight Intelligence",
  description:
    "Task-level AI economic exposure & human bottleneck analytics audited by a two-layer independent agent monitor on live ATS job postings.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className="h-full antialiased dark">
      <body className="min-h-full bg-[#0B0F17] text-slate-100 font-sans">{children}</body>
    </html>
  );
}
