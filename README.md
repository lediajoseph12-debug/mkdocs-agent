# MkDocs guide agent (LangGraph + Ollama + RAG)

## Run
```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
ollama pull qwen3:4b-instruct
python get_embedding_model.py   # once
python agent.py                 # chat
python run_samples.py           # regenerates results/
python evaluate.py              # RAG comparison table
uvicorn app:app                 # web API, http://127.0.0.1:8000/docs
```
Docs are cloned automatically (tested on mkdocs commit 2862536).

## 1. Chunking
Split on Markdown headings (all levels), ignoring `#` lines inside code blocks (the guides contain YAML/code comments that would otherwise look like headings). Each chunk starts with its breadcrumb, e.g. `[Configuration > Documentation layout > nav]`. Sections over 400 tokens are split between paragraphs; code blocks stay whole unless one is itself too big. No overlap: the breadcrumb carries the context. Result: 114 chunks, median 191 tokens, max 411, none truncated (the model limit is 512).

Why: the guides are reference docs where one heading is one setting or task.

## 2. Cleaning
| Removed or changed | Why |
|---|---|
| Link URLs (`[text](url)`, `[text][ref]`, `[text]`) and link definitions | URL strings add tokens, little meaning; the text is kept |
| HTML tags and comments in prose | Layout markup (e.g. the theme image carousel) |
| Images | Replaced by their alt text |
| `{ #anchor }` attributes, `---` rules | Syntax noise |
| **Kept:** code blocks and inline code, exactly | The YAML and commands are often the answer, including literal `<script>` examples |

The user guides have no `!!!` admonitions, so there is no rule for them.
Tokens: 26,212 raw, 22,919 cleaned (about 13% fewer). On the evaluation, cleaning did **not** improve ranking (see below); it is kept for a shorter, more readable context.

## 3. Embedding model
`BAAI/bge-small-en-v1.5` (ONNX export), 384 dimensions, 512-token limit, CLS pooling, normalized, with the model's query prefix. Runs on CPU. `nomic-embed-text` (used in the lab) was **not** compared.

## 4. Vector DB and metric
Chroma, persisted to disk, **cosine** distance (Chroma's default is L2). Vectors are normalized, so cosine, dot product and L2 rank the same; cosine is the easiest to read. The index is rebuilt at each start.

## Evaluation
21 questions I wrote; a hit means a retrieved chunk contains the expected answer string.

| Setup | Chunks | Truncated | Hit@1 | Hit@3 | MRR@5 |
|---|---|---|---|---|---|
| **Chosen:** headers + cleaning + bge-small | 114 | 0 | 16/21 | 20/21 | 0.857 |
| Fixed 1000 chars instead of headers | 108 | 0 | 12/21 | 19/21 | 0.716 |
| No cleaning | 122 | 0 | 17/21 | 20/21 | 0.881 |
| No query prefix | 114 | 0 | 14/21 | 20/21 | 0.803 |
| all-MiniLM-L6-v2, 200-token chunks | 176 | 0 | 11/21 | 20/21 | 0.742 |

Reading it: header chunking and the query prefix help clearly. A one-question difference (cleaning) is noise on a set this small. The MiniLM row also uses smaller chunks, because it reads at most 256 tokens.

Hybrid search (BM25 + dense, reciprocal rank fusion) was also tried in a throwaway script, not in `evaluate.py`: Hit@3 fell from 20/21 to 19/21 and MRR from 0.857 to 0.810, so it was not used.

**Failure found and fixed:** the copyright question did not retrieve the `copyright` section. Search now puts a section first when its heading is a word in the query (except "mkdocs"). On the same 21 questions, Hit@3 rose from 20/21 to 21/21. The table above measures plain vector search. This rule was designed after seeing the failure, so it is not an unseen test.

## 5. Sample questions and retrieved context
Full text in [results/retrieval.md](results/retrieval.md) (searched with the raw question; the agent may rewrite it).

## 6. Agent
A ReAct loop: `agent` -> `tools` -> `agent`, with an in-memory checkpointer. Tools: `search_mkdocs_docs(query)` (top 3 chunks) and `get_time(timezone)`.

```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	agent(agent)
	tools(tools<hr/><small><em>__tools = search_mkdocs_docs, get_time</em></small>)
	__end__([<p>__end__</p>]):::last
	__start__ --> agent;
	agent -.-> __end__;
	agent -.-> tools;
	tools --> agent;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
```

## 7. Traces
See [results/traces.md](results/traces.md), produced with `qwen3:4b-instruct` on Google Colab (times are the Colab server's clock). All six sample questions used the expected tools.

In earlier runs the copyright question first skipped the doc search, then retrieved the wrong sections. The system prompt and the search were changed to fix this.

## Not done
Image embeddings (bonus 1) and a Streamlit UI. The FastAPI app covers bonus 2.
