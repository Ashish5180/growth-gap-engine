import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Growth Gap Workbench — POC 03",
  description: "Evidence-grounded competitor intelligence and organic acquisition experiment workbench.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className="h-full antialiased">
      <body className="min-h-full bg-[var(--bg)] text-[var(--ink)]">{children}</body>
    </html>
  );
}
