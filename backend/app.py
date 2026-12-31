"""Local FastAPI entry point. Each request gets fresh agent memory."""

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse

from code_analyzer import __version__
from code_analyzer.query.pipeline import CodePipeline
from code_analyzer.query.static_review import review_bytes
from backend.schemas import CodeAnalyzeRequest, CommonResponse, StaticReviewRequest

app = FastAPI(title="CodeMate", description="Python 代码审查与分析", version=__version__)
pipeline = CodePipeline()


@app.get("/api/health", response_model=CommonResponse)
def health_check():
    return CommonResponse(message="CodeMate Backend is running", data={
        "status": "healthy",
        "model": pipeline.config.model_name,
        "has_key": pipeline.config.has_valid_api_key(),
    })


@app.get("/api/tools", response_model=CommonResponse)
def get_tools():
    schemas = pipeline.reviewer_agent.tool_registry.get_tools_schema()
    return CommonResponse(data={"total": len(schemas), "tools": schemas})


def _analyze(req: CodeAnalyzeRequest, task: str):
    inline = req.code is not None
    result = pipeline.new_session().run_pipeline(
        target=req.code if inline else req.file_path,
        task_type=task,
        source_kind="code" if inline else "file",
        instructions=req.instructions,
    )
    if result["success"]:
        return CommonResponse(data=result)
    status = 502 if result["error_type"] in {"model_error", "max_iterations"} else 400
    error = CommonResponse(code=status, message=result["error"], data=result)
    return JSONResponse(status_code=status, content=error.model_dump(mode="json"))


@app.post("/api/pipeline/analyze", response_model=CommonResponse)
def analyze_code(req: CodeAnalyzeRequest):
    return _analyze(req, req.task_type)


@app.post("/api/review/static", response_model=CommonResponse)
def static_review_endpoint(req: StaticReviewRequest):
    """Check a single inline snapshot without a model, file access or execution."""
    try:
        report = review_bytes(req.code.encode("utf-8"))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return CommonResponse(data=report.model_dump(mode="json", exclude_none=True))


@app.post("/api/review", response_model=CommonResponse)
def review_endpoint(req: CodeAnalyzeRequest):
    return _analyze(req, "review")


@app.post("/api/test/generate", response_model=CommonResponse)
def test_endpoint(req: CodeAnalyzeRequest):
    return _analyze(req, "test")


@app.post("/api/refactor", response_model=CommonResponse)
def refactor_endpoint(req: CodeAnalyzeRequest):
    return _analyze(req, "refactor")


@app.post("/api/explain", response_model=CommonResponse)
def explain_endpoint(req: CodeAnalyzeRequest):
    return _analyze(req, "explain")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("backend.app:app", host="127.0.0.1", port=8000)
