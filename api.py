from fastapi import FastAPI, HTTPException, Header, Depends
from pydantic import BaseModel
from typing import List, Optional
from extractors.instagram import get_instagram_data
from extractors.tiktok import get_tiktok_data

app = FastAPI(
    title="SnapSave API",
    description="API for downloading Instagram and TikTok media",
    version="1.0.0",
)

API_KEY = "2+2=4;4^2=16"


async def verify_api_key(x_api_key: str = Header(...)):
    if x_api_key != API_KEY:
        raise HTTPException(status_code=403, detail="Invalid API Key")
    return x_api_key


class MediaItem(BaseModel):
    type: str
    url: str
    thumbnail: str
    caption: Optional[str] = None


class MediaResponse(BaseModel):
    results: List[MediaItem]


@app.get("/")
async def root():
    return {"message": "SnapSave API is running"}


@app.get(
    "/instagram", response_model=MediaResponse, dependencies=[Depends(verify_api_key)]
)
async def instagram_endpoint(url: str):
    data = await get_instagram_data(url)
    if "error" in data:
        raise HTTPException(status_code=400, detail=data["error"])
    return data


@app.get(
    "/tiktok", response_model=MediaResponse, dependencies=[Depends(verify_api_key)]
)
async def tiktok_endpoint(url: str):
    data = await get_tiktok_data(url, hq_video=False)
    if "error" in data:
        raise HTTPException(status_code=400, detail=data["error"])
    return data
