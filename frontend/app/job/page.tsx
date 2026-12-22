import type { Metadata } from "next";
import { Suspense } from "react";

import { JobView } from "./job-view";

export const metadata: Metadata = { title: "Your tab · Fretly" };

// A static site can't have a page per job, so the job is in the query string: /job?id=… (decision 038).
export default function JobPage() {
  return (
    <Suspense fallback={<p>Loading…</p>}>
      <JobView />
    </Suspense>
  );
}
