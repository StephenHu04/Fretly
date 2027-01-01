"""The API on AWS Lambda (decision 044).

One function does both jobs. A request through its function URL goes to the
FastAPI app through Mangum. A job is started by invoking the function again,
asynchronously, with ``{"fretly_job": "<id>"}``: that invocation fetches the
recording from S3 and runs the pipeline, as the background thread does on a
server. Only callers with IAM permission can invoke it directly, so the
function URL can't start a job without an upload.

The app's start-up and shut-down (its "lifespan") are off: Mangum would run
them on every request. What start-up does, tidying up after jobs that died, is
done here once per cold start instead.

Settings come from the environment: ``FRETLY_DYNAMODB_TABLE``,
``FRETLY_S3_BUCKET``, ``FRETLY_UPLOADS=s3``, ``FRETLY_CORS_ORIGINS`` and
``FRETLY_STORAGE_DIR`` (on Lambda, under ``/tmp``).
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

from mangum import Mangum

from app.main import create_app
from app.warm_up import seed_numba_cache

log = logging.getLogger(__name__)
_lambda: dict[str, Any] = {}


def invoke_self(job_id: str, client: Any = None) -> None:
    """Start a job in a new invocation of this function, without waiting for it."""
    if client is None:
        if "client" not in _lambda:
            import boto3

            _lambda["client"] = boto3.client("lambda")
        client = _lambda["client"]
    client.invoke(FunctionName=os.environ["AWS_LAMBDA_FUNCTION_NAME"], InvocationType="Event",
                  Payload=json.dumps({"fretly_job": job_id}).encode())


seed_numba_cache()  # the code the image's build compiled, so the first job needn't (decision 046)
app = create_app(invoke=invoke_self)
app.state.recover()  # once per cold start
_http = Mangum(app, lifespan="off")


def handler(event: dict[str, Any], context: Any) -> Any:
    if "fretly_job" in event:
        app.state.run_stored_job(str(event["fretly_job"]))
        return {"job": event["fretly_job"]}
    return _http(event, context)
