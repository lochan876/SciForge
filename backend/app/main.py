
from fastapi import FastAPI

app = FastAPI(
    title="SciForge API",
    description="AI-powered research experiment generation and reproduction platform",
    version="0.1.0",
)


@app.get("/")
def root():
    return {
        "message": "Welcome to SciForge API",
        "status": "running",
    }


@app.get("/health")
def health_check():
    return {
        "status": "healthy",
        "service": "SciForge API",
    }
