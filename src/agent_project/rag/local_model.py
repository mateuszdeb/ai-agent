"""Configure the local model shared by the RAG demo and benchmark."""

import os
from urllib.parse import urlsplit

from dotenv import load_dotenv

from agent_project.llm import OpenRouterClient


def create_local_rag_client() -> OpenRouterClient:
    load_dotenv()
    base_url = os.getenv("LLM_BASE_URL", "")
    endpoint = urlsplit(base_url)
    if endpoint.scheme not in {"http", "https"} or endpoint.hostname not in {
        "127.0.0.1", "localhost", "::1",
    }:
        raise ValueError("Local RAG requires a loopback LLM_BASE_URL")
    model = os.getenv("MODEL_NAME")
    if not model:
        raise ValueError("Local RAG requires MODEL_NAME")
    return OpenRouterClient(
        base_url=base_url, model=model, api_key="local", reasoning_effort="none"
    )
