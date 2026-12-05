"use client";

import { useEffect, useState, useCallback } from "react";
import { useRouter } from "next/navigation";
import TopNav from "@/components/TopNav";
import SpotlightCard from "@/components/SpotlightCard";
import { API_BASE, clearSession, getSavedUser, getToken, UserInfo } from "@/lib/api";

interface DocItem {
  id: string;
  filename: string;
  allowed_roles: string[];
  pii_risks?: string[];
  total_pages: number;
  status: string;
}

const ALL_ROLES = ["ADMIN", "FINANCE", "HR", "INTERN"];

export default function DocumentsPage() {
  const router = useRouter();
  const [user, setUser] = useState<UserInfo | null>(null);
  const [docs, setDocs] = useState<DocItem[]>([]);
  const [loading, setLoading] = useState(true);

  const [file, setFile] = useState<File | null>(null);
  const [selectedRoles, setSelectedRoles] = useState<string[]>(["ADMIN", "FINANCE"]);
  const [uploading, setUploading] = useState(false);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<{ type: "ok" | "err"; msg: string } | null>(null);

  const fetchDocs = useCallback(async () => {
    const token = getToken();
    if (!token) {
      router.push("/");
      return;
    }
    setLoading(true);
    try {
      const res = await fetch(`${API_BASE}/docs/list`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (res.status === 401) {
        clearSession();
        router.push("/");
        return;
      }
      if (!res.ok) throw new Error("Failed to fetch documents");
      const data = await res.json();
      setDocs(data);
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : "Could not load documents";
      setFeedback({ type: "err", msg });
    } finally {
      setLoading(false);
    }
  }, [router]);

  useEffect(() => {
    const saved = getSavedUser();
    const token = getToken();
    if (!saved || !token) {
      router.push("/");
      return;
    }
    setUser(saved);
    fetchDocs();
  }, [router, fetchDocs]);

  function toggleRole(role: string) {
    if (role === "ADMIN") return;
    setSelectedRoles((prev) =>
      prev.includes(role) ? prev.filter((r) => r !== role) : [...prev, role]
    );
  }

  async function handleUpload(e: React.FormEvent) {
    e.preventDefault();
    if (!file) return;

    const token = getToken();
    if (!token) return;

    setFeedback(null);
    setUploading(true);
    try {
      const formData = new FormData();
      formData.append("file", file);
      formData.append("allowed_roles", selectedRoles.join(","));

      const res = await fetch(`${API_BASE}/docs/upload`, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}` },
        body: formData,
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.detail || "Upload failed");
      }
      const piiNote =
        data.pii_risks && data.pii_risks.length > 0
          ? ` | PII Detected: [${data.pii_risks.join(", ")}]`
          : " | Clean (0 PII)";
      setFeedback({
        type: "ok",
        msg: `Indexed "${data.filename}" (${data.total_pages} pages) for [${data.allowed_roles.join(", ")}]${piiNote}`,
      });
      setFile(null);
      await fetchDocs();
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : "Upload failed";
      setFeedback({ type: "err", msg });
    } finally {
      setUploading(false);
    }
  }

  async function handleDelete(docId: string, filename: string) {
    const token = getToken();
    if (!token) return;
    setDeletingId(docId);
    setFeedback(null);
    try {
      const res = await fetch(`${API_BASE}/docs/${docId}`, {
        method: "DELETE",
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) {
        const d = await res.json().catch(() => ({}));
        throw new Error(d.detail || "Delete failed");
      }
      setFeedback({ type: "ok", msg: `Removed "${filename}" and invalidated org Redis cache.` });
      await fetchDocs();
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : "Delete failed";
      setFeedback({ type: "err", msg });
    } finally {
      setDeletingId(null);
    }
  }

  const isAdmin = user?.role === "ADMIN";

  return (
    <div className="relative min-h-screen flex flex-col bg-[#0B0B0C] text-white overflow-hidden">
      <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(ellipse_75%_50%_at_20%_10%,rgba(138,141,147,0.10),transparent_60%)]" />
      <div className="pointer-events-none absolute inset-0 bg-grain" />

      <TopNav user={user} />

      <main className="relative z-10 flex-1 max-w-7xl w-full mx-auto px-6 md:px-8 py-10 space-y-8 animate-blur-in">
        <div className="flex flex-wrap items-end justify-between gap-4 border-b border-white/[0.08] pb-6">
          <div className="space-y-2">
            <span className="inline-block px-3 py-1 rounded-full border border-white/15 bg-white/[0.03] text-[#8A8D93] text-xs font-medium">
              Knowledge Perimeter / SQL-Level RBAC
            </span>
            <h1 className="text-3xl md:text-4xl font-normal tracking-[-0.03em] text-white">
              Document &amp;{" "}
              <span className="font-serif italic text-[#C6F432]">access</span> matrix.
            </h1>
          </div>
          <div className="font-mono text-xs px-3.5 py-1.5 rounded-full bg-[#131417] border border-white/10 text-[#8A8D93]">
            Visible to <span className="text-[#C6F432]">{user?.role}</span>: {docs.length} files
          </div>
        </div>

        {feedback && (
          <div
            className={`p-4 rounded-2xl border font-mono text-xs ${
              feedback.type === "ok"
                ? "bg-[#151D12]/90 border-[#C6F432]/40 text-[#E6F8AD]"
                : "bg-[#2A1416]/90 border-[#EF4444]/50 text-[#FCA5A5]"
            }`}
          >
            {feedback.msg}
          </div>
        )}

        {/* PDF Ingestion Panel */}
        <SpotlightCard className="p-6">
          {!isAdmin ? (
            <div className="flex flex-wrap items-center justify-between gap-4 text-xs">
              <span className="text-[#8A8D93]">
                Upload restricted: Role <strong className="text-white">{user?.role}</strong> has read-only access to authorized documents.
              </span>
              <span className="px-3 py-1 rounded-full border border-white/15 text-[#8A8D93] font-mono text-[11px]">
                READ-ONLY
              </span>
            </div>
          ) : (
            <form onSubmit={handleUpload} className="space-y-5">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-white/[0.08] pb-3.5">
                <h2 className="text-sm font-medium text-white">Ingest New Compliance PDF (Max 10MB)</h2>
                <span className="font-mono text-[11px] text-[#8A8D93]">
                  PII Risk Scan + 384-dim pgvector + TSVECTOR
                </span>
              </div>

              <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-end">
                <div className="lg:col-span-5 space-y-2">
                  <label className="block text-xs text-[#8A8D93]">Select PDF File</label>
                  <input
                    type="file"
                    accept=".pdf"
                    onChange={(e) => setFile(e.target.files?.[0] || null)}
                    className="w-full text-xs font-mono text-white/80 bg-[#0B0B0C] border border-white/15 rounded-xl p-2 file:mr-3 file:py-1.5 file:px-3.5 file:rounded-full file:border-0 file:bg-[#C6F432] file:text-[#0B0B0C] file:font-semibold file:cursor-pointer"
                  />
                </div>

                <div className="lg:col-span-4 space-y-2">
                  <label className="block text-xs text-[#8A8D93]">Authorized Roles</label>
                  <div className="flex flex-wrap gap-2">
                    {ALL_ROLES.map((role) => {
                      const active = selectedRoles.includes(role);
                      return (
                        <button
                          key={role}
                          type="button"
                          onClick={() => toggleRole(role)}
                          className={`px-3 py-1.5 rounded-full font-mono text-[11px] border transition-colors cursor-pointer ${
                            active
                              ? "bg-[#C6F432] text-[#0B0B0C] border-[#C6F432] font-semibold"
                              : "bg-[#0B0B0C] text-[#8A8D93] border-white/15 hover:text-white"
                          }`}
                        >
                          {role}
                        </button>
                      );
                    })}
                  </div>
                </div>

                <div className="lg:col-span-3 flex justify-end">
                  <button
                    type="submit"
                    disabled={!file || uploading}
                    className="w-full px-5 py-2.5 rounded-full bg-[#C6F432] text-[#0B0B0C] text-xs font-semibold tracking-wide disabled:opacity-40 cursor-pointer"
                  >
                    {uploading ? "Scanning & Indexing..." : "Upload & Index"}
                  </button>
                </div>
              </div>
            </form>
          )}
        </SpotlightCard>

        {/* RBAC Access Matrix Table */}
        <SpotlightCard>
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="border-b border-white/[0.08] bg-[#0B0B0C]/60 font-mono text-[11px] uppercase tracking-wider text-[#8A8D93]">
                  <th className="py-4 px-5">Document</th>
                  <th className="py-4 px-4">Pages</th>
                  <th className="py-4 px-4">PII Risk Scan</th>
                  <th className="py-4 px-4">Status</th>
                  {ALL_ROLES.map((r) => (
                    <th key={r} className="py-4 px-3 text-center">
                      {r}
                    </th>
                  ))}
                  {isAdmin && <th className="py-4 px-5 text-right">Action</th>}
                </tr>
              </thead>
              <tbody className="divide-y divide-white/[0.06] text-xs">
                {loading ? (
                  <tr>
                    <td colSpan={9} className="py-10 text-center font-mono text-[#8A8D93]">
                      Loading documents...
                    </td>
                  </tr>
                ) : docs.length === 0 ? (
                  <tr>
                    <td colSpan={9} className="py-10 text-center font-mono text-[#8A8D93]">
                      No documents accessible for role [{user?.role}].
                    </td>
                  </tr>
                ) : (
                  docs.map((doc) => (
                    <tr key={doc.id} className="hover:bg-white/[0.02] transition-colors">
                      <td className="py-4 px-5 font-medium text-white">{doc.filename}</td>
                      <td className="py-4 px-4 font-mono text-[#8A8D93]">{doc.total_pages}</td>
                      <td className="py-4 px-4 font-mono">
                        {doc.pii_risks && doc.pii_risks.length > 0 ? (
                          <span className="px-2.5 py-0.5 rounded-full text-[10px] bg-white text-[#0B0B0C] font-semibold">
                            {doc.pii_risks.join(", ")}
                          </span>
                        ) : (
                          <span className="text-[#8A8D93] text-[10px]">CLEAN</span>
                        )}
                      </td>
                      <td className="py-4 px-4 font-mono">
                        <span className="px-2.5 py-0.5 rounded-full text-[10px] border border-[#C6F432]/35 text-[#C6F432] bg-[#C6F432]/10">
                          {doc.status}
                        </span>
                      </td>
                      {ALL_ROLES.map((r) => {
                        const allowed = doc.allowed_roles.includes(r);
                        return (
                          <td key={r} className="py-4 px-3 text-center font-mono text-[10px]">
                            {allowed ? (
                              <span className="px-2.5 py-0.5 rounded-full bg-[#C6F432]/15 text-[#C6F432] border border-[#C6F432]/30">
                                ALLOW
                              </span>
                            ) : (
                              <span className="px-2.5 py-0.5 rounded-full bg-white/[0.04] text-white/30 border border-white/[0.08]">
                                LOCKED
                              </span>
                            )}
                          </td>
                        );
                      })}
                      {isAdmin && (
                        <td className="py-4 px-5 text-right">
                          <button
                            onClick={() => handleDelete(doc.id, doc.filename)}
                            disabled={deletingId === doc.id}
                            className="font-mono text-[11px] px-3 py-1 rounded-full border border-[#EF4444]/40 text-[#FCA5A5] hover:bg-[#EF4444]/15 cursor-pointer disabled:opacity-40"
                          >
                            {deletingId === doc.id ? "..." : "Delete"}
                          </button>
                        </td>
                      )}
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </SpotlightCard>
      </main>
    </div>
  );
}