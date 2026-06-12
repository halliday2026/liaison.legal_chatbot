"""Retrieval and answer generation for the Liaison.legal chatbot.

Loads the vector store built by ingest.py, retrieves the most relevant
chunks for a question, and asks Claude to answer using only those chunks.
"""

import os
import pickle
from pathlib import Path

import numpy as np
from anthropic import Anthropic
from dotenv import load_dotenv
from sentence_transformers import SentenceTransformer

ROOT_DIR = Path(__file__).resolve().parent.parent
VECTORSTORE_DIR = ROOT_DIR / "vectorstore"

EMBEDDING_MODEL_NAME = "all-MiniLM-L6-v2"
TOP_K = 4
MIN_SIMILARITY = 0.2

REFUSAL_MESSAGE = "I don't have enough information in the provided documents to answer that."

SYSTEM_PROMPT = f"""You are an assistant that answers questions about Liaison.legal \
for investors, advisors, and law firm stakeholders.

Rules:
- Answer ONLY using the information in the context blocks provided below.
- After every claim, cite the source it came from using the format \
(Source: <filename>, Section: <section>, Chunk <chunk_id>).
- If the context does not contain enough information to answer the question, \
respond with exactly: "{REFUSAL_MESSAGE}"
- Do not use any outside knowledge or make assumptions beyond the provided context."""

load_dotenv(ROOT_DIR / ".env")

CLAUDE_MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-6")


def load_vectorstore() -> tuple[np.ndarray, list[dict]]:
    """Load the embeddings and chunk metadata produced by ingest.py."""
    embeddings_path = VECTORSTORE_DIR / "embeddings.npy"
    chunks_path = VECTORSTORE_DIR / "chunks.pkl"

    if not embeddings_path.exists() or not chunks_path.exists():
        raise FileNotFoundError(
            "Vector store not found. Run 'python src/ingest.py' first to build it."
        )

    embeddings = np.load(embeddings_path)
    with open(chunks_path, "rb") as f:
        chunks = pickle.load(f)

    return embeddings, chunks


def get_embedding_model() -> SentenceTransformer:
    return SentenceTransformer(EMBEDDING_MODEL_NAME)


def cosine_similarity(query_vec: np.ndarray, embeddings: np.ndarray) -> np.ndarray:
    """Cosine similarity between a single query vector and a matrix of embeddings."""
    query_norm = query_vec / np.linalg.norm(query_vec)
    embeddings_norm = embeddings / np.linalg.norm(embeddings, axis=1, keepdims=True)
    return embeddings_norm @ query_norm


def retrieve(
    query: str,
    embeddings: np.ndarray,
    chunks: list[dict],
    model: SentenceTransformer,
    top_k: int = TOP_K,
) -> list[dict]:
    """Return the top_k chunks most similar to the query, each with a similarity score."""
    query_vec = model.encode(query)
    scores = cosine_similarity(query_vec, embeddings)

    top_indices = np.argsort(scores)[::-1][:top_k]
    results = []
    for idx in top_indices:
        chunk = dict(chunks[idx])
        chunk["score"] = float(scores[idx])
        results.append(chunk)

    return results


def build_prompt(query: str, retrieved_chunks: list[dict]) -> str:
    """Format retrieved chunks and the question into a single user prompt."""
    context_blocks = []
    for chunk in retrieved_chunks:
        context_blocks.append(
            f"[Source: {chunk['source']} | Section: {chunk['section']} | "
            f"Chunk {chunk['chunk_id']}]\n{chunk['text']}"
        )

    context = "\n\n".join(context_blocks)
    return f"Context:\n{context}\n\nQuestion: {query}"


def generate_answer(
    query: str,
    embeddings: np.ndarray,
    chunks: list[dict],
    model: SentenceTransformer,
    top_k: int = TOP_K,
) -> dict:
    """Retrieve relevant chunks and generate a grounded, cited answer.

    Returns a dict with:
    - "answer": the generated answer text (str)
    - "retrieved_chunks": the chunks retrieved for this query, each with
      source, section, chunk_id, score, and text (for citations and debugging)
    """
    retrieved = retrieve(query, embeddings, chunks, model, top_k=top_k)

    if not retrieved or retrieved[0]["score"] < MIN_SIMILARITY:
        return {"answer": REFUSAL_MESSAGE, "retrieved_chunks": retrieved}

    client = Anthropic()
    response = client.messages.create(
        model=CLAUDE_MODEL,
        max_tokens=1024,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": build_prompt(query, retrieved)}],
    )

    answer_text = "".join(block.text for block in response.content if block.type == "text")

    return {"answer": answer_text, "retrieved_chunks": retrieved}
