"""Full-text search of pages (ADR 0021): text extraction, index and queries."""

from trameo.search.indexer import DocumentTexts, SearchIndexer
from trameo.search.service import MARK_END, MARK_START, SearchHit, SearchService

__all__ = ["MARK_END", "MARK_START", "DocumentTexts", "SearchHit", "SearchIndexer", "SearchService"]
