from fastapi import FastAPI
import os
from dotenv import load_dotenv

load_dotenv()

app = FastAPI()

@app.get("/")
async def root():
    return {"message": "Evidence-Driven AI Research Engine"}

@app.get("/health")
async def health():
    return {"status": "healthy"}
