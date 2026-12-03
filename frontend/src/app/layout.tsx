import type { Metadata } from "next";
import { Plus_Jakarta_Sans, JetBrains_Mono, Instrument_Serif } from "next/font/google";
import "./globals.css";

const jakarta = Plus_Jakarta_Sans({
  subsets: ["latin"],
  weight: ["300", "400", "500", "600", "700"],
  variable: "--font-jakarta",
});

const jbMono = JetBrains_Mono({
  subsets: ["latin"],
  weight: ["400", "500"],
  variable: "--font-jb-mono",
});

const instrumentSerif = Instrument_Serif({
  subsets: ["latin"],
  weight: ["400"],
  style: ["normal", "italic"],
  variable: "--font-instrument-serif",
});

export const metadata: Metadata = {
  title: "VeilGuard | Enterprise Zero-Trust AI Gateway",
  description: "RBAC-enforced RAG, PII redaction firewall, and LLM FinOps gateway.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html
      lang="en"
      className={`${jakarta.variable} ${jbMono.variable} ${instrumentSerif.variable}`}
    >
      <body className="bg-[#0B0B0C] text-white font-sans antialiased selection:bg-[#C6F432] selection:text-[#0B0B0C]">
        {children}
      </body>
    </html>
  );
}