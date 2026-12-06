import { execFile } from "node:child_process";
import fs from "node:fs/promises";
import path from "node:path";
import { promisify } from "node:util";
import type {
  ApprovalState,
  ComparisonMatrix,
  CompetitorProfile,
  DefaultRunTemplate,
  EvaluationReport,
  EvidenceItem,
  OpportunitiesFile,
  RunDetail,
  RunManifest,
  RunSummary,
} from "./types";

const execFileAsync = promisify(execFile);
const SAFE_ID_RE = /^[a-zA-Z0-9._-]+$/;

function normalizeHttpUrl(raw: string): string {
  const trimmed = raw.trim();
  if (!trimmed) return "";
  return /^https?:\/\//i.test(trimmed) ? trimmed : `https://${trimmed}`;
}

export function assertLocalRequest(request: Request): void {
  const host = (request.headers.get("host") ?? "").split(":")[0].toLowerCase();
  if (host && !["localhost", "127.0.0.1", "[::1]"].includes(host)) {
    throw new Error("Unauthorized host.");
  }
  const origin = request.headers.get("origin");
  if (origin) {
    try {
      const parsed = new URL(origin);
      if (!["localhost", "127.0.0.1", "[::1]"].includes(parsed.hostname.toLowerCase())) {
        throw new Error("Cross-origin mutation blocked.");
      }
    } catch {
      throw new Error("Invalid request origin.");
    }
  }
  const expectedToken = process.env.WORKBENCH_ADMIN_TOKEN?.trim();
  if (expectedToken) {
    const provided = request.headers.get("x-workbench-token")?.trim();
    if (provided !== expectedToken) {
      throw new Error("Missing or invalid workbench admin token.");
    }
  }
}

export function engineRoot(): string {
  return path.resolve(process.cwd(), "..", "poc-03-growth-gap");
}

function runsRoot(): string {
  return path.join(engineRoot(), "runs");
}

function assertSafeId(value: string, label: string): void {
  if (!SAFE_ID_RE.test(value) || value.startsWith(".")) {
    throw new Error(`Invalid ${label}: ${value}`);
  }
}

async function readJsonOptional<T>(filePath: string): Promise<T | null> {
  try {
    const raw = await fs.readFile(filePath, "utf-8");
    return JSON.parse(raw) as T;
  } catch {
    return null;
  }
}

export async function listRuns(): Promise<RunSummary[]> {
  const root = runsRoot();
  let entries: string[] = [];
  try {
    entries = await fs.readdir(root);
  } catch {
    return [];
  }

  const summaries: RunSummary[] = [];
  for (const name of entries) {
    if (name.startsWith(".") || !SAFE_ID_RE.test(name)) continue;
    const dir = path.join(root, name);
    const manifest = await readJsonOptional<RunManifest>(path.join(dir, "manifest.json"));
    if (!manifest) continue;

    const opps = (await readJsonOptional<OpportunitiesFile>(path.join(dir, "opportunities.json"))) ?? {
      active: [],
      research_queue: [],
      rejected: [],
    };
    const evaluation = await readJsonOptional<EvaluationReport>(path.join(dir, "evaluation.json"));
    const approvedCount = [...opps.active, ...opps.research_queue].filter(
      (o) => o.experiment.approval_state === "approved_for_execution" || o.experiment.approval_state === "approved",
    ).length;

    summaries.push({
      run_id: manifest.run_id,
      product_id: manifest.product_id,
      started_at: manifest.started_at,
      elapsed_seconds: manifest.elapsed_seconds,
      llm_provider: manifest.llm_provider,
      llm_model: manifest.llm_model,
      active_count: opps.active.length,
      research_count: opps.research_queue.length,
      error_count: manifest.collection_errors.length + manifest.llm_errors.length,
      approved_count: approvedCount,
      passed_gates: evaluation ? evaluation.passed_gates : null,
    });
  }

  return summaries.sort((a, b) => b.started_at.localeCompare(a.started_at));
}

