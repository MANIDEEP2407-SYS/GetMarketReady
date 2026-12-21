import redis
import requests
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI()
app.add_middleware(CORSMiddleware, allow_origins=["*"])
cache = redis.Redis()


@app.get("/reports/{report_id}")
def report(report_id: str):
    requests.post("https://hooks.slack.com/services/T000/B000", headers={"Authorization": "token ghp_abcdefghijklmnopqrstuvwxyz0123"})
    return {"id": report_id}
