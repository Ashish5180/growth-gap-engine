import { NextResponse } from "next/server";
import { assertLocalRequest, discoverCompetitors } from "@/lib/runs";

export async function POST(request: Request) {
  try {
    assertLocalRequest(request);
    const body = (await request.json()) as {
      name?: string;
      url?: string;
      category?: string;
      market?: string;
      goal?: string;
      llmModel?: string;
    };
    if (!body?.name?.trim() || !body?.url?.trim()) {
      return NextResponse.json({ error: "Enter Product Name and URL first to auto-discover competitors." }, { status: 400 });
    }
    const result = await discoverCompetitors({
      name: body.name,
      url: body.url,
      category: body.category,
      market: body.market ?? "US",
      goal: body.goal ?? "increase organic paying subscribers",
      llmModel: body.llmModel,
    });
    return NextResponse.json(result);
  } catch (error) {
    const message = error instanceof Error ? error.message : "Auto-discovery failed.";
    return NextResponse.json({ error: message }, { status: 500 });
  }
}