export async function getRunDetail(runId: string): Promise<RunDetail | null> {
  assertSafeId(runId, "runId");
  const dir = path.join(runsRoot(), runId);
  const manifest = await readJsonOptional<RunManifest>(path.join(dir, "manifest.json"));
  if (!manifest) return null;

  let evidence: EvidenceItem[] = [];
  try {
    const rawEv = await fs.readFile(path.join(dir, "evidence.jsonl"), "utf-8");
    evidence = rawEv
      .split("\n")
      .map((line) => line.trim())
      .filter(Boolean)
      .map((line) => JSON.parse(line) as EvidenceItem);
  } catch {
    evidence = [];
  }

  const competitors = (await readJsonOptional<CompetitorProfile[]>(path.join(dir, "competitors.json"))) ?? [];
  const comparison = (await readJsonOptional<ComparisonMatrix>(path.join(dir, "comparison.json"))) ?? {
    schema_version: "1.0",
    product_id: manifest.product_id,
    dimensions: [],
    rows: {},
  };
  const opportunities = (await readJsonOptional<OpportunitiesFile>(path.join(dir, "opportunities.json"))) ?? {
    active: [],
    research_queue: [],
    rejected: [],
  };
  const evaluation = await readJsonOptional<EvaluationReport>(path.join(dir, "evaluation.json"));

  let reportMd = "";
  try {
    reportMd = await fs.readFile(path.join(dir, "report.md"), "utf-8");
  } catch {
    reportMd = "";
  }

  return {
    manifest,
    evidence,
    competitors,
    comparison,
    opportunities,
    report_md: reportMd,
    evaluation,
  };
}

export async function updateApprovalState(
  runId: string,
  oppId: string,
  approvalState: ApprovalState,
): Promise<OpportunitiesFile> {
  assertSafeId(runId, "runId");
  assertSafeId(oppId, "oppId");
  const runDir = path.join(runsRoot(), runId);
  const filePath = path.join(runDir, "opportunities.json");
  const data = await readJsonOptional<OpportunitiesFile>(filePath);
  if (!data) {
    throw new Error(`opportunities.json not found for ${runId}`);
  }

  const evidenceIds = new Set<string>();
  try {
    const rawEv = await fs.readFile(path.join(runDir, "evidence.jsonl"), "utf-8");
    for (const line of rawEv.split("\n")) {
      const trimmed = line.trim();
      if (!trimmed) continue;
      const parsed = JSON.parse(trimmed) as { evidence_id?: string };
      if (parsed.evidence_id) evidenceIds.add(parsed.evidence_id);
    }
  } catch {
    // Evidence file missing -> execution approval cannot pass reference checks
  }

  const normalizedState: ApprovalState = approvalState === "approved" ? "approved_for_execution" : approvalState;
  let found = false;

  for (const list of [data.active, data.research_queue, data.rejected]) {
    for (const opp of list) {
      if (opp.opportunity_id !== oppId) continue;
      found = true;

      if (opp.status === "rejected" && normalizedState !== "rejected") {
        throw new Error("Rejected opportunity cannot be approved.");
      }

      const unmet: string[] = [];
      if (opp.status !== "qualified") {
        unmet.push(`status is '${opp.status}' (must be 'qualified')`);
      }
      if (opp.confidence < 3) {
        unmet.push(`confidence ${opp.confidence} < 3`);
      }
      if (opp.evidence_ids.length === 0 || opp.demand_evidence_ids.length === 0) {
        unmet.push("both observation and customer demand evidence are required");
      }
      if (
        opp.evidence_ids.some((id) => !evidenceIds.has(id)) ||
        opp.demand_evidence_ids.some((id) => !evidenceIds.has(id))
      ) {
        unmet.push("referenced evidence IDs missing in evidence.jsonl");
      }
      const fitLower = opp.product_fit.toLowerCase();
      if (fitLower.includes("unverified") || fitLower.includes("requires verification") || fitLower.includes("unknown")) {
        unmet.push("product_fit is unverified");
      }

      if (normalizedState === "approved_for_execution") {
        if (unmet.length > 0) {
          throw new Error(`Execution approval blocked: ${unmet.join("; ")}. Use approved_for_research instead.`);
        }
        opp.experiment.approval_state = "approved_for_execution";
        opp.execution_eligible = true;
        opp.eligibility_reasons = [];
      } else {
        opp.experiment.approval_state = normalizedState;
        opp.execution_eligible = false;
        opp.eligibility_reasons =
          unmet.length > 0 ? unmet : [`Approval state is '${normalizedState}', not approved_for_execution.`];
      }
    }
  }
  if (!found) {
    throw new Error(`Opportunity ${oppId} not found in ${runId}`);
  }

  const tmpPath = `${filePath}.tmp-${Date.now()}`;
  await fs.writeFile(tmpPath, `${JSON.stringify(data, null, 2)}\n`, "utf-8");
  await fs.rename(tmpPath, filePath);
  return data;
}

