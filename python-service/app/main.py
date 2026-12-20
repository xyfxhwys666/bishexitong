from fastapi import FastAPI, File, Form, HTTPException, UploadFile
import httpx
import logging

from .local_config import load_local_config

load_local_config()

from .image_pipeline import process_image

app = FastAPI(title="Face Privacy Image Service", version="0.1.0")
logger = logging.getLogger(__name__)


@app.get("/health")
def health() -> dict:
    return {"status": "UP", "service": "python-image-service"}


@app.post("/api/v1/process")
async def process(
    file: UploadFile = File(...),
    strategy: str = Form("mosaic"),
    privacy_level: str = Form("standard"),
    task_id: int = Form(0),
    progress_token: str = Form(""),
) -> dict:
    if file.content_type and not file.content_type.startswith("image/"):
        raise HTTPException(status_code=415, detail="only image uploads are supported")
    try:
        raw = await file.read()
        if len(raw) > 10 * 1024 * 1024:
            raise ValueError("image size must be at most 10 MB")
        if not raw:
            raise ValueError("image file is empty")
        def publish(event: dict) -> None:
            if not task_id or not progress_token:
                return
            try:
                httpx.post(f"http://127.0.0.1:8080/api/v1/tasks/{task_id}/progress",
                           json={"token": progress_token, "event": event}, timeout=1.5)
            except Exception:
                logger.warning("progress callback unavailable")
        publish({"phase": "decode", "message": "图片解码并开始人脸检测"})
        return process_image(raw, strategy, privacy_level, publish)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("image processing failed")
        raise HTTPException(status_code=500, detail="image processing failed") from exc
