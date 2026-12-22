import { Suspense } from "react";

import { ServerStatus } from "./server-status";
import { UploadForm } from "./upload-form";

export default function Home() {
  return (
    <>
      <p>
        Upload a recording of one guitar. Fretly finds the notes and chooses a string and fret for each one. The
        notes are placed in order, without rhythm yet.
      </p>
      <ServerStatus />
      <Suspense fallback={<p>Loading the form…</p>}>
        <UploadForm />
      </Suspense>
    </>
  );
}
