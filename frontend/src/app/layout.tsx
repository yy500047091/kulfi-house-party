import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Kulfi House Party",
  description: "A playful, couple-hosted party game with live co-host controls.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
