"""RAG over the MkDocs user guide: clean -> chunk -> embed -> store (Chroma) -> retrieve."""
import os
import re
import subprocess
from pathlib import Path

import chromadb
import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

ROOT = Path(__file__).parent
REPO = ROOT / "mkdocs"
DOCS = REPO / "docs" / "user-guide"
MODEL_DIR = Path(os.getenv("EMBED_DIR", ROOT / "models" / "bge"))
MAX_TOKENS = 400  # bge-small reads at most 512 tokens; leave room for the breadcrumb
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "  # from the BGE model card

FENCE = re.compile(r"^\s*(```|~~~)")


def ensure_docs():
    if not DOCS.exists():
        subprocess.run(["git", "clone", "--depth", "1",
                        "https://github.com/mkdocs/mkdocs.git", str(REPO)], check=True)


# ---------- cleaning ----------
def clean_prose(text):
    """Clean text that is NOT inside a code block or inline code."""
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    text = re.sub(r'<img[^>]*?alt="([^"]*)"[^>]*>', r"[image: \1]", text)
    text = re.sub(r"</?(div|img|span|a|p|br|small|button)\b[^>]*>", "", text)
    text = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"[image: \1]", text)        # images -> alt text
    text = re.sub(r"!\[([^\]]*)\]\[[^\]]*\]", r"[image: \1]", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)                  # [text](url)
    text = re.sub(r"\[([^\]]+)\]\[[^\]]*\]", r"\1", text)                 # [text][ref]
    text = re.sub(r"(?<!image: )\[([A-Za-z][^\]\n]*(?:\n[^\]\n]+)?)\](?![(\[:])",
                  lambda m: m[0] if m[1].startswith("image:") else m[1], text)  # [shortcut]
    text = re.sub(r"\{\s*[#.][^}]*\}", "", text)                          # { #anchor }
    return text


def clean(markdown):
    """Strip noise but keep every code block and inline code span exactly as written."""
    markdown = re.sub(r"^ {0,3}\[[^\]]+\]:\s+\S.*\n?", "", markdown, flags=re.M)  # link definitions
    out, prose, in_code = [], [], False

    def flush():
        text = "\n".join(prose)
        spans = []
        def hide(m):
            spans.append(m[0])
            return f"\x00{len(spans) - 1}\x00"
        text = re.sub(r"`[^`\n]+`", hide, text)                           # protect inline code
        text = clean_prose(text)
        text = re.sub(r"^\s*---+\s*$", "", text, flags=re.M)              # horizontal rules
        out.append(re.sub(r"\x00(\d+)\x00", lambda m: spans[int(m[1])], text))
        prose.clear()

    for line in markdown.splitlines():
        if FENCE.match(line):
            if not in_code:
                flush()
            in_code = not in_code
            out.append(line)
        elif in_code:
            out.append(line)
        else:
            prose.append(line)
    flush()
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


# ---------- chunking ----------
def sections(markdown):
    """Yield (heading_path, body). Splits on headings but ignores '#' lines inside code blocks."""
    path, body, in_code = [], [], False
    for line in markdown.splitlines():
        if FENCE.match(line):
            in_code = not in_code
        heading = None if in_code else re.match(r"^(#{1,6})\s+(.*)", line)
        if heading:
            if "".join(body).strip():
                yield [h for _, h in path], "\n".join(body).strip()
            level, title = len(heading[1]), heading[2].replace("*", "").strip()
            path = [(l, h) for l, h in path if l < level] + [(level, title)]
            body = []
        else:
            body.append(line)
    if "".join(body).strip():
        yield [h for _, h in path], "\n".join(body).strip()


def blocks(text):
    """Paragraphs, with each fenced code block kept whole."""
    block, in_code = [], False
    for line in text.splitlines():
        if FENCE.match(line):
            in_code = not in_code
        if not line.strip() and not in_code:
            if block:
                yield "\n".join(block)
            block = []
        else:
            block.append(line)
    if block:
        yield "\n".join(block)


