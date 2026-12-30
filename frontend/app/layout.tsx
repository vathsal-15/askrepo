import type { Metadata } from "next";
import "./globals.css";
import "./motion.css";
import "./entry.css";

export const metadata: Metadata = {
  title: "AskRepo",
  description: "Ask questions about a GitHub repository's code and history.",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en">
      <body className="font-sans antialiased">{children}</body>
    </html>
  );
}