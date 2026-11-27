"""
Hybrid RAG Service for `Store_Knowledge` (Choice 5C: BM25 Keyword Scoring + Dense Character N-Gram Cosine Vector Similarity).
Works 100% offline/free with zero external paid embedding dependencies and understands Egyptian Arabic variations.
"""
import math
import re
from collections import Counter
from typing import Any, Dict, List, Optional
from app.core.logging_config import trace_buffer
from app.db.repositories.knowledge_repo import KnowledgeRepository
from app.models.store_knowledge import StoreKnowledgeModel


class HybridRAGService:
    """
    Combines BM25 lexical term matching with character 3-gram cosine similarity
    to retrieve accurate store policies for Egyptian Arabic customer questions.
    """

    ARABIC_DIACRITICS = re.compile(r"[\u0617-\u061A\u064B-\u0652]")

    def __init__(self, knowledge_repo: Optional[KnowledgeRepository] = None):
        self.repo = knowledge_repo or KnowledgeRepository()

    @classmethod
    def normalize_arabic(cls, text: str) -> str:
        """Normalizes Arabic letters (Alef variants, Teh Marbuta, Yeh) for high-recall retrieval."""
        if not text:
            return ""
        t = cls.ARABIC_DIACRITICS.sub("", text.lower())
        t = re.sub("[إأآا]", "ا", t)
        t = re.sub("ى", "ي", t)
        t = re.sub("ة", "ه", t)
        t = re.sub("ؤ", "و", t)
        t = re.sub("ئ", "ي", t)
        t = re.sub(r"[^\w\s]", " ", t)
        return " ".join(t.split())

    @classmethod
    def tokenize(cls, text: str) -> List[str]:
        norm = cls.normalize_arabic(text)
        tokens = [w for w in norm.split() if len(w) > 1]
        # Also add stripped 'ال' (definite article) stems for Arabic matching
        stemmed = []
        for tok in tokens:
            stemmed.append(tok)
            if tok.startswith("ال") and len(tok) > 4:
                stemmed.append(tok[2:])
            elif tok.startswith("بال") and len(tok) > 5:
                stemmed.append(tok[3:])
        return stemmed

    @classmethod
    def char_ngrams(cls, text: str, n: int = 3) -> Counter:
        norm = cls.normalize_arabic(text).replace(" ", "")
        if len(norm) < n:
            return Counter([norm]) if norm else Counter()
        return Counter(norm[i : i + n] for i in range(len(norm) - n + 1))

    @staticmethod
    def cosine_similarity(vec1: Counter, vec2: Counter) -> float:
        if not vec1 or not vec2:
            return 0.0
        intersection = set(vec1.keys()) & set(vec2.keys())
        numerator = sum(vec1[x] * vec2[x] for x in intersection)
        sum1 = sum(v * v for v in vec1.values())
        sum2 = sum(v * v for v in vec2.values())
        denom = math.sqrt(sum1) * math.sqrt(sum2)
        return numerator / denom if denom > 0 else 0.0

    def search(self, query: str, top_k: int = 2, order_id: Optional[int] = None) -> List[Dict[str, Any]]:
        """
        Executes Hybrid RAG (BM25 + N-Gram Vector Cosine Similarity) across `Store_Knowledge`.
        """
        docs: List[StoreKnowledgeModel] = self.repo.list_all()
        if not docs or not query or not query.strip():
            return []

        q_tokens = self.tokenize(query)
        q_ngrams = self.char_ngrams(query)

        # Compute BM25 document frequencies
        doc_tokens_list: List[List[str]] = []
        df: Counter = Counter()
        for doc in docs:
            combined_text = f"{doc.topic} {doc.content} {' '.join(doc.keywords)}"
            d_tokens = self.tokenize(combined_text)
            doc_tokens_list.append(d_tokens)
            for unique_tok in set(d_tokens):
                df[unique_tok] += 1

        N = len(docs)
        avgdl = sum(len(dt) for dt in doc_tokens_list) / max(1, N)
        k1 = 1.5
        b = 0.75

        scored_results: List[Dict[str, Any]] = []
        for idx, doc in enumerate(docs):
            d_tokens = doc_tokens_list[idx]
            tf = Counter(d_tokens)
            dl = len(d_tokens)

            # 1. BM25 Score
            bm25_score = 0.0
            for q_tok in q_tokens:
                if q_tok in tf:
                    n_q = df[q_tok]
                    idf = math.log(1.0 + (N - n_q + 0.5) / (n_q + 0.5))
                    freq = tf[q_tok]
                    bm25_score += idf * ((freq * (k1 + 1)) / (freq + k1 * (1 - b + b * (dl / max(1.0, avgdl)))))

            # Boost if explicit keyword matches
            norm_query = self.normalize_arabic(query)
            keyword_boost = 0.0
            for kw in doc.keywords:
                norm_kw = self.normalize_arabic(kw)
                if norm_kw and norm_kw in norm_query:
                    keyword_boost += 1.5

            # 2. Vector Character N-Gram Cosine Score
            doc_ngrams = self.char_ngrams(f"{doc.topic} {doc.content} {' '.join(doc.keywords)}")
            vector_score = self.cosine_similarity(q_ngrams, doc_ngrams)

            # Combined Hybrid Score
            hybrid_score = round((bm25_score * 0.6) + (vector_score * 2.5) + keyword_boost, 4)
            if hybrid_score > 0.05:
                scored_results.append(
                    {
                        "id": doc.id,
                        "topic": doc.topic,
                        "content": doc.content,
                        "category": doc.category,
                        "metadata": doc.metadata,
                        "score": hybrid_score,
                    }
                )

        scored_results.sort(key=lambda x: x["score"], reverse=True)
        top_matches = scored_results[:top_k]

        if top_matches:
            trace_buffer.record(
                stage="rag_retrieval",
                message=f"Hybrid RAG retrieved {len(top_matches)} context chunk(s) for query",
                order_id=order_id,
                metadata={"topics": [m["topic"] for m in top_matches], "top_score": top_matches[0]["score"]},
            )
        return top_matches