def chunk_page(markdown, source, count_tokens, max_tokens=MAX_TOKENS):
    chunks = []
    for path, body in sections(markdown):
        crumb = " > ".join(path)
        parts, current = [], []
        for block in blocks(body):
            # a single oversized block is split by lines as a last resort
            pieces = [block] if count_tokens(block) <= max_tokens else block.splitlines()
            for piece in pieces:
                if current and count_tokens("\n\n".join(current + [piece])) > max_tokens:
                    parts.append("\n\n".join(current))
                    current = []
                current.append(piece)
        parts.append("\n\n".join(current))
        chunks += [{"text": f"[{crumb}]\n{p}", "source": source, "section": crumb} for p in parts]
    return chunks


# ---------- embedding ----------
class Embedder:
    def __init__(self, model_dir=MODEL_DIR, pooling="cls", max_length=512):
        self.tok = Tokenizer.from_file(str(Path(model_dir) / "tokenizer.json"))
        self.tok.no_padding()
        self.tok.no_truncation()
        self.session = ort.InferenceSession(str(Path(model_dir) / "model.onnx"),
                                            providers=["CPUExecutionProvider"])
        self.inputs = {i.name for i in self.session.get_inputs()}
        self.pooling, self.max_length = pooling, max_length

    def count(self, text):
        return len(self.tok.encode(text).ids)

    def embed(self, texts):
        vectors = []
        for text in texts:  # one at a time: no padding, simple, fast enough for ~150 chunks
            ids = self.tok.encode(text).ids
            if len(ids) > self.max_length:
                ids = ids[: self.max_length - 1] + ids[-1:]
            feed = {"input_ids": np.array([ids]), "attention_mask": np.ones((1, len(ids)), dtype=np.int64),
                    "token_type_ids": np.zeros((1, len(ids)), dtype=np.int64)}
            hidden = self.session.run(None, {k: v for k, v in feed.items() if k in self.inputs})[0][0]
            v = hidden[0] if self.pooling == "cls" else hidden.mean(axis=0)
            vectors.append((v / np.linalg.norm(v)).tolist())
        return vectors


# ---------- vector store ----------
def build_chunks(embedder, max_tokens=MAX_TOKENS):
    ensure_docs()
    chunks = []
    for path in sorted(DOCS.glob("*.md")):
        chunks += chunk_page(clean(path.read_text(encoding="utf-8")), path.name, embedder.count, max_tokens)
    return chunks


class Index:
    def __init__(self):
        self.embedder = Embedder()
        client = chromadb.PersistentClient(path=str(ROOT / "chroma_db"))
        try:
            client.delete_collection("mkdocs")  # rebuild each start, so docs/chunking changes apply
        except Exception:
            pass
        self.col = client.create_collection("mkdocs", configuration={"hnsw": {"space": "cosine"}})
        chunks = build_chunks(self.embedder)
        self.col.add(ids=[str(i) for i in range(len(chunks))],
                     documents=[c["text"] for c in chunks],
                     embeddings=self.embedder.embed([c["text"] for c in chunks]),
                     metadatas=[{"source": c["source"], "section": c["section"]} for c in chunks])

    def search(self, query, k=3):
        vector = self.embedder.embed([QUERY_PREFIX + query])

        def hits(**kw):
            res = self.col.query(query_embeddings=vector, **kw)
            return [{"text": d, "distance": dist, **m} for d, m, dist in
                    zip(res["documents"][0], res["metadatas"][0], res["distances"][0])]

        # A section named by a word in the query (e.g. "copyright") goes first.
        # "mkdocs" is skipped: it is in almost every question.
        words = {w.strip(".,?!") for w in query.lower().split()} - {"mkdocs"}
        sections = {m["section"] for m in self.col.get()["metadatas"]}
        named = sorted(s for s in sections if s.split(" > ")[-1].lower() in words)
        first = hits(n_results=1, where={"section": {"$in": named}}) if named else []
        rest = [h for h in hits(n_results=k) if h["text"] not in {f["text"] for f in first}]
        return (first + rest)[:k]
