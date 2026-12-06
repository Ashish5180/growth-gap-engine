"use client";

import { useEffect, useRef, useState } from "react";
import type { DefaultRunTemplate, DiscoveredCandidate } from "@/lib/types";

interface CompetitorDraft {
  name: string;
  url: string;
  competitor_type: "direct" | "indirect";
  fallback_text?: string;
  showFallback?: boolean;
  fetch_status?: string;
}

interface SavedProfile {
  productName: string;
  productUrl: string;
  productFallbackText?: string;
  category: string;
  market: string;
  goal: string;
  competitors: CompetitorDraft[];
  vocNote: string;
  llmModel: string;
}

const STORAGE_KEY = "growth_gap_last_profile_v1";

function readSavedProfile(): SavedProfile {
  const empty: SavedProfile = {
    productName: "",
    productUrl: "",
    category: "",
    market: "US",
    goal: "increase organic paying subscribers",
    competitors: [{ name: "", url: "", competitor_type: "direct" }],
    vocNote: "",
    llmModel: "gemini-flash-lite-latest",
  };
  if (typeof window === "undefined") return empty;
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return empty;
    const saved = JSON.parse(raw) as Partial<SavedProfile>;
    return {
      productName: saved.productName || "",
      productUrl: saved.productUrl || "",
      productFallbackText: saved.productFallbackText || "",
      category: saved.category || "",
      market: saved.market || "US",
      goal: saved.goal || "increase organic paying subscribers",
      competitors:
        Array.isArray(saved.competitors) && saved.competitors.length > 0
          ? saved.competitors
          : [{ name: "", url: "", competitor_type: "direct" }],
      vocNote: saved.vocNote || "",
      llmModel: saved.llmModel || "gemini-flash-lite-latest",
    };
  } catch {
    return empty;
  }
}

interface RunLauncherDialogProps {
  open: boolean;
  template: DefaultRunTemplate;
  onClose: () => void;
  onRunComplete: (runId: string) => void;
}

