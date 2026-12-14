"""Run the sample questions; write retrieved context, agent traces and the graph to results/."""
from pathlib import Path

from agent import MODEL, ask, graph, index

SAMPLES = [
    ("Docs only", "How do I add a page to the navigation?"),
    ("Docs only", "How do I deploy my docs to GitHub Pages?"),
    ("Time only", "What's today's date?"),
    ("Both tools", "Give me the copyright line for my mkdocs.yml with the current year."),
    ("No tool", "Hi, what can you help me with?"),
    ("Not in docs", "Does MkDocs have a built-in PDF export?"),
]
out = Path("results")
out.mkdir(exist_ok=True)
(out / "graph.mmd").write_text(graph.get_graph().draw_mermaid())

context = ["# Retrieved context (top 3, cosine distance: lower is closer)"]
traces = [f"# Agent traces (model: {MODEL}, temperature 0)"]
for n, (kind, question) in enumerate(SAMPLES):
    if kind != "No tool" and kind != "Time only":
        context.append(f"\n## {question}")
        for h in index.search(question):
            context.append(f"\n**{h['distance']:.3f}** `{h['source']}`\n\n~~~~text\n{h['text']}\n~~~~")
    traces.append(f"\n## {kind}: {question}\n")
    for m in ask(question, thread=str(n))[1:]:
        if m.type == "ai" and m.tool_calls:
            traces += [f"- **call** `{c['name']}({c['args']})`" for c in m.tool_calls]
        elif m.type == "tool":
            first = [l for l in m.content.splitlines() if l.startswith(("Source:", "["))] or [m.content]
            traces.append(f"- **result** from `{m.name}`: {' | '.join(first)}")
        else:
            traces.append(f"\n**Answer:** {m.content}")
(out / "retrieval.md").write_text("\n".join(context))
(out / "traces.md").write_text("\n".join(traces))
print("\n".join(traces))
