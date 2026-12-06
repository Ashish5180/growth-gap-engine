import type { NextRequest } from "next/server";
import { NextResponse } from "next/server";
import { assertLocalRequest, updateApprovalState } from "@/lib/runs";
import type { ApprovalState } from "@/lib/types";

const VALID_STATES = new Set<ApprovalState>([
  "pending_approval",
  "approved_for_research",
  "approved_for_execution",
  "approved",
  "rejected",
]);

export async function PATCH(
  request: NextRequest,
  ctx: RouteContext<"/api/runs/[runId]/opportunities/[oppId]">,
) {
  try {
    assertLocalRequest(request);
    const { runId, oppId } = await ctx.params;
    const body = (await request.json()) as { approval_state?: ApprovalState };
    if (!body.approval_state || !VALID_STATES.has(body.approval_state)) {
      return NextResponse.json({ error: "Invalid approval_state." }, { status: 400 });
    }
    const opportunities = await updateApprovalState(runId, oppId, body.approval_state);
    return NextResponse.json({ opportunities });
  } catch (error) {
    const message = error instanceof Error ? error.message : "Failed to update approval state.";
    const status = message.includes("Execution approval blocked")
      ? 409
      : message.includes("Unauthorized") || message.includes("origin") || message.includes("token")
        ? 403
        : 400;
    return NextResponse.json({ error: message }, { status });
  }
}