export async function getDefaultRunTemplate(): Promise<DefaultRunTemplate> {
  const inputsDir = path.join(engineRoot(), "inputs");
  const prod = await readJsonOptional<Record<string, unknown>>(path.join(inputsDir, "product.example.json"));
  const sources = await readJsonOptional<{
    candidates?: Array<{ name: string; url: string; competitor_type?: "direct" | "indirect" }>;
    manual_notes?: Array<{ excerpt: string }>;
  }>(path.join(inputsDir, "sources.example.json"));

  return {
    product: {
      product_id: String(prod?.product_id ?? "demo-photo-editor"),
      name: String(prod?.name ?? "Demo Photo Editor"),
      url: String(prod?.url ?? "https://example.com"),
      category: String(prod?.category ?? "photo editing"),
      market: String(prod?.market ?? "US"),
      goal: String(prod?.goal ?? "increase organic paying subscribers"),
      features: Array.isArray(prod?.features) ? prod.features.map(String) : ["background removal"],
      audience_hypotheses: Array.isArray(prod?.audience_hypotheses)
        ? prod.audience_hypotheses.map(String)
        : ["small online sellers"],
      monetization_model: String(prod?.monetization_model ?? "freemium"),
      owned_channels: Array.isArray(prod?.owned_channels) ? prod.owned_channels.map(String) : ["marketing website"],
      available_hours: Number(prod?.available_hours ?? 8),
      cash_budget: Number(prod?.cash_budget ?? 0),
      budget_currency: String(prod?.budget_currency ?? "INR"),
    },
    competitors: (sources?.candidates ?? []).map((c) => ({
      name: c.name,
      url: c.url,
      competitor_type: c.competitor_type === "indirect" ? "indirect" : "direct",
    })),
    voc_note: sources?.manual_notes?.[0]?.excerpt ?? "",
  };
}

export interface LaunchRunPayload {
  mode: "example_fixtures" | "live_urls";
  llmModel?: string;
  maxLlmCalls?: number;
  product: {
    product_id?: string;
    name: string;
    url: string;
    category?: string;
    market: string;
    goal: string;
    features?: string[];
    audience_hypotheses?: string[];
    monetization_model?: string | null;
    owned_channels?: string[];
    available_hours?: number;
    cash_budget?: number;
    budget_currency?: string;
    fallback_text?: string;
  };
  competitors: Array<{
    name: string;
    url: string;
    competitor_type: "direct" | "indirect";
    fallback_text?: string;
  }>;
  vocNote: string;
  vocSampleSize?: number;
  trendsCsvText?: string;
  funnelBaseline?: {
    sessions?: number | null;
    paidConversions?: number | null;
  };
}

