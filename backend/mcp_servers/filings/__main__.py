from app.config import get_settings
from app.rag.rerank import start_reranker
from mcp_servers.common import run
from mcp_servers.filings.server import mcp

if __name__ == "__main__":
    s = get_settings()
    if s.rerank_enabled:
        start_reranker(s.reranker_model)  # warm up off the request path
    run(mcp)
