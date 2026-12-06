"use client";

import { useEffect, useRef, useState } from "react";
import type {
  ApprovalState,
  DefaultRunTemplate,
  EvidenceItem,
  Opportunity,
  RunDetail,
  RunSummary,
} from "@/lib/types";
import { RunLauncherDialog } from "./RunLauncherDialog";

interface WorkbenchProps {
  initialRuns: RunSummary[];
  initialDetail: RunDetail | null;
  template: DefaultRunTemplate;
}

type ViewTab = "experiments" | "matrix";

const STATUS_LABELS: Record<string, string> = {
  qualified: "Ready to Test",
  needs_review: "Needs Review",
  research_queue: "Needs More Proof",
  rejected: "Rejected",
  approved_for_execution: "Approved to Run",
  approved: "Approved to Run",
  approved_for_research: "Saved for Research",
  pending_approval: "Pending Review",
};

const GAP_LABELS: Record<string, string> = {
  product_feature: "Product Feature",
  pricing_positioning: "Pricing & Positioning",
  positioning: "Pricing & Positioning",
  pricing: "Pricing & Positioning",
  audience: "Audience",
  content: "Content",
  seo_aso: "Search & App Store",
  distribution_channel: "Distribution",
  distribution: "Distribution",
  conversion_friction: "Signup & Checkout",
  conversion: "Signup & Checkout",
};

const DIMENSION_LABELS: Record<string, string> = {
  positioning: "Positioning",
  audiences: "Target Audience",
  features: "Key Features",
  pricing: "Pricing",
  observed_channels: "Channels",
  content_topics: "Content Focus",
};

const SOURCE_TYPE_LABELS: Record<string, string> = {
  website: "Website",
  sitemap: "Sitemap",
  listing: "App Listing",
  trends: "Google Trends",
  authorized_review: "Customer Reviews",
  app_store_review: "App Store Reviews",
  community_thread: "Community Threads",
  youtube_public: "YouTube",
  manual_note: "Customer Feedback",
  local_snapshot: "Pasted Copy",
  voc_excerpt: "Customer Feedback",
};

function humanizeSlug(slug: string): string {
  return slug
    .replace(/[-_]+/g, " ")
    .replace(/\b\w/g, (c) => c.toUpperCase())
    .trim();
}

function formatSourceLabel(evidenceId: string, evidenceList: EvidenceItem[]): string {
  const item = evidenceList.find((e) => e.evidence_id === evidenceId);
  if (!item) return "Source";
  if (item.source_type === "website" && /^https?:\/\//i.test(item.source_url)) {
    try {
      return new URL(item.source_url).hostname.replace(/^www\./, "");
    } catch {
      return "Website";
    }
  }
  return SOURCE_TYPE_LABELS[item.source_type] ?? humanizeSlug(item.source_type);
}

