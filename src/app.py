"""Streamlit chat interface for the Liaison.legal assistant."""

import csv
import io
import sys
from pathlib import Path

import streamlit as st

sys.path.append(str(Path(__file__).resolve().parent))

import rag  # noqa: E402

st.set_page_config(page_title="Liaison.legal Assistant", page_icon="⚖️")


@st.cache_resource
def load_resources():
    embeddings, chunks = rag.load_vectorstore()
    model = rag.get_embedding_model()
    return embeddings, chunks, model


def build_csv_export(messages: list[dict]) -> str:
    """Build a CSV of question/answer/citation pairs for the session (no debug content)."""
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["question", "answer", "citations"])

    pending_question = None
    for message in messages:
        if message["role"] == "user":
            pending_question = message["content"]
        elif message["role"] == "assistant" and pending_question is not None:
            citations = "; ".join(
                f"{c['source']} (Section: {c['section']}, Chunk {c['chunk_id']}, "
                f"score: {c['score']:.2f})"
                for c in message.get("retrieved_chunks", [])
            )
            writer.writerow([pending_question, message["content"], citations])
            pending_question = None

    return output.getvalue()


st.title("Liaison.legal Assistant")

with st.sidebar:
    st.markdown(
        "Ask questions about Liaison.legal's product, business model, "
        "go-to-market strategy, and competitive positioning.\n\n"
        "Answers are grounded only in the source documents "
        "(`Liaison_legal_Strategy_Brief.docx` and `CLAUDE.md`) and include "
        "citations to the document, section, and chunk they came from."
    )
    show_chunks = st.checkbox("Show retrieved chunks", value=False)

    if st.session_state.get("messages"):
        st.download_button(
            "Export Q&A (CSV)",
            data=build_csv_export(st.session_state.messages),
            file_name="liaison_legal_qa_export.csv",
            mime="text/csv",
        )

try:
    embeddings, chunks, embedding_model = load_resources()
except FileNotFoundError as e:
    st.error(f"{e}")
    st.stop()

if "messages" not in st.session_state:
    st.session_state.messages = []

for message in st.session_state.messages:
    with st.chat_message(message["role"]):
        st.markdown(message["content"])
        if message["role"] == "assistant" and message.get("retrieved_chunks"):
            with st.expander("Sources"):
                for chunk in message["retrieved_chunks"]:
                    st.markdown(
                        f"- **{chunk['source']}** | Section: {chunk['section']} | "
                        f"Chunk {chunk['chunk_id']} (score: {chunk['score']:.2f})"
                    )
            if show_chunks:
                with st.expander("Retrieved chunks (debug)"):
                    for chunk in message["retrieved_chunks"]:
                        st.markdown(
                            f"**{chunk['source']} | Section: {chunk['section']} | "
                            f"Chunk {chunk['chunk_id']} | score: {chunk['score']:.3f}**"
                        )
                        st.text(chunk["text"])

if prompt := st.chat_input("Ask a question about Liaison.legal..."):
    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)

    with st.chat_message("assistant"):
        with st.spinner("Thinking..."):
            result = rag.generate_answer(prompt, embeddings, chunks, embedding_model)

        st.markdown(result["answer"])

        if result["retrieved_chunks"]:
            with st.expander("Sources"):
                for chunk in result["retrieved_chunks"]:
                    st.markdown(
                        f"- **{chunk['source']}** | Section: {chunk['section']} | "
                        f"Chunk {chunk['chunk_id']} (score: {chunk['score']:.2f})"
                    )

        if show_chunks and result["retrieved_chunks"]:
            with st.expander("Retrieved chunks (debug)"):
                for chunk in result["retrieved_chunks"]:
                    st.markdown(
                        f"**{chunk['source']} | Section: {chunk['section']} | "
                        f"Chunk {chunk['chunk_id']} | score: {chunk['score']:.3f}**"
                    )
                    st.text(chunk["text"])

    st.session_state.messages.append(
        {
            "role": "assistant",
            "content": result["answer"],
            "retrieved_chunks": result["retrieved_chunks"],
        }
    )
