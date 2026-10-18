from hifc.ingest.build import build_source_document, source_id_from_text
from hifc.ingest.chunking import locate_quote, split_into_chunks
from hifc.ingest.csv_source import load_csv_sources
from hifc.ingest.detect import (
    AUTHOR_PERSPECTIVE_DEFAULT,
    detect_language,
    detect_source_type,
)
from hifc.ingest.errors import FolderIngestError, IngestError, YoutubeTranscriptUnavailable
from hifc.ingest.file_source import build_source_from_file, build_source_from_paste
from hifc.ingest.folder import FailedFile, FolderIngestResult, ProcessedFile, run_folder_ingest
from hifc.ingest.folder_manifest_io import (
    compute_diff,
    read_folder_manifest,
    reject_system_sources_folder,
    write_folder_manifest,
)
from hifc.ingest.persist import SourceMetadataConflictError, write_source_safely
from hifc.ingest.url_source import UnsafeUrlError, build_source_from_html, build_source_from_url
from hifc.ingest.youtube_source import build_source_from_youtube, extract_video_id

__all__ = [
    "AUTHOR_PERSPECTIVE_DEFAULT",
    "FailedFile",
    "FolderIngestError",
    "FolderIngestResult",
    "IngestError",
    "ProcessedFile",
    "SourceMetadataConflictError",
    "UnsafeUrlError",
    "YoutubeTranscriptUnavailable",
    "build_source_document",
    "build_source_from_file",
    "build_source_from_html",
    "build_source_from_paste",
    "build_source_from_url",
    "build_source_from_youtube",
    "compute_diff",
    "detect_language",
    "detect_source_type",
    "extract_video_id",
    "load_csv_sources",
    "locate_quote",
    "read_folder_manifest",
    "reject_system_sources_folder",
    "run_folder_ingest",
    "source_id_from_text",
    "split_into_chunks",
    "write_source_safely",
    "write_folder_manifest",
]
