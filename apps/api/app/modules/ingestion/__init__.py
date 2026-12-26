"""Ingestion module: the processing side of document ingestion (Block 4.3).

ADR-0010 D1: owns validation, extraction, normalization, chunking, processing and
step state; the queue itself and storage are shared infrastructure, the documents
and versions belong to the knowledge module. Block 4.3 delivers the job kinds and
the manual retry; the handlers (upload registration, storage cleanup, parsing)
follow in Blocks 4.4 and 4.5.

Public interface: ``ingestion_job_kinds``, ``retry_failed_ingestion`` and
``RetryResult``.
"""

from app.modules.ingestion.kinds import ingestion_job_kinds
from app.modules.ingestion.retry import RetryResult, retry_failed_ingestion

__all__ = ["RetryResult", "ingestion_job_kinds", "retry_failed_ingestion"]
