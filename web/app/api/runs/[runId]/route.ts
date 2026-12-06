import type { NextRequest } from "next/server";
import { NextResponse } from "next/server";
import { getRunDetail } from "@/lib/runs";

export async function GET(_req: NextRequest, ctx: RouteContext<"/api/runs/[runId]">) {
  try {
    const { runId } = await ctx.params;
    const detail = await getRunDetail(runId);
    if (!detail) {
      return NextResponse.json({ error: "Run not found." }, { status: 404 });
    }
    return NextResponse.json(detail);
  } catch (error) {
    const message = error instanceof Error ? error.message : "Failed to load run.";
    return NextResponse.json({ error: message }, { status: 400 });
  }
}
