"use client";

import { useState, ReactNode } from "react";

interface SpotlightCardProps {
  children: ReactNode;
  className?: string;
  beam?: boolean;
}

export default function SpotlightCard({
  children,
  className = "",
  beam = false,
}: SpotlightCardProps) {
  const [pos, setPos] = useState({ x: 0, y: 0 });
  const [hovered, setHovered] = useState(false);

  function handleMouseMove(e: React.MouseEvent<HTMLDivElement>) {
    const rect = e.currentTarget.getBoundingClientRect();
    setPos({
      x: e.clientX - rect.left,
      y: e.clientY - rect.top,
    });
  }

  return (
    <div
      onMouseMove={handleMouseMove}
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
      className={`relative shrink-0 rounded-2xl bg-[#131417]/95 border border-white/[0.1] shadow-[inset_0_1px_0_rgba(255,255,255,0.16)] overflow-hidden ${className}`}
    >
      {/* Magic UI Style Orbiting 1px Border Beam */}
      {beam && (
        <div
          className="pointer-events-none absolute inset-0 rounded-2xl p-[1px]"
          style={{
            WebkitMask: "linear-gradient(#fff 0 0) content-box, linear-gradient(#fff 0 0)",
            WebkitMaskComposite: "xor",
            maskComposite: "exclude",
          }}
        >
          <div
            className="absolute top-1/2 left-1/2 w-[180%] aspect-square animate-border-orbit"
            style={{
              background:
                "conic-gradient(from 0deg, transparent 0deg 305deg, rgba(198,244,50,0.85) 340deg, rgba(255,255,255,0.95) 360deg)",
            }}
          />
        </div>
      )}

      {/* Cursor-tracking glowing 1px border ring */}
      <div
        className="pointer-events-none absolute inset-0 rounded-2xl transition-opacity duration-300"
        style={{
          opacity: hovered ? 1 : 0,
          padding: "1px",
          background: `radial-gradient(280px circle at ${pos.x}px ${pos.y}px, rgba(198,244,50,0.75), rgba(255,255,255,0.22) 45%, transparent 75%)`,
          WebkitMask: "linear-gradient(#fff 0 0) content-box, linear-gradient(#fff 0 0)",
          WebkitMaskComposite: "xor",
          maskComposite: "exclude",
        }}
      />

      {/* Ultra-subtle surface sheen */}
      <div
        className="pointer-events-none absolute inset-0 transition-opacity duration-300"
        style={{
          opacity: hovered ? 1 : 0,
          background: `radial-gradient(380px circle at ${pos.x}px ${pos.y}px, rgba(198,244,50,0.06), transparent 65%)`,
        }}
      />

      <div className="relative z-10">{children}</div>
    </div>
  );
}