function StatusBadge({ status }: { status: string }) {
  const styles: Record<string, string> = {
    qualified: "border-[var(--verified-border)] bg-[var(--verified-bg)] text-[var(--verified)]",
    approved_for_execution: "border-[var(--verified-border)] bg-[var(--verified-bg)] text-[var(--verified)]",
    approved: "border-[var(--verified-border)] bg-[var(--verified-bg)] text-[var(--verified)]",
    approved_for_research: "border-[var(--review-border)] bg-[var(--review-bg)] text-[var(--review)]",
    needs_review: "border-[var(--review-border)] bg-[var(--review-bg)] text-[var(--review)]",
    research_queue: "border-[var(--review-border)] bg-[var(--review-bg)] text-[var(--review)]",
    pending_approval: "border-[var(--border)] bg-[var(--surface-subtle)] text-[var(--ink-muted)]",
    rejected: "border-[var(--danger-border)] bg-[var(--danger-bg)] text-[var(--danger)]",
  };
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium ${
        styles[status] ?? "border-[var(--border)] bg-[var(--surface-subtle)] text-[var(--ink-muted)]"
      }`}
    >
      {STATUS_LABELS[status] ?? humanizeSlug(status)}
    </span>
  );
}

function HighlightedExcerpt({ excerpt, quote }: { excerpt: string; quote: string | null }) {
  if (!quote) return <p className="whitespace-pre-wrap text-sm leading-relaxed text-[var(--ink)]">{excerpt}</p>;
  const idx = excerpt.toLowerCase().indexOf(quote.toLowerCase());
  if (idx === -1) return <p className="whitespace-pre-wrap text-sm leading-relaxed text-[var(--ink)]">{excerpt}</p>;
  return (
    <p className="whitespace-pre-wrap text-sm leading-relaxed text-[var(--ink)]">
      {excerpt.slice(0, idx)}
      <mark className="rounded bg-[var(--review-bg)] px-1 py-0.5 font-medium text-[var(--ink)] ring-1 ring-[var(--review-border)]">
        {excerpt.slice(idx, idx + quote.length)}
      </mark>
      {excerpt.slice(idx + quote.length)}
    </p>
  );
}

export function Workbench({ initialRuns, initialDetail, template }: WorkbenchProps) {
  const [runs, setRuns] = useState<RunSummary[]>(initialRuns);
  const [selectedRunId, setSelectedRunId] = useState<string>(initialDetail?.manifest.run_id ?? "");
  const [detail, setDetail] = useState<RunDetail | null>(initialDetail);
  const [loadingRun, setLoadingRun] = useState(false);
  const [activeTab, setActiveTab] = useState<ViewTab>("experiments");
  const [drawerEvidence, setDrawerEvidence] = useState<{ item: EvidenceItem; quote: string | null } | null>(null);
  const [launcherOpen, setLauncherOpen] = useState(false);
  const [busyOppId, setBusyOppId] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const drawerRef = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const dlg = drawerRef.current;
    if (!dlg) return;
    if (drawerEvidence && !dlg.open) dlg.showModal();
    else if (!drawerEvidence && dlg.open) dlg.close();
  }, [drawerEvidence]);

  useEffect(() => {
    const dlg = drawerRef.current;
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
      if (pressedOutside && outside(e)) dlg.close();
    };
    dlg.addEventListener("pointerdown", onDown);
    dlg.addEventListener("pointerup", onUp);
    return () => {
      dlg.removeEventListener("pointerdown", onDown);
      dlg.removeEventListener("pointerup", onUp);
    };
  }, []);

  async function selectRun(runId: string) {
    setSelectedRunId(runId);
    setLoadingRun(true);
    setActionError(null);
    try {
      const res = await fetch(`/api/runs/${encodeURIComponent(runId)}`);
      if (!res.ok) throw new Error("Could not load selected run.");
      setDetail((await res.json()) as RunDetail);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Could not load run.");
    } finally {
      setLoadingRun(false);
    }
  }

  async function refreshRunsAndSelect(runId: string) {
    const res = await fetch("/api/runs");
    if (res.ok) {
      const payload = (await res.json()) as { runs: RunSummary[] };
      setRuns(payload.runs);
    }
    await selectRun(runId);
  }

  async function setApproval(oppId: string, approvalState: ApprovalState) {
    if (!detail) return;
    setBusyOppId(oppId);
    setActionError(null);
    try {
      const res = await fetch(
        `/api/runs/${encodeURIComponent(detail.manifest.run_id)}/opportunities/${encodeURIComponent(oppId)}`,
        {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ approval_state: approvalState }),
        },
      );
      const payload = (await res.json()) as { opportunities?: RunDetail["opportunities"]; error?: string };
      if (!res.ok || !payload.opportunities) throw new Error(payload.error || "Update failed.");
      setDetail({ ...detail, opportunities: payload.opportunities });
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Failed to update approval.");
    } finally {
      setBusyOppId(null);
    }
  }

  function openEvidence(evidenceId: string) {
    const found = detail?.evidence.find((e) => e.evidence_id === evidenceId);
    if (!found) return;
    const linkedClaim = detail?.competitors.flatMap((c) => c.claims).find((cl) => cl.evidence_ids.includes(evidenceId));
    setDrawerEvidence({ item: found, quote: linkedClaim?.supporting_quote ?? null });
  }

  function handleTabKeyDown(e: React.KeyboardEvent<HTMLDivElement>) {
    if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
      e.preventDefault();
      setActiveTab((prev) => (prev === "experiments" ? "matrix" : "experiments"));
    }
  }

  const totalErrors = (detail?.manifest.llm_errors.length ?? 0) + (detail?.manifest.collection_errors.length ?? 0);

  return (
    <div className="min-h-screen bg-[var(--bg)]">
      {/* Minimal Sticky Header */}
      <header className="sticky top-0 z-20 border-b border-[var(--border)] bg-[var(--surface)]">
        <div className="mx-auto flex max-w-[1000px] flex-wrap items-center justify-between gap-3 px-5 py-3.5">
          <div className="flex items-center gap-3">
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" aria-hidden="true" className="text-[var(--accent)]">
              <path d="M4 18V6m0 12h16M8 14l3-4 4 2 4-6" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
            <h1 className="text-base font-semibold tracking-tight text-[var(--ink)]">Growth Gap</h1>
          </div>

          <div className="flex items-center gap-2.5">
            {runs.length > 0 && (
              <label className="flex items-center">
                <span className="sr-only">Select analysis run</span>
                <select
                  value={selectedRunId}
                  onChange={(e) => selectRun(e.target.value)}
                  className="max-w-[260px] rounded-lg border border-[var(--border)] bg-[var(--surface-subtle)] px-3 py-1.5 text-xs font-medium text-[var(--ink)]"
                >
                  {runs.map((r) => (
                    <option key={r.run_id} value={r.run_id}>
                      {humanizeSlug(r.product_id)} · {r.active_count} ready
                    </option>
                  ))}
                </select>
              </label>
            )}
            <button
              type="button"
              onClick={() => setLauncherOpen(true)}
              className="rounded-lg bg-[var(--accent)] px-3.5 py-1.5 text-sm font-medium text-white transition-colors hover:bg-[var(--accent-hover)]"
            >
              Run Analysis
            </button>
          </div>
        </div>
      </header>

      <main className={`mx-auto max-w-[1000px] px-5 py-8 transition-opacity ${loadingRun ? "opacity-60" : "opacity-100"}`}>
        {actionError && (
          <div className="mb-6 rounded-xl border border-[var(--danger-border)] bg-[var(--danger-bg)] px-4 py-3 text-sm text-[var(--danger)]">
            {actionError}
          </div>
        )}

        {!detail ? (
          <div className="rounded-2xl border border-[var(--border)] bg-[var(--surface)] px-6 py-12 text-center">
            <h2 className="text-lg font-semibold text-[var(--ink)]">Ready for your first analysis</h2>
            <p className="mx-auto mt-1.5 max-w-md text-sm text-[var(--ink-muted)]">
              Run the bundled example dataset or supply competitor URLs to generate ranked, evidence-backed organic experiments.
            </p>
            <button
              type="button"
              onClick={() => setLauncherOpen(true)}
              className="mt-5 rounded-lg bg-[var(--accent)] px-4 py-2 text-sm font-medium text-white hover:bg-[var(--accent-hover)]"
            >
              Run Analysis
            </button>
          </div>
        ) : (
          <div className="space-y-6">
            {/* Calm Context Strip */}
            <div className="flex flex-wrap items-baseline justify-between gap-3">
              <div>
                <h2 className="text-xl font-semibold tracking-tight text-[var(--ink)]">
                  {humanizeSlug(detail.manifest.product_id)}
                </h2>
                <p className="mt-0.5 text-sm text-[var(--ink-muted)]">
                  {detail.competitors.length} competitors · {detail.evidence.length} sources · {detail.manifest.elapsed_seconds.toFixed(1)}s
                </p>
              </div>

              {detail.evaluation && (
                <span
                  className={`rounded-full border px-3 py-1 text-xs font-medium tabular-nums ${
                    detail.evaluation.passed_gates
                      ? "border-[var(--verified-border)] bg-[var(--verified-bg)] text-[var(--verified)]"
                      : "border-[var(--danger-border)] bg-[var(--danger-bg)] text-[var(--danger)]"
                  }`}
                >
                  {Math.round(detail.evaluation.supported_rate * 100)}% verified claims ({detail.evaluation.supported_count}/
                  {detail.evaluation.total_claims})
                </span>
              )}
            </div>

            {/* Surface Errors & Limitations When Present */}
            {(totalErrors > 0 || detail.manifest.limitations.length > 0) && (
              <details
                open={totalErrors > 0}
                className="rounded-xl border border-[var(--danger-border)] bg-[var(--danger-bg)] px-4 py-3 text-sm text-[var(--danger)]"
              >
                <summary className="cursor-pointer font-medium">
                  {totalErrors > 0
                    ? `${totalErrors} pipeline warning${totalErrors === 1 ? "" : "s"} in this run`
                    : `${detail.manifest.limitations.length} run note${detail.manifest.limitations.length === 1 ? "" : "s"}`}
                </summary>
                <ul className="mt-2 space-y-1 text-xs">
                  {detail.manifest.llm_errors.map((err, i) => (
                    <li key={`llm-${i}`}>{err}</li>
                  ))}
                  {detail.manifest.collection_errors.map((err, i) => {
                    const label =
                      detail.competitors.find((c) => c.competitor_id === err.entity_id)?.name ??
                      (() => {
                        try {
                          return new URL(err.url).hostname.replace(/^www\./, "");
                        } catch {
                          return humanizeSlug(err.entity_id);
                        }
                      })();
                    const friendlyReason = err.reason.includes("access_or_client_error")
                      ? `Blocked automated access (${err.status_code ? `HTTP ${err.status_code}` : "blocked"})`
                      : err.reason;
                    return (
                      <li key={`col-${i}`}>
                        <strong>{label}</strong>: {friendlyReason}
                      </li>
                    );
                  })}
                  {detail.manifest.limitations.map((lim, i) => (
                    <li key={`lim-${i}`}>{lim}</li>
                  ))}
                </ul>
                {detail.manifest.collection_errors.length > 0 && (
                  <p className="mt-2 text-xs text-[var(--ink)]">
                    Tip: Sites returning HTTP 403/429 block automated requests. Re-run with{" "}
                    <strong>Paste text</strong> on your product or the competitor&apos;s <strong>Text</strong> button.
                  </p>
                )}
              </details>
            )}

            {/* Two Clean Tabs */}
            <div className="border-b border-[var(--border)]">
              <div role="tablist" aria-label="Analysis views" onKeyDown={handleTabKeyDown} className="flex gap-7">
                <button
                  type="button"
                  role="tab"
                  id="tab-experiments"
                  aria-selected={activeTab === "experiments"}
                  tabIndex={activeTab === "experiments" ? 0 : -1}
                  onClick={() => setActiveTab("experiments")}
                  className="py-2.5 text-sm font-medium text-[var(--ink-muted)] hover:text-[var(--ink)]"
                >
                  Experiments ({detail.opportunities.active.length})
                </button>
                <button
                  type="button"
                  role="tab"
                  id="tab-matrix"
                  aria-selected={activeTab === "matrix"}
                  tabIndex={activeTab === "matrix" ? 0 : -1}
                  onClick={() => setActiveTab("matrix")}
                  className="py-2.5 text-sm font-medium text-[var(--ink-muted)] hover:text-[var(--ink)]"
                >
                  Competitor Matrix ({detail.competitors.length})
                </button>
              </div>
            </div>

            {/* Tab 1: Ranked Experiments */}
            <div role="tabpanel" aria-labelledby="tab-experiments" hidden={activeTab !== "experiments"}>
              {activeTab === "experiments" && (
                <div className="space-y-4">
                  {detail.opportunities.active.length === 0 ? (
                    <div className="rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-6 text-sm text-[var(--ink-muted)]">
                      {detail.opportunities.research_queue.length > 0
                        ? "No ideas have enough customer proof yet to run right away. Review the early ideas below."
                        : "No growth ideas could be generated from the collected pages in this run."}
                    </div>
                  ) : (
                    detail.opportunities.active.map((opp) => (
                      <ExperimentCard
                        key={opp.opportunity_id}
                        opp={opp}
                        evidenceList={detail.evidence}
                        busy={busyOppId === opp.opportunity_id}
                        onApprove={() =>
                          setApproval(
                            opp.opportunity_id,
                            opp.status === "qualified" ? "approved_for_execution" : "approved_for_research",
                          )
                        }
                        onReject={() => setApproval(opp.opportunity_id, "rejected")}
                        onReset={() => setApproval(opp.opportunity_id, "pending_approval")}
                        onInspectEvidence={openEvidence}
                      />
                    ))
                  )}

                  {detail.opportunities.research_queue.length > 0 && (
                    <details
                      open={detail.opportunities.active.length === 0}
                      className="rounded-xl border border-[var(--border)] bg-[var(--surface)] px-5 py-3.5"
                    >
                      <summary className="cursor-pointer text-sm font-medium text-[var(--ink-muted)] hover:text-[var(--ink)]">
                        Early Ideas Needing More Proof ({detail.opportunities.research_queue.length})
                      </summary>
                      <div className="mt-4 space-y-3">
                        {detail.opportunities.research_queue.map((opp) => (
                          <ExperimentCard
                            key={opp.opportunity_id}
                            opp={opp}
                            evidenceList={detail.evidence}
                            busy={busyOppId === opp.opportunity_id}
                            onApprove={() => setApproval(opp.opportunity_id, "approved_for_research")}
                            onReject={() => setApproval(opp.opportunity_id, "rejected")}
                            onReset={() => setApproval(opp.opportunity_id, "pending_approval")}
                            onInspectEvidence={openEvidence}
                          />
                        ))}
                      </div>
                    </details>
                  )}
                </div>
              )}
            </div>

            {/* Tab 2: Clean Competitor Matrix */}
            <div role="tabpanel" aria-labelledby="tab-matrix" hidden={activeTab !== "matrix"}>
              {activeTab === "matrix" && (
                <div tabIndex={0} role="region" aria-labelledby="matrix-caption" className="table-wrapper">
                  <table className="matrix-table text-left text-sm">
                    <caption id="matrix-caption" className="sr-only">
                      Competitor comparison matrix with evidence links
                    </caption>
                    <thead>
                      <tr>
                        <th scope="col" className="px-4 py-3 text-xs font-semibold uppercase tracking-wide text-[var(--ink-muted)]">
                          Dimension
                        </th>
                        {Object.keys(detail.comparison.rows).map((entityId) => (
                          <th key={entityId} scope="col" className="min-w-[190px] px-4 py-3 text-xs font-semibold text-[var(--ink)]">
                            {detail.competitors.find((c) => c.competitor_id === entityId)?.name ??
                              (entityId === detail.manifest.product_id ? humanizeSlug(entityId) : entityId)}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[var(--border)]">
                      {detail.comparison.dimensions.map((dim) => (
                        <tr key={dim} className="align-top">
                          <th scope="row" className="px-4 py-3 text-xs font-semibold text-[var(--ink)]">
                            {DIMENSION_LABELS[dim] ?? humanizeSlug(dim)}
                          </th>
                          {Object.keys(detail.comparison.rows).map((entityId) => {
                            const cell = detail.comparison.rows[entityId]?.[dim];
                            const colName =
                              detail.competitors.find((c) => c.competitor_id === entityId)?.name ?? humanizeSlug(entityId);
                            return (
                              <td
                                key={entityId}
                                data-col-label={colName}
                                className="border-t border-[var(--border)] px-4 py-3 text-sm"
                              >
                                {!cell?.value || cell.value === "not observed" ? (
                                  <span className="text-xs italic text-[var(--ink-subtle)]">Not listed on site</span>
                                ) : (
                                  <div className="space-y-1.5">
                                    <p className="leading-snug text-[var(--ink)]">{cell.value}</p>
                                    {cell.evidence_ids.length > 0 && (
                                      <div className="flex flex-wrap gap-1">
                                        {cell.evidence_ids.slice(0, 2).map((eid) => (
                                          <button
                                            key={eid}
                                            type="button"
                                            onClick={() => openEvidence(eid)}
                                            className="rounded border border-[var(--border)] bg-[var(--surface-subtle)] px-2 py-0.5 text-xs text-[var(--accent)] hover:border-[var(--accent)] hover:bg-[var(--accent-soft)]"
                                          >
                                            {formatSourceLabel(eid, detail.evidence)}
                                          </button>
                                        ))}
                                      </div>
                                    )}
                                  </div>
                                )}
                              </td>
                            );
                          })}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </div>
        )}
      </main>

      {/* Slide-over Evidence Drawer */}
      <dialog
        ref={drawerRef}
        closedby="any"
        aria-labelledby="evidence-drawer-title"
        onClose={() => {
          if (drawerRef.current) drawerRef.current.returnValue = "";
          setDrawerEvidence(null);
        }}
        className="drawer-dialog p-0 shadow-2xl"
      >
        {drawerEvidence && (
          <div className="flex h-full flex-col">
            <div className="flex items-center justify-between border-b border-[var(--border)] bg-[var(--rail)] px-5 py-3.5">
              <div>
                <h1 id="evidence-drawer-title" className="text-sm font-semibold text-[var(--ink)]">
                  {formatSourceLabel(drawerEvidence.item.evidence_id, detail?.evidence ?? [])}
                </h1>
                <p className="text-xs text-[var(--ink-muted)]">
                  {SOURCE_TYPE_LABELS[drawerEvidence.item.source_type] ?? humanizeSlug(drawerEvidence.item.source_type)}
                </p>
              </div>
              <button
                type="button"
                autoFocus
                onClick={() => drawerRef.current?.close()}
                className="rounded-lg border border-[var(--border)] bg-[var(--surface)] px-2.5 py-1 text-xs font-medium text-[var(--ink)] hover:bg-[var(--accent-soft)]"
              >
                Close
              </button>
            </div>

            <div className="flex-1 space-y-4 overflow-y-auto px-5 py-5 text-sm">
              <div className="break-all font-mono text-xs text-[var(--ink-muted)]">{drawerEvidence.item.source_url}</div>
              <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-4">
                <HighlightedExcerpt excerpt={drawerEvidence.item.excerpt} quote={drawerEvidence.quote} />
              </div>
              {drawerEvidence.item.limitations.length > 0 && (
                <p className="text-xs text-[var(--review)]">
                  Note: {drawerEvidence.item.limitations.join(" · ")}
                </p>
              )}
            </div>
          </div>
        )}
      </dialog>

      {launcherOpen && (
        <RunLauncherDialog
          open={launcherOpen}
          template={template}
          onClose={() => setLauncherOpen(false)}
          onRunComplete={refreshRunsAndSelect}
        />
      )}
    </div>
  );
}

function ExperimentCard({
  opp,
  evidenceList,
  busy,
  onApprove,
  onReject,
  onReset,
  onInspectEvidence,
}: {
  opp: Opportunity;
  evidenceList: EvidenceItem[];
  busy: boolean;
  onApprove: () => void;
  onReject: () => void;
  onReset: () => void;
  onInspectEvidence: (id: string) => void;
}) {
  const approval = opp.experiment.approval_state;
  const citations = Array.from(new Set([...opp.evidence_ids, ...opp.demand_evidence_ids]));
  const isApproved =
    approval === "approved_for_execution" || approval === "approved_for_research" || approval === "approved";
  const canExecute = opp.status === "qualified" && opp.confidence >= 3 && opp.demand_evidence_ids.length > 0;

  return (
    <article className="rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="max-w-2xl space-y-2">
          <div className="flex flex-wrap items-center gap-2">
            <StatusBadge status={opp.status} />
            {approval !== "pending_approval" && <StatusBadge status={approval} />}
            <span className="text-xs text-[var(--ink-muted)]">
              {GAP_LABELS[opp.gap_type] ?? humanizeSlug(opp.gap_type)} · {opp.channel}
            </span>
          </div>
          <h3 className="text-base font-semibold leading-snug text-[var(--ink)]">{opp.hypothesis}</h3>
        </div>

        <div className="shrink-0 rounded-xl bg-[var(--surface-subtle)] px-3.5 py-2 text-right tabular-nums">
          <div className="font-mono text-lg font-semibold leading-none text-[var(--ink)]">{opp.priority_score}</div>
          <div className="mt-1 text-xs text-[var(--ink-subtle)]">
            Impact {opp.impact} · Proof {opp.confidence} · Ease {opp.ease}
          </div>
        </div>
      </div>

      <p className="mt-3 text-sm leading-relaxed text-[var(--ink-muted)]">{opp.experiment.action}</p>

      {(opp.impact_justification || opp.confidence_justification || opp.ease_justification) && (
        <details className="mt-3 text-xs text-[var(--ink-subtle)]">
          <summary className="cursor-pointer font-medium text-[var(--ink-muted)] hover:text-[var(--ink)]">
            Why this score
          </summary>
          <div className="mt-2 space-y-1 rounded-lg bg-[var(--surface-subtle)] p-3 leading-relaxed text-[var(--ink-muted)]">
            {opp.impact_justification && <p>{opp.impact_justification}</p>}
            {opp.confidence_justification && <p>{opp.confidence_justification}</p>}
            {opp.ease_justification && <p>{opp.ease_justification}</p>}
          </div>
        </details>
      )}

      <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-[var(--border)] pt-4">
        <div className="flex flex-wrap items-center gap-2 text-xs text-[var(--ink-subtle)]">
          <span className="tabular-nums">
            {opp.experiment.estimated_hours}h · {opp.experiment.cash_cost} {opp.experiment.currency} ·{" "}
            {opp.experiment.observation_days}d test
          </span>
          <span>·</span>
          <span>Goal: {opp.experiment.primary_metric}</span>
          {citations.slice(0, 4).map((eid) => (
            <button
              key={eid}
              type="button"
              onClick={() => onInspectEvidence(eid)}
              className="rounded border border-[var(--border)] bg-[var(--surface-subtle)] px-2 py-0.5 text-xs text-[var(--accent)] hover:border-[var(--accent)] hover:bg-[var(--accent-soft)]"
            >
              {formatSourceLabel(eid, evidenceList)}
            </button>
          ))}
        </div>

        <div className="flex items-center gap-2">
          {!isApproved && (
            <button
              type="button"
              disabled={busy}
              onClick={onApprove}
              className="rounded-lg bg-[var(--accent)] px-3.5 py-1.5 text-xs font-medium text-white hover:bg-[var(--accent-hover)] disabled:opacity-50"
            >
              {canExecute ? "Approve to Run" : "Save for Research"}
            </button>
          )}
          {approval !== "rejected" && (
            <button
              type="button"
              disabled={busy}
              onClick={onReject}
              className="rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 py-1.5 text-xs font-medium text-[var(--ink-muted)] hover:border-[var(--danger-border)] hover:bg-[var(--danger-bg)] hover:text-[var(--danger)] disabled:opacity-50"
            >
              Reject
            </button>
          )}
          {approval !== "pending_approval" && (
            <button
              type="button"
              disabled={busy}
              onClick={onReset}
              className="px-2 py-1 text-xs text-[var(--ink-subtle)] hover:text-[var(--ink)] hover:underline disabled:opacity-50"
            >
              Reset
            </button>
          )}
        </div>
      </div>
    </article>
  );
}
