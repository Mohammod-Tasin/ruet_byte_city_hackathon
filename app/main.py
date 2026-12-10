import json, logging
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from . import sequencer
from .models import ACK

log = logging.getLogger("nightwatch")
app = FastAPI()


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.post("/decide")
async def decide(request: Request):
    try:
        event = json.loads(await request.body())
    except (ValueError, RecursionError):  # deeply nested JSON raises RecursionError, not ValueError
        event = None
    if not isinstance(event, dict):
        return JSONResponse({"error": "MALFORMED_JSON"}, 400)
    try:
        status, body = await sequencer.submit(event)
        return JSONResponse(body, status)
    except Exception:
        log.exception("unhandled error")
        return JSONResponse(dict(ACK), 200)
