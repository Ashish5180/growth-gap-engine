import { NextResponse } from "next/server";
import { assertLocalRequest, getDefaultRunTemplate, launchPipelineRun, listRuns, type LaunchRunPayload } from "@/lib/runs";

export async function GET() {
  const [runs, template] = await Promise.all([listRuns(), getDefaultRunTemplate()]);
  return NextResponse.json({ runs, template });
}

export async function POST(request: Request) {
  try {
    assertLocalRequest(request);
    const body = (await request.json()) as LaunchRunPayload;
    if (!body || !body.product?.name || !body.product?.url) {
      return NextResponse.json({ error: "Product name and URL are required." }, { status: 400 });
    }
    const result = await launchPipelineRun(body);
    return NextResponse.json(result, { status: 201 });
  } catch (error) {
    const message = error instanceof Error ? error.message : "Failed to launch pipeline run.";
    return NextResponse.json({ error: message }, { status: 500 });
  }
}
