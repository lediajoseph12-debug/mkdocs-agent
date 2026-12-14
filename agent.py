"""LangGraph ReAct agent with two tools: MkDocs doc search and the current time."""
import os
from datetime import datetime
from zoneinfo import ZoneInfo

from langchain_core.messages import SystemMessage
from langchain_core.tools import tool
from langchain_ollama import ChatOllama
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition

from rag import Index

MODEL = os.getenv("MODEL", "qwen3:4b-instruct")
index = Index()


@tool
def search_mkdocs_docs(query: str) -> str:
    """Search the official MkDocs user guide. Use for ANY question about MkDocs: installing, mkdocs.yml
    settings, navigation, pages, themes, plugins, building and deploying.
    `query`: a few keywords naming the setting or task, for example 'theme setting'."""
    return "\n\n---\n\n".join(f"Source: {h['source']}\n{h['text']}" for h in index.search(query))


@tool
def get_time(timezone: str = "local") -> str:
    """Get today's date and the current time. Use for any question that needs the date, time or current year.
    Keep `timezone` as 'local' unless the user names a city or country."""
    now = datetime.now() if timezone == "local" else datetime.now(ZoneInfo(timezone))
    return now.strftime("%A %d %B %Y, %H:%M:%S")


TOOLS = [search_mkdocs_docs, get_time]
SYSTEM = """You are a MkDocs guide. You do NOT know MkDocs or today's date from memory.
Rules:
1. Question about MkDocs -> you MUST call search_mkdocs_docs before answering.
2. Question needing a date, time or year -> you MUST call get_time.
3. Writing a line or setting for mkdocs.yml is an MkDocs question: search the docs for the setting name. If it also needs the date or year, you MUST call both get_time and search_mkdocs_docs before answering.
4. Greeting or question about yourself -> answer directly: you help with MkDocs and can tell the time.
After tool results, answer only from them and name the source file. If they do not answer the question, say so."""

llm = ChatOllama(model=MODEL, temperature=0, reasoning=os.getenv("REASONING") == "1", num_ctx=8192).bind_tools(TOOLS)


def agent(state: MessagesState):
    return {"messages": [llm.invoke([SystemMessage(SYSTEM)] + state["messages"])]}


builder = StateGraph(MessagesState)
builder.add_node("agent", agent)
builder.add_node("tools", ToolNode(TOOLS, handle_tool_errors=True))
builder.add_edge(START, "agent")
builder.add_conditional_edges("agent", tools_condition)
builder.add_edge("tools", "agent")
graph = builder.compile(checkpointer=InMemorySaver())


def ask(question, thread="1"):
    """Return the messages of this turn."""
    config = {"configurable": {"thread_id": thread}, "recursion_limit": 8}
    messages = graph.invoke({"messages": [("human", question)]}, config)["messages"]
    start = max(i for i, m in enumerate(messages) if m.type == "human")
    return messages[start:]


if __name__ == "__main__":
    while question := input("You: ").strip():
        print("AI: ", ask(question)[-1].content)
