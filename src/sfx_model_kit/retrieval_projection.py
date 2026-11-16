"""Opt-in imported-metadata projection; neither a search policy nor native scoring."""

import json


PROJECTION_POLICY = "soundseeker-eleven-fields-diagnostic-v1"
RETRIEVAL_FIELDS = (
    "file_name", "sm_keywords", "sm_category", "sm_subcategory",
    "derived_ucs_category", "derived_ucs_subcategory", "cls_ucs_catshort",
    "search_text", "sm_designer", "sm_recordist", "sm_description",
)
FTS_TOKENIZER = "unicode61 remove_diacritics 2"


def project_imported_retrieval(metadata_json: str, *, source_id: str) -> tuple[str, ...]:
    """Require preserved source identity and every field; coalesce SQL NULL only.

    No path, generic-catalog fallback, tokenization, eligibility, or ranking is
    introduced. Incomplete/non-imported metadata must be handled by the caller.
    """
    if not isinstance(source_id, str) or not source_id:
        raise ValueError("A nonempty imported source_id is required")
    if not isinstance(metadata_json, str):
        raise ValueError("Preserved metadata_json must be text")
    try:
        metadata = json.loads(metadata_json)
    except (ValueError, RecursionError) as error:
        raise ValueError("Preserved metadata_json is invalid") from error
    if not isinstance(metadata, dict) or metadata.get("id") != source_id:
        raise ValueError("Preserved metadata source identity does not match source_id")
    values = []
    for field in RETRIEVAL_FIELDS:
        if field not in metadata:
            raise ValueError(f"Missing preserved retrieval field: {field}")
        value = metadata[field]
        if value is not None and not isinstance(value, str):
            raise ValueError(f"Preserved retrieval field must be text or null: {field}")
        values.append("" if value is None else value)
    return tuple(values)