export async function discoverCompetitors(payload: {
  name: string;
  url: string;
  category?: string;
  market: string;
  goal: string;
  llmModel?: string;
}): Promise<{ candidates: Array<Record<string, unknown>>; notes: string[] }> {
  const root = engineRoot();
  const pythonBin = path.join(root, ".venv", "bin", "python");
  const uiDir = path.join(root, "runs", ".ui-inputs", `disc-${Date.now()}`);
  await fs.mkdir(uiDir, { recursive: true });

  const prodFile = path.join(uiDir, "product.json");
  await fs.writeFile(
    prodFile,
    JSON.stringify(
      {
        schema_version: "1.0",
        product_id: payload.name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "product",
        name: payload.name.trim(),
        url: normalizeHttpUrl(payload.url),
        category: (payload.category ?? "").trim(),
        market: payload.market.trim() || "US",
        language: "en",
        features: [],
        audience_hypotheses: [],
        goal: payload.goal.trim() || "increase organic paying subscribers",
        budget_currency: "INR",
        cash_budget: 0,
        available_hours: 8,
      },
      null,
      2,
    ),
    "utf-8",
  );

  const env: NodeJS.ProcessEnv = {
    ...process.env,
    PYTHONPATH: path.join(root, "src"),
    PAID_SERVICES_ENABLED: "false",
  };
  if (payload.llmModel?.trim()) env.GEMINI_MODEL = payload.llmModel.trim();

  try {
    const { stdout } = await execFileAsync(
      pythonBin,
      ["-m", "growth_gap.cli", "--product", prodFile, "--discover-only"],
      { cwd: root, env, timeout: 60_000, maxBuffer: 1024 * 1024 },
    );
    return JSON.parse(stdout) as { candidates: Array<Record<string, unknown>>; notes: string[] };
  } finally {
    await fs.rm(uiDir, { recursive: true, force: true }).catch(() => undefined);
  }
}

