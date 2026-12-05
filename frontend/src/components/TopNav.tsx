"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { clearSession, loginWithDemo, UserInfo } from "@/lib/api";
import ChaosModal from "@/components/ChaosModal";

interface CommandItem {
  id: string;
  label: string;
  hint: string;
  action: () => void | Promise<void>;
}

export default function TopNav({ user }: { user: UserInfo | null }) {
  const pathname = usePathname();
  const router = useRouter();
  const [cmdOpen, setCmdOpen] = useState(false);
  const [chaosOpen, setChaosOpen] = useState(false);
  const [search, setSearch] = useState("");
  const [busyId, setBusyId] = useState<string | null>(null);

  const navLinks = [
    { href: "/chat", label: "Workspace" },
    { href: "/documents", label: "Documents" },
    { href: "/dashboard", label: "FinOps & Logs" },
  ];

  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setCmdOpen((prev) => !prev);
        setSearch("");
      } else if (e.key === "Escape") {
        setCmdOpen(false);
        setChaosOpen(false);
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  function handleLogout() {
    clearSession();
    router.push("/");
  }

  async function switchDemoRole(email: string, id: string) {
    setBusyId(id);
    try {
      await loginWithDemo(email);
      setCmdOpen(false);
      window.location.reload();
    } finally {
      setBusyId(null);
    }
  }

  const commands: CommandItem[] = [
    {
      id: "nav-chat",
      label: "Go to Workspace (Chat & Inspector)",
      hint: "/chat",
      action: () => {
        setCmdOpen(false);
        router.push("/chat");
      },
    },
    {
      id: "nav-docs",
      label: "Go to Documents & RBAC Matrix",
      hint: "/documents",
      action: () => {
        setCmdOpen(false);
        router.push("/documents");
      },
    },
    {
      id: "nav-dash",
      label: "Go to FinOps & Audit Ledger",
      hint: "/dashboard",
      action: () => {
        setCmdOpen(false);
        router.push("/dashboard");
      },
    },
    {
      id: "trigger-chaos",
      label: "Launch Chaos Attack Simulator",
      hint: "Red-Team",
      action: () => {
        setCmdOpen(false);
        setChaosOpen(true);
      },
    },
    {
      id: "role-admin",
      label: "Switch Session: Aarav Mehta (ADMIN)",
      hint: "Full Access",
      action: () => switchDemoRole("admin@fincorp.com", "role-admin"),
    },
    {
      id: "role-finance",
      label: "Switch Session: Meera Nair (FINANCE)",
      hint: "Finance Only",
      action: () => switchDemoRole("finance@fincorp.com", "role-finance"),
    },
    {
      id: "role-intern",
      label: "Switch Session: Rohan Verma (INTERN)",
      hint: "Restricted",
      action: () => switchDemoRole("intern@fincorp.com", "role-intern"),
    },
    {
      id: "logout",
      label: "Return to Landing / Sign Out",
      hint: "/",
      action: () => {
        setCmdOpen(false);
        handleLogout();
      },
    },
  ];

  const filtered = commands.filter(
    (c) =>
      c.label.toLowerCase().includes(search.toLowerCase()) ||
      c.hint.toLowerCase().includes(search.toLowerCase())
  );

  return (
    <>
      <header className="border-b border-white/[0.08] bg-[#0B0B0C]/95 sticky top-0 z-30">
        <div className="max-w-7xl mx-auto px-6 md:px-8 h-16 flex items-center justify-between gap-4">
          <div className="flex items-center gap-8">
            <Link
              href="/chat"
              className="flex items-center gap-2.5 font-semibold tracking-tight text-base text-white"
            >
              <span className="inline-flex w-6 h-6 rounded-md bg-[#C6F432] text-[#0B0B0C] font-mono text-xs items-center justify-center font-bold">
                V
              </span>
              <span>VeilGuard</span>
            </Link>

            <nav className="hidden md:flex items-center gap-1.5">
              {navLinks.map((link) => {
                const active = pathname === link.href;
                return (
                  <Link
                    key={link.href}
                    href={link.href}
                    className={`px-3.5 py-1.5 rounded-full text-xs font-medium tracking-wide transition-colors ${
                      active
                        ? "bg-[#C6F432] text-[#0B0B0C]"
                        : "text-[#8A8D93] hover:text-white"
                    }`}
                  >
                    {link.label}
                  </Link>
                );
              })}
            </nav>
          </div>

          <div className="flex items-center gap-3">
            {/* Live Gateway Telemetry Pill */}
            <div className="hidden xl:flex items-center gap-2 px-3 py-1 rounded-full border border-white/10 bg-[#131417] text-[11px] font-mono text-[#8A8D93]">
              <span className="w-1.5 h-1.5 rounded-full bg-[#C6F432] animate-pulse" />
              <span>GATEWAY ACTIVE · TLS</span>
            </div>

            {/* Chaos Attack Trigger Button */}
            <button
              onClick={() => setChaosOpen(true)}
              className="flex items-center gap-2 px-3.5 py-1.5 rounded-full border border-[#EF4444]/40 bg-[#2A1416]/50 text-[#FCA5A5] text-xs font-mono hover:bg-[#EF4444] hover:text-white transition-all cursor-pointer"
            >
              <span>⚡</span>
              <span className="font-semibold">Chaos Attack</span>
            </button>

            {/* Quick Jump Bar */}
            <button
              onClick={() => {
                setSearch("");
                setCmdOpen(true);
              }}
              className="hidden sm:flex items-center gap-3 px-3.5 py-1.5 rounded-full border border-white/10 bg-[#131417] text-xs text-[#8A8D93] hover:border-white/25 hover:text-white transition-colors cursor-pointer"
            >
              <span>Jump</span>
              <span className="font-mono text-[10px] px-1.5 py-0.5 rounded bg-white/10 text-white/80">
                ⌘K
              </span>
            </button>

            {user && (
              <div className="flex items-center gap-2 text-xs">
                <span className="text-[#8A8D93] hidden lg:inline">{user.full_name}</span>
                <span className="px-2.5 py-1 rounded-full bg-white/10 text-white font-mono text-[11px]">
                  {user.role}
                </span>
              </div>
            )}

            <button
              onClick={handleLogout}
              className="text-xs font-medium border border-white/15 rounded-full text-white/85 px-3.5 py-1.5 hover:border-[#C6F432] hover:text-[#C6F432] transition-colors cursor-pointer"
            >
              Exit
            </button>
          </div>
        </div>
      </header>

      {/* Chaos Attack Modal */}
      <ChaosModal isOpen={chaosOpen} onClose={() => setChaosOpen(false)} />

      {/* Ctrl+K Command Palette Modal */}
      {cmdOpen && (
        <div
          onClick={() => setCmdOpen(false)}
          className="fixed inset-0 z-50 bg-black/70 flex items-start justify-center pt-24 px-4"
        >
          <div
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-lg rounded-2xl bg-[#131417] border border-white/15 border-t-white/25 shadow-2xl overflow-hidden"
          >
            <div className="p-3.5 border-b border-white/10 flex items-center gap-3">
              <span className="font-mono text-xs text-[#C6F432]">&gt;</span>
              <input
                autoFocus
                type="text"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Jump to page or switch RBAC role..."
                className="flex-1 bg-transparent text-sm text-white placeholder:text-[#8A8D93] focus:outline-none"
              />
              <button
                onClick={() => setCmdOpen(false)}
                className="font-mono text-[10px] px-2 py-0.5 rounded bg-white/10 text-[#8A8D93] hover:text-white cursor-pointer"
              >
                ESC
              </button>
            </div>

            <div className="max-h-72 overflow-y-auto divide-y divide-white/[0.06]">
              {filtered.length === 0 ? (
                <div className="p-6 text-center text-xs text-[#8A8D93]">
                  No matching commands.
                </div>
              ) : (
                filtered.map((cmd) => (
                  <button
                    key={cmd.id}
                    onClick={cmd.action}
                    disabled={busyId !== null}
                    className="w-full text-left px-4 py-3 flex items-center justify-between hover:bg-white/[0.04] transition-colors cursor-pointer disabled:opacity-50"
                  >
                    <span className="text-xs font-medium text-white">
                      {busyId === cmd.id ? "Switching session..." : cmd.label}
                    </span>
                    <span className="font-mono text-[11px] text-[#C6F432]">
                      {cmd.hint}
                    </span>
                  </button>
                ))
              )}
            </div>
          </div>
        </div>
      )}
    </>
  );
}