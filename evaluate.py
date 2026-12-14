"""Compare RAG design choices on 21 questions. A hit = a retrieved chunk contains the answer string."""
import re
from pathlib import Path

import numpy as np

from rag import DOCS, ROOT, QUERY_PREFIX, Embedder, chunk_page, clean, ensure_docs

QUESTIONS = [
    ("How do I add a page to the navigation?", "nav:"),
    ("How do I set the copyright notice?", "Set the copyright information"),
    ("How do I deploy my docs to GitHub Pages?", "mkdocs gh-deploy"),
    ("What Python package command installs MkDocs?", "pip install mkdocs"),
    ("How do I change the theme to readthedocs?", "name: readthedocs"),
    ("How can I add my own CSS file?", "extra_css"),
    ("How do I change the port of the preview server?", "dev_addr"),
    ("How do I make the build fail on warnings?", "strict"),
    ("Where does the built site get written?", "site_dir"),
    ("How do I link from one page to another?", "Linking to pages"),
    ("How do I write a table?", "Tables"),
    ("How do I use an environment variable in mkdocs.yml?", "!ENV"),
    ("How do I share settings between several config files?", "INHERIT"),
    ("How do I use a custom domain?", "CNAME"),
    ("How do I customize the 404 page?", "404.html"),
    ("How do I override a block in the theme template?", "{% block"),
    ("How do I show the site in another language?", "locale"),
    ("How do I exclude draft files from the built site?", "exclude_docs"),
    ("How do I turn off search word splitting on dots or change the separator?", "separator"),
    ("How do I add metadata such as a title to one page?", "Meta-Data"),
    ("Give me the copyright line for my mkdocs.yml with the current year.", "Set the copyright information"),
]


def fixed_chunks(text, source, size=1000, overlap=150):
    return [{"text": text[i:i + size], "source": source} for i in range(0, len(text), size - overlap)]


def run(name, embedder, chunking="headers", cleaning=True, prefix=QUERY_PREFIX, max_tokens=400):
    chunks = []
    for path in sorted(DOCS.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        text = clean(text) if cleaning else text
        chunks += (chunk_page(text, path.name, embedder.count, max_tokens) if chunking == "headers"
                   else fixed_chunks(text, path.name))
    matrix = np.array(embedder.embed([c["text"] for c in chunks]))
    ranks = []
    for question, answer in QUESTIONS:
        order = np.argsort(-(matrix @ np.array(embedder.embed([prefix + question])[0])))[:5]
        ranks.append(next((r for r, i in enumerate(order, 1) if answer in chunks[i]["text"]), None))
    hit = lambda k: sum(r is not None and r <= k for r in ranks)
    mrr = sum(1 / r for r in ranks if r) / len(ranks)
    too_long = sum(embedder.count(c["text"]) > embedder.max_length for c in chunks)
    print(f"| {name} | {len(chunks)} | {too_long} | {hit(1)}/{len(QUESTIONS)} | {hit(3)}/{len(QUESTIONS)} | {mrr:.3f} |")


ensure_docs()
bge = Embedder()
print("| Setup | Chunks | Truncated | Hit@1 | Hit@3 | MRR@5 |\n|---|---|---|---|---|---|")
run("**Chosen:** headers + cleaning + bge-small", bge)
run("Fixed 1000 chars instead of headers", bge, chunking="fixed")
run("No cleaning", bge, cleaning=False)
run("No query prefix", bge, prefix="")
mini_dir = ROOT / "models" / "minilm"
if mini_dir.exists():
    mini = Embedder(mini_dir, pooling="mean", max_length=256)
    run("all-MiniLM-L6-v2, 200-token chunks", mini, prefix="", max_tokens=200)

from rag import Index
ix = Index()
found = sum(any(a in h["text"] for h in ix.search(q)) for q, a in QUESTIONS)
print(f"With heading match (used by the agent): Hit@3 {found}/{len(QUESTIONS)}")