export async function launchPipelineRun(payload: LaunchRunPayload): Promise<{ runId: string; stdout: string }> {
  const root = engineRoot();
  const pythonBin = path.join(root, ".venv", "bin", "python");

  let productArg: string;
  let sourcesArg: string;
  let funnelArg: string | null = null;
  let evalArg: string | null = null;
  let cleanupDir: string | null = null;

  if (payload.mode === "example_fixtures") {
    productArg = "inputs/product.example.json";
    sourcesArg = "inputs/sources.example.json";
    funnelArg = "inputs/funnel.example.json";
    evalArg = "inputs/eval_claims.example.json";
  } else {
    const uiDir = path.join(root, "runs", ".ui-inputs", String(Date.now()));
    cleanupDir = uiDir;
    await fs.mkdir(uiDir, { recursive: true });

    const prodObj = {
      schema_version: "1.0",
      product_id:
        (payload.product.product_id ?? "").trim() ||
        payload.product.name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") ||
        "custom-product",
      name: payload.product.name.trim(),
      url: normalizeHttpUrl(payload.product.url),
      category: (payload.product.category ?? "").trim(),
      market: payload.product.market.trim() || "US",
      language: "en",
      features: (payload.product.features ?? []).filter(Boolean),
      audience_hypotheses: (payload.product.audience_hypotheses ?? []).filter(Boolean),
      goal: payload.product.goal.trim() || "increase organic paying subscribers",
      budget_currency: payload.product.budget_currency || "INR",
      cash_budget: Math.max(0, Number(payload.product.cash_budget) || 0),
      available_hours: Math.max(1, Number(payload.product.available_hours) || 8),
      monetization_model: payload.product.monetization_model || null,
      owned_channels: (payload.product.owned_channels ?? []).filter(Boolean),
    };

    const validComps = payload.competitors
      .map((c) => ({ ...c, url: normalizeHttpUrl(c.url) }))
      .filter((c) => c.name.trim() && c.url)
      .slice(0, 5);
    const candidates = validComps.map((c, i) => ({
      competitor_id: `comp-${String(i + 1).padStart(2, "0")}`,
      name: c.name.trim(),
      url: c.url,
      competitor_type: c.competitor_type,
      relevance_reason: "Entered via Growth Gap Workbench",
      urls: c.fallback_text?.trim() ? [] : [c.url],
      confirmed: true,
    }));

    const localSnapshots = validComps
      .map((c, i) =>
        c.fallback_text?.trim()
          ? {
              entity_id: `comp-${String(i + 1).padStart(2, "0")}`,
              source_url: c.url.trim(),
              source_type: "local_snapshot",
              text: c.fallback_text.trim(),
            }
          : null,
      )
      .filter(Boolean);

    if (payload.product.fallback_text?.trim()) {
      localSnapshots.unshift({
        entity_id: prodObj.product_id,
        source_url: prodObj.url,
        source_type: "local_snapshot",
        text: payload.product.fallback_text.trim(),
      });
    }

    const parsedSample =
      payload.vocSampleSize && Number(payload.vocSampleSize) >= 1 ? Math.floor(Number(payload.vocSampleSize)) : undefined;
    const manualNotes = payload.vocNote.trim()
      ? payload.vocNote
          .trim()
          .split(/\n{2,}/)
          .map((block) => block.trim())
          .filter(Boolean)
          .map((excerpt) => ({
            entity_id: prodObj.product_id,
            source_url: "manual://workbench/voc",
            source_type: "voc_excerpt",
            excerpt,
            ...(parsedSample ? { sample_size: parsedSample } : {}),
            limitations: ["Entered manually in UI workbench."],
          }))
      : [];

    const trendsCsvs = payload.trendsCsvText?.trim()
      ? [
          {
            entity_id: prodObj.product_id,
            csv_text: payload.trendsCsvText.trim(),
            market: prodObj.market,
          },
        ]
      : [];

    const prodFile = path.join(uiDir, "product.json");
    const srcFile = path.join(uiDir, "sources.json");
    await fs.writeFile(prodFile, JSON.stringify(prodObj, null, 2), "utf-8");
    await fs.writeFile(
      srcFile,
      JSON.stringify(
        {
          candidates,
          local_snapshots: localSnapshots,
          manual_notes: manualNotes,
          trends_csvs: trendsCsvs,
        },
        null,
        2,
      ),
      "utf-8",
    );
    if (
      payload.funnelBaseline &&
      (payload.funnelBaseline.sessions != null || payload.funnelBaseline.paidConversions != null)
    ) {
      const funnelFile = path.join(uiDir, "funnel.json");
      await fs.writeFile(
        funnelFile,
        JSON.stringify(
          {
            schema_version: "1.0",
            product_id: prodObj.product_id,
            cohort_window: "last_28_days",
            source_provenance: "workbench_manual_baseline",
            sessions: payload.funnelBaseline.sessions ?? null,
            paid_conversions: payload.funnelBaseline.paidConversions ?? null,
            limitations: ["Observational baseline entered manually in UI."],
          },
          null,
          2,
        ),
        "utf-8",
      );
      funnelArg = funnelFile;
    }
    productArg = prodFile;
    sourcesArg = srcFile;
  }

  const args = ["-m", "growth_gap.cli", "--product", productArg, "--sources", sourcesArg, "--yes"];
  if (funnelArg) args.push("--funnel", funnelArg);
  if (evalArg) args.push("--eval", evalArg);

  const env: NodeJS.ProcessEnv = {
    ...process.env,
    PYTHONPATH: path.join(root, "src"),
    PAID_SERVICES_ENABLED: "false",
  };
  if (payload.llmModel?.trim()) {
    env.GEMINI_MODEL = payload.llmModel.trim();
  }
  if (payload.maxLlmCalls && payload.maxLlmCalls > 0) {
    env.MAX_LLM_CALLS = String(Math.min(20, Math.floor(payload.maxLlmCalls)));
  }

  try {
    const { stdout, stderr } = await execFileAsync(pythonBin, args, {
      cwd: root,
      env,
      timeout: 120_000,
      maxBuffer: 2 * 1024 * 1024,
    });

    const combined = `${stdout}\n${stderr}`;
    const match = combined.match(/Run complete:\s*runs\/([^\s\n]+)/);
    if (!match) {
      throw new Error(`Pipeline finished without run ID output.\n${combined.slice(0, 600)}`);
    }
    return { runId: match[1].trim(), stdout };
  } finally {
    if (cleanupDir) {
      await fs.rm(cleanupDir, { recursive: true, force: true }).catch(() => undefined);
    }
  }
}
