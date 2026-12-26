import type { Metadata } from "next";
import localFont from "next/font/local";
import "./globals.css";

const geist = localFont({
  src: "../node_modules/next/dist/next-devtools/server/font/geist-latin.woff2",
  weight: "100 900",
  variable: "--resolve-font",
});

export const metadata: Metadata = {
  title: "Resolve — Team workspace",
  description: "Set up your company workspace and bring your team together in Resolve.",
  icons: { icon: "/resolve.svg" },
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return <html lang="en" className={geist.variable}><body>{children}</body></html>;
}