export function RunLauncherDialog({ open, template, onClose, onRunComplete }: RunLauncherDialogProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [initial] = useState<SavedProfile>(() => readSavedProfile());
  const [useBundledExample, setUseBundledExample] = useState(false);
  const [productName, setProductName] = useState(initial.productName);
  const [productUrl, setProductUrl] = useState(initial.productUrl);
  const [productFallbackText, setProductFallbackText] = useState(initial.productFallbackText ?? "");
  const [showProductFallback, setShowProductFallback] = useState(Boolean(initial.productFallbackText));
  const [category, setCategory] = useState(initial.category);
  const [market, setMarket] = useState(initial.market);
  const [goal, setGoal] = useState(initial.goal);
  const [competitors, setCompetitors] = useState<CompetitorDraft[]>(initial.competitors);
  const [vocNote, setVocNote] = useState(initial.vocNote);
  const [vocSampleSize, setVocSampleSize] = useState("");
  const [funnelSessions, setFunnelSessions] = useState("");
  const [funnelPaidConversions, setFunnelPaidConversions] = useState("");
  const [trendsCsvText, setTrendsCsvText] = useState("");
  const [trendsFileName, setTrendsFileName] = useState("");
  const [llmModel, setLlmModel] = useState(initial.llmModel);
  const [discovering, setDiscovering] = useState(false);
  const [discoverNote, setDiscoverNote] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    const dlg = dialogRef.current;
    if (!dlg) return;
    if (open && !dlg.open) dlg.showModal();
    else if (!open && dlg.open) dlg.close();
  }, [open]);

  useEffect(() => {
    const dlg = dialogRef.current;
    if (!dlg || "closedBy" in HTMLDialogElement.prototype) return;
    let pressedOutside = false;
    const outside = (e: PointerEvent) => {
      const r = dlg.getBoundingClientRect();
      return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
    };
    const onDown = (e: PointerEvent) => {
      pressedOutside = outside(e);
    };
    const onUp = (e: PointerEvent) => {
      if (pressedOutside && outside(e) && !submitting && !discovering) dlg.close();
    };
    dlg.addEventListener("pointerdown", onDown);
    dlg.addEventListener("pointerup", onUp);
    return () => {
      dlg.removeEventListener("pointerdown", onDown);
      dlg.removeEventListener("pointerup", onUp);
    };
  }, [submitting, discovering]);

  function loadExample() {
    setUseBundledExample(true);
    setProductName(template.product.name);
    setProductUrl(template.product.url);
    setCategory(template.product.category);
    setMarket(template.product.market);
    setGoal(template.product.goal);
    setCompetitors(
      template.competitors.map((c) => ({
        name: c.name,
        url: c.url,
        competitor_type: c.competitor_type,
      })),
    );
    setVocNote(template.voc_note);
    setDiscoverNote(null);
    setErrorMsg(null);
  }

  function clearForm() {
    setUseBundledExample(false);
    setProductName("");
    setProductUrl("");
    setCategory("");
    setMarket("US");
    setGoal("increase organic paying subscribers");
    setCompetitors([{ name: "", url: "", competitor_type: "direct" }]);
    setVocNote("");
    setTrendsCsvText("");
    setTrendsFileName("");
    setDiscoverNote(null);
    setErrorMsg(null);
  }

  async function handleAutoDiscover() {
    if (!productName.trim() || !productUrl.trim()) {
      setErrorMsg("Enter Product Name and Product URL before running Auto-Discover.");
      return;
    }
    setDiscovering(true);
    setErrorMsg(null);
    setDiscoverNote(null);
    try {
      const res = await fetch("/api/discover", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: productName,
          url: productUrl,
          category,
          market,
          goal,
          llmModel,
        }),
      });
      const data = (await res.json()) as {
        candidates?: DiscoveredCandidate[];
        notes?: string[];
        error?: string;
      };
      if (!res.ok) throw new Error(data.error || "Discovery failed.");
      const found = data.candidates ?? [];
      if (found.length === 0) {
        setDiscoverNote(
          data.notes?.[0] || "No competitors auto-discovered; add 3–5 competitor URLs below.",
        );
        return;
      }
      setUseBundledExample(false);
      setCompetitors(
        found.map((c) => ({
          name: c.name,
          url: c.url,
          competitor_type: c.competitor_type === "indirect" ? "indirect" : "direct",
          fetch_status: c.fetch_status,
        })),
      );
      const reachableCount = found.filter((c) => c.fetch_status === "ok").length;
      setDiscoverNote(
        `Found ${found.length} competitors (${reachableCount} directly reachable). Review, paste text for blocked sites, or edit before starting.`,
      );
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Auto-discovery failed.");
    } finally {
      setDiscovering(false);
    }
  }

  async function handleTrendsUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    const text = await file.text();
    setTrendsCsvText(text);
    setTrendsFileName(file.name);
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setSubmitting(true);
    setErrorMsg(null);

    if (!useBundledExample) {
      try {
        const toSave: SavedProfile = {
          productName,
          productUrl,
          productFallbackText,
          category,
          market,
          goal,
          competitors: competitors.map(({ name, url, competitor_type, fallback_text }) => ({
            name,
            url,
            competitor_type,
            fallback_text,
          })),
          vocNote,
          llmModel,
        };
        window.localStorage.setItem(STORAGE_KEY, JSON.stringify(toSave));
      } catch {
        // Ignore storage errors
      }
    }

    try {
      const res = await fetch("/api/runs", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          mode: useBundledExample ? "example_fixtures" : "live_urls",
          llmModel,
          maxLlmCalls: 12,
          product: {
            name: productName,
            url: productUrl,
            category,
            market,
            goal,
            fallback_text: productFallbackText,
          },
          competitors: competitors.map(({ name, url, competitor_type, fallback_text }) => ({
            name,
            url,
            competitor_type,
            fallback_text,
          })),
          vocNote,
          vocSampleSize: vocSampleSize ? Number(vocSampleSize) : undefined,
          trendsCsvText,
          funnelBaseline:
            funnelSessions || funnelPaidConversions
              ? {
                  sessions: funnelSessions ? Number(funnelSessions) : null,
                  paidConversions: funnelPaidConversions ? Number(funnelPaidConversions) : null,
                }
              : undefined,
        }),
      });
      const data = (await res.json()) as { runId?: string; error?: string };
      if (!res.ok || !data.runId) {
        throw new Error(data.error || "Pipeline run failed.");
      }
      onRunComplete(data.runId);
      dialogRef.current?.close();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to run pipeline.");
    } finally {
      setSubmitting(false);
    }
  }

  const busy = submitting || discovering;

  return (
    <dialog
      ref={dialogRef}
      closedby={busy ? "none" : "any"}
      aria-labelledby="run-launcher-title"
      onClose={() => {
        if (dialogRef.current) dialogRef.current.returnValue = "";
        onClose();
      }}
      onCancel={(e) => {
        if (busy) e.preventDefault();
      }}
      className="m-auto w-[min(600px,94vw)] max-h-[88dvh] rounded-2xl p-0 shadow-xl"
    >
      <form onSubmit={handleSubmit} className="flex max-h-[88dvh] flex-col">
        <div className="flex items-center justify-between border-b border-[var(--border)] px-6 py-4">
          <h1 id="run-launcher-title" className="text-base font-semibold text-[var(--ink)]">
            New Analysis Run
          </h1>
          <div className="flex items-center gap-3">
            <button
              type="button"
              disabled={busy}
              onClick={useBundledExample ? clearForm : loadExample}
              className="text-xs font-medium text-[var(--accent)] hover:underline disabled:opacity-40"
            >
              {useBundledExample ? "Clear form" : "Load example"}
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => dialogRef.current?.close()}
              className="rounded-lg px-2.5 py-1 text-sm text-[var(--ink-muted)] hover:bg-[var(--rail)] disabled:opacity-40"
            >
              Close
            </button>
          </div>
        </div>

        <div className="space-y-4 overflow-y-auto px-6 py-5 text-sm">
          {useBundledExample && (
            <div className="flex items-center justify-between rounded-xl border border-[var(--verified-border)] bg-[var(--verified-bg)] px-3.5 py-2 text-xs text-[var(--verified)]">
              <span>Using bundled offline fixtures (Demo Photo Editor + Trends CSV + 20-claim eval).</span>
              <button type="button" onClick={clearForm} className="font-medium underline">
                Switch to real URL
              </button>
            </div>
          )}

          {/* Product Details */}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <label className="block">
              <span className="mb-1 block text-xs font-medium text-[var(--ink-muted)]">Product Name</span>
              <input
                required
                disabled={useBundledExample}
                placeholder="e.g. Acme Analytics"
                value={productName}
                onChange={(e) => setProductName(e.target.value)}
                className="w-full rounded-lg border border-[var(--border)] px-3 py-1.5 disabled:bg-[var(--surface-subtle)]"
              />
            </label>
            <label className="block">
              <span className="mb-1 flex items-center justify-between text-xs font-medium text-[var(--ink-muted)]">
                <span>Product URL (auto-fetched)</span>
                {!useBundledExample && (
                  <button
                    type="button"
                    onClick={() => setShowProductFallback((v) => !v)}
                    className="font-normal text-[var(--accent)] hover:underline"
                  >
                    {showProductFallback ? "Hide text" : "Paste text"}
                  </button>
                )}
              </span>
              <input
                required
                disabled={useBundledExample}
                type="text"
                inputMode="url"
                placeholder="https://yourproduct.com"
                value={productUrl}
                onChange={(e) => setProductUrl(e.target.value)}
                className="w-full rounded-lg border border-[var(--border)] px-3 py-1.5 font-mono text-xs disabled:bg-[var(--surface-subtle)]"
              />
            </label>
            {showProductFallback && !useBundledExample && (
              <label className="block sm:col-span-2">
                <span className="mb-1 block text-xs font-medium text-[var(--ink-muted)]">
                  Product Page Text Fallback (use if your site blocks automated fetching with 403/429)
                </span>
                <textarea
                  rows={2}
                  value={productFallbackText}
                  onChange={(e) => setProductFallbackText(e.target.value)}
                  placeholder="Paste product title, price, description, or features from your page..."
                  className="w-full rounded-lg border border-[var(--border)] bg-[var(--surface-subtle)] px-3 py-1.5 text-xs"
                />
              </label>
            )}
            <label className="block">
              <span className="mb-1 block text-xs font-medium text-[var(--ink-muted)]">
                Category <span className="text-[var(--ink-subtle)]">(optional)</span>
              </span>
              <input
                disabled={useBundledExample}
                placeholder="Auto-inferred from site if blank"
                value={category}
                onChange={(e) => setCategory(e.target.value)}
                className="w-full rounded-lg border border-[var(--border)] px-3 py-1.5 disabled:bg-[var(--surface-subtle)]"
              />
            </label>
            <label className="block">
              <span className="mb-1 block text-xs font-medium text-[var(--ink-muted)]">Target Market</span>
              <input
                disabled={useBundledExample}
                placeholder="US, IN, UK, Global..."
                value={market}
                onChange={(e) => setMarket(e.target.value)}
                className="w-full rounded-lg border border-[var(--border)] px-3 py-1.5 disabled:bg-[var(--surface-subtle)]"
              />
            </label>
          </div>

          <label className="block">
            <span className="mb-1 block text-xs font-medium text-[var(--ink-muted)]">Primary Goal</span>
            <input
              disabled={useBundledExample}
              value={goal}
              onChange={(e) => setGoal(e.target.value)}
              className="w-full rounded-lg border border-[var(--border)] px-3 py-1.5 disabled:bg-[var(--surface-subtle)]"
            />
          </label>

          {/* Competitors + Auto-Discover */}
          {!useBundledExample && (
            <div className="space-y-2.5 border-t border-[var(--border)] pt-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-xs font-medium text-[var(--ink-muted)]">
                  Competitors (homepages — /pricing &amp; /features auto-crawled)
                </span>
                <div className="flex items-center gap-3">
                  <button
                    type="button"
                    disabled={busy}
                    onClick={handleAutoDiscover}
                    className="rounded-lg border border-[var(--accent)] bg-[var(--accent-soft)] px-2.5 py-1 text-xs font-medium text-[var(--accent)] hover:bg-[var(--accent)] hover:text-white disabled:opacity-50"
                  >
                    {discovering ? "Discovering…" : "Auto-Discover"}
                  </button>
                  {competitors.length < 5 && (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() =>
                        setCompetitors([...competitors, { name: "", url: "", competitor_type: "direct" }])
                      }
                      className="text-xs font-medium text-[var(--accent)] hover:underline"
                    >
                      + Add
                    </button>
                  )}
                </div>
              </div>

              {discoverNote && (
                <p className="text-xs text-[var(--ink-muted)]">{discoverNote}</p>
              )}

              {competitors.map((row, idx) => (
                <div key={idx} className="space-y-1.5">
                  <div className="flex flex-wrap gap-2">
                    <input
                      placeholder="Competitor name"
                      value={row.name}
                      onChange={(e) => {
                        const next = [...competitors];
                        next[idx] = { ...next[idx], name: e.target.value };
                        setCompetitors(next);
                      }}
                      className="min-w-[130px] flex-1 rounded-lg border border-[var(--border)] px-2.5 py-1.5"
                    />
                    <input
                      placeholder="https://competitor.com"
                      type="text"
                      inputMode="url"
                      value={row.url}
                      onChange={(e) => {
                        const next = [...competitors];
                        next[idx] = { ...next[idx], url: e.target.value, fetch_status: undefined };
                        setCompetitors(next);
                      }}
                      className="min-w-[180px] flex-[1.5] rounded-lg border border-[var(--border)] px-2.5 py-1.5 font-mono text-xs"
                    />
                    <select
                      aria-label={`Competitor ${idx + 1} type`}
                      value={row.competitor_type}
                      onChange={(e) => {
                        const next = [...competitors];
                        next[idx] = {
                          ...next[idx],
                          competitor_type: e.target.value as "direct" | "indirect",
                        };
                        setCompetitors(next);
                      }}
                      className="rounded-lg border border-[var(--border)] bg-[var(--surface)] px-2 py-1.5 text-xs"
                    >
                      <option value="direct">direct</option>
                      <option value="indirect">indirect</option>
                    </select>
                    <button
                      type="button"
                      title="Paste fallback text if site blocks scraping"
                      onClick={() => {
                        const next = [...competitors];
                        next[idx] = { ...next[idx], showFallback: !next[idx].showFallback };
                        setCompetitors(next);
                      }}
                      className="rounded-lg border border-[var(--border)] px-2 py-1 text-xs text-[var(--ink-muted)] hover:bg-[var(--rail)]"
                    >
                      Text
                    </button>
                    {competitors.length > 1 && (
                      <button
                        type="button"
                        onClick={() => setCompetitors(competitors.filter((_, i) => i !== idx))}
                        aria-label={`Remove competitor ${idx + 1}`}
                        className="rounded-lg border border-[var(--border)] px-2.5 text-[var(--ink-muted)] hover:bg-[var(--danger-bg)] hover:text-[var(--danger)]"
                      >
                        ×
                      </button>
                    )}
                  </div>
                  {row.fetch_status && row.fetch_status !== "untested" && (
                    <p
                      className={`text-xs ${
                        row.fetch_status === "ok" ? "text-[var(--verified)]" : "text-[var(--review)]"
                      }`}
                    >
                      {row.fetch_status === "ok"
                        ? "Reachable for live scraping"
                        : `${row.fetch_status.replace("_", " ")} — click Text to paste copy or replace URL`}
                    </p>
                  )}
                  {row.showFallback && (
                    <textarea
                      rows={2}
                      placeholder="Optional: paste pricing/homepage text if this site blocks automated fetching..."
                      value={row.fallback_text ?? ""}
                      onChange={(e) => {
                        const next = [...competitors];
                        next[idx] = { ...next[idx], fallback_text: e.target.value };
                        setCompetitors(next);
                      }}
                      className="w-full rounded-lg border border-[var(--border)] bg-[var(--surface-subtle)] px-3 py-1.5 text-xs"
                    />
                  )}
                </div>
              ))}
            </div>
          )}

          {/* Optional Demand Signals */}
          {!useBundledExample && (
            <details className="border-t border-[var(--border)] pt-3 text-xs text-[var(--ink-muted)]">
              <summary className="cursor-pointer select-none font-medium hover:text-[var(--ink)]">
                Customer feedback &amp; settings (optional)
              </summary>
              <div className="mt-3 space-y-3">
                <label className="block">
                  <span className="mb-1 block text-[var(--ink-subtle)]">
                    Customer Reviews or Feedback (separate multiple notes with a blank line)
                  </span>
                  <textarea
                    rows={2}
                    value={vocNote}
                    onChange={(e) => setVocNote(e.target.value)}
                    placeholder="Paste customer reviews, feature requests, or common complaints..."
                    className="w-full rounded-lg border border-[var(--border)] px-3 py-2 text-sm text-[var(--ink)]"
                  />
                </label>

                <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                  <label className="block">
                    <span className="mb-1 block text-[var(--ink-subtle)]">Review Count</span>
                    <input
                      type="number"
                      min={1}
                      placeholder="e.g. 25"
                      value={vocSampleSize}
                      onChange={(e) => setVocSampleSize(e.target.value)}
                      className="w-full rounded-lg border border-[var(--border)] px-3 py-1.5 text-xs text-[var(--ink)]"
                    />
                  </label>
                  <label className="block">
                    <span className="mb-1 block text-[var(--ink-subtle)]">28d Visitors</span>
                    <input
                      type="number"
                      min={0}
                      placeholder="optional"
                      value={funnelSessions}
                      onChange={(e) => setFunnelSessions(e.target.value)}
                      className="w-full rounded-lg border border-[var(--border)] px-3 py-1.5 text-xs text-[var(--ink)]"
                    />
                  </label>
                  <label className="block">
                    <span className="mb-1 block text-[var(--ink-subtle)]">28d Paying Users</span>
                    <input
                      type="number"
                      min={0}
                      placeholder="optional"
                      value={funnelPaidConversions}
                      onChange={(e) => setFunnelPaidConversions(e.target.value)}
                      className="w-full rounded-lg border border-[var(--border)] px-3 py-1.5 text-xs text-[var(--ink)]"
                    />
                  </label>
                </div>

                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <label className="block">
                    <span className="mb-1 block text-[var(--ink-subtle)]">Google Trends CSV (.csv)</span>
                    <input
                      type="file"
                      accept=".csv,text/csv"
                      onChange={handleTrendsUpload}
                      className="block w-full text-xs text-[var(--ink-muted)] file:mr-2 file:rounded-md file:border file:border-[var(--border)] file:bg-[var(--surface-subtle)] file:px-2.5 file:py-1 file:text-xs file:font-medium file:text-[var(--ink)]"
                    />
                    {trendsFileName && (
                      <span className="mt-1 block text-[var(--verified)]">Loaded: {trendsFileName}</span>
                    )}
                  </label>

                  <label className="block">
                    <span className="mb-1 block text-[var(--ink-subtle)]">Gemini Model</span>
                    <input
                      type="text"
                      value={llmModel}
                      onChange={(e) => setLlmModel(e.target.value)}
                      className="w-full rounded-lg border border-[var(--border)] px-3 py-1.5 font-mono text-xs text-[var(--ink)]"
                    />
                  </label>
                </div>
              </div>
            </details>
          )}

          {errorMsg && (
            <div className="rounded-lg border border-[var(--danger-border)] bg-[var(--danger-bg)] px-3 py-2 text-xs text-[var(--danger)]">
              {errorMsg}
            </div>
          )}
        </div>

        <div className="flex items-center justify-between border-t border-[var(--border)] bg-[var(--surface-subtle)] px-6 py-3.5">
          <span className="text-xs text-[var(--ink-subtle)]">
            {useBundledExample ? "Offline example replay" : "Fetches live public pages · ₹0 budget guard"}
          </span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={busy}
              onClick={() => dialogRef.current?.close()}
              className="rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3.5 py-1.5 text-sm font-medium text-[var(--ink)] hover:bg-[var(--rail)] disabled:opacity-40"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={busy}
              className="rounded-lg bg-[var(--accent)] px-4 py-1.5 text-sm font-medium text-white hover:bg-[var(--accent-hover)] disabled:opacity-60"
            >
              {submitting ? "Running…" : "Start Run"}
            </button>
          </div>
        </div>
      </form>
    </dialog>
  );
}
