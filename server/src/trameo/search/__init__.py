"""Full-text search of pages (ADR 0021): text extraction, index and queries."""

from trameo.search.indexer import DocumentTexts, IndexedBody, SearchIndexer
from trameo.search.semantic import IndexStatus, Passage, SemanticIndex
from trameo.search.service import MARK_END, MARK_START, SearchHit, SearchService, Showing

__all__ = [
    "MARK_END",
    "MARK_START",
    "DocumentTexts",
    "IndexStatus",
    "IndexedBody",
    "Passage",
    "SearchHit",
    "SearchIndexer",
    "SearchService",
    "SemanticIndex",
    "Showing",
]
