import { Suspense } from "react";
import { connection } from "next/server";
import { Workbench } from "@/components/Workbench";
import { getDefaultRunTemplate, getRunDetail, listRuns } from "@/lib/runs";

async function WorkbenchLoader() {
  await connection();
  const [runs, template] = await Promise.all([listRuns(), getDefaultRunTemplate()]);
  const initialDetail = runs.length > 0 ? await getRunDetail(runs[0].run_id) : null;

  return <Workbench initialRuns={runs} initialDetail={initialDetail} template={template} />;
}

export default function HomePage() {
  return (
    <Suspense
      fallback={
        <div className="flex min-h-screen items-center justify-center bg-[var(--bg)] text-sm text-[var(--ink-muted)]">
          Loading Growth Gap Workbench…
        </div>
      }
    >
      <WorkbenchLoader />
    </Suspense>
  );
}
