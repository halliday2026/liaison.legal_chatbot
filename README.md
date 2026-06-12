# Liaison.legal RAG Chatbot

A simple Retrieval-Augmented Generation (RAG) chatbot built for an MBA
assignment. It answers questions about Liaison.legal — its product, business
model, go-to-market strategy, and competitive positioning — using two source
documents as its only knowledge base:

- `data/Liaison_legal_Strategy_Brief.docx`
- `data/CLAUDE.md`

Answers are grounded only in retrieved chunks from these documents, with
citations to the source file, section heading, and chunk. If a question
isn't covered by the documents, the assistant refuses to answer rather than
guessing.

## Architecture

1. **Ingestion** (`src/ingest.py`) — reads the `.docx` and `.md` files in
   `data/`, splits them into overlapping chunks (tracking the section
   heading each chunk falls under), embeds the chunks with
   `sentence-transformers` (`all-MiniLM-L6-v2`), and saves the embeddings
   and chunk metadata to `vectorstore/`.
2. **Retrieval & generation** (`src/rag.py`) — embeds the user's question,
   finds the most similar chunks via cosine similarity, and asks Claude to
   answer using only those chunks. If the best match is below a similarity
   threshold, it returns a fixed refusal message without calling the API.
3. **Chat UI** (`src/app.py`) — a Streamlit chat interface that displays
   answers, source citations, and (optionally) the raw retrieved chunks for
   debugging/failure analysis.

## Setup

1. Create and activate a virtual environment, then install dependencies:

   ```
   python -m venv venv
   venv\Scripts\activate
   pip install -r requirements.txt
   ```

2. Copy `.env.example` to `.env` and fill in your Anthropic API key. You can
   also override the model used for generation:

   ```
   ANTHROPIC_API_KEY=your-api-key-here
   ANTHROPIC_MODEL=claude-sonnet-4-6
   ```

3. Place the two source documents in `data/`:

   - `Liaison_legal_Strategy_Brief.docx`
   - `CLAUDE.md`

## Usage

1. Build the vector store (re-run this any time the documents change):

   ```
   python src/ingest.py
   ```

2. Launch the chat app:

   ```
   streamlit run src/app.py
   ```

3. Ask questions about Liaison.legal. Each answer includes a "Sources"
   section listing the document, section heading, and chunk it was drawn
   from. Enable "Show retrieved chunks" in the sidebar to inspect the full
   retrieved chunk text and similarity scores for each question — useful for
   failure analysis.
