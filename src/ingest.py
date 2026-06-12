"""Load the source documents, split them into chunks, embed the chunks,
and save everything to the local vector store.

Run this script whenever the documents in data/ change:
    python src/ingest.py
"""

import pickle
from pathlib import Path

import numpy as np
from docx import Document
from sentence_transformers import SentenceTransformer

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"
VECTORSTORE_DIR = ROOT_DIR / "vectorstore"

EMBEDDING_MODEL_NAME = "all-MiniLM-L6-v2"
CHUNK_SIZE = 800
CHUNK_OVERLAP = 150
DEFAULT_SECTION = "General"


def load_docx_sections(path: Path) -> list[tuple[str, str]]:
    """Return (section_heading, paragraph_text) pairs in document order.

    Paragraphs styled as "Heading *" or "Title" update the current section
    heading rather than being treated as body text.
    """
    doc = Document(path)
    sections = []
    current_heading = DEFAULT_SECTION

    for p in doc.paragraphs:
        text = p.text.strip()
        if not text:
            continue
        style_name = p.style.name if p.style is not None else ""
        if style_name.startswith("Heading") or style_name == "Title":
            current_heading = text
            continue
        sections.append((current_heading, text))

    return sections


def load_markdown_sections(path: Path) -> list[tuple[str, str]]:
    """Return (section_heading, line_text) pairs in document order.

    Lines starting with '#' update the current section heading rather than
    being treated as body text.
    """
    sections = []
    current_heading = DEFAULT_SECTION

    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("#"):
            current_heading = line.lstrip("#").strip()
            continue
        sections.append((current_heading, line))

    return sections


def chunk_sections(sections: list[tuple[str, str]], source_name: str) -> list[dict]:
    """Group (heading, text) pairs into overlapping chunks of ~CHUNK_SIZE chars.

    Each chunk dict has the chunk text, its source file name, the section
    heading that was active when the chunk started, and a chunk_id (its
    position within that source document).
    """
    chunks = []
    chunk_id = 0
    buffer = ""
    buffer_heading = sections[0][0] if sections else DEFAULT_SECTION

    for heading, text in sections:
        if not buffer:
            buffer_heading = heading

        if buffer and len(buffer) + len(text) > CHUNK_SIZE:
            chunks.append(
                {
                    "text": buffer.strip(),
                    "source": source_name,
                    "chunk_id": chunk_id,
                    "section": buffer_heading,
                }
            )
            chunk_id += 1
            buffer = buffer[-CHUNK_OVERLAP:]
            buffer_heading = heading

        buffer += ("\n\n" if buffer else "") + text

    if buffer.strip():
        chunks.append(
            {
                "text": buffer.strip(),
                "source": source_name,
                "chunk_id": chunk_id,
                "section": buffer_heading,
            }
        )

    return chunks


def main():
    all_chunks: list[dict] = []

    for file_path in sorted(DATA_DIR.iterdir()):
        if file_path.suffix.lower() == ".docx":
            sections = load_docx_sections(file_path)
        elif file_path.suffix.lower() == ".md":
            sections = load_markdown_sections(file_path)
        else:
            continue

        doc_chunks = chunk_sections(sections, file_path.name)
        all_chunks.extend(doc_chunks)
        print(f"{file_path.name}: {len(doc_chunks)} chunks")

    if not all_chunks:
        print(f"No .docx or .md files found in {DATA_DIR}")
        return

    print(f"\nEmbedding {len(all_chunks)} chunks with '{EMBEDDING_MODEL_NAME}'...")
    model = SentenceTransformer(EMBEDDING_MODEL_NAME)
    texts = [chunk["text"] for chunk in all_chunks]
    embeddings = model.encode(texts, show_progress_bar=True)

    VECTORSTORE_DIR.mkdir(exist_ok=True)
    np.save(VECTORSTORE_DIR / "embeddings.npy", embeddings)
    with open(VECTORSTORE_DIR / "chunks.pkl", "wb") as f:
        pickle.dump(all_chunks, f)

    print(f"\nSaved vector store to {VECTORSTORE_DIR}")
    print(f"Total chunks: {len(all_chunks)}")


if __name__ == "__main__":
    main()
