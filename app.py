"""Small web API: uvicorn app:app  then open http://127.0.0.1:8000/docs"""
from fastapi import FastAPI

from agent import ask

app = FastAPI(title="MkDocs guide agent")


@app.get("/ask")
def answer(q: str, thread: str = "web"):
    messages = ask(q, thread)
    calls = [{"tool": c["name"], "args": c["args"]} for m in messages for c in getattr(m, "tool_calls", [])]
    return {"answer": messages[-1].content, "tool_calls": calls}
