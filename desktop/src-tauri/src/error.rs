#[derive(Debug, Clone, serde::Serialize)]
#[serde(rename_all = "camelCase")]
pub struct PublicError {
    pub code: &'static str,
    pub message: String,
    pub retryable: bool,
}

impl PublicError {
    pub fn worker(code: &str, message: impl Into<String>) -> Self {
        Self {
            code: match code {
                "RequestCancelled" => "request_cancelled",
                "SearchSnapshotUnavailable" => "search_snapshot_unavailable",
                "HistoryQueueFull" => "history_queue_full",
                "HistoryUnavailable" => "history_unavailable",
                "HistoryClosed" => "history_closed",
                _ => "operation_failed",
            },
            message: message.into(),
            retryable: matches!(code, "HistoryQueueFull" | "HistoryUnavailable"),
        }
    }

    pub fn operation(message: impl Into<String>) -> Self {
        Self {
            code: "operation_failed",
            message: message.into(),
            retryable: false,
        }
    }

    pub fn database(error: rusqlite::Error) -> Self {
        Self {
            code: "database_unavailable",
            message: error.to_string(),
            retryable: true,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn history_acceptance_failures_keep_distinct_wire_codes() {
        for (wire, public, retryable) in [
            ("HistoryQueueFull", "history_queue_full", true),
            ("HistoryUnavailable", "history_unavailable", true),
            ("HistoryClosed", "history_closed", false),
        ] {
            let error = PublicError::worker(wire, "history diagnostic");
            assert_eq!(error.code, public);
            assert_eq!(error.retryable, retryable);
        }
        assert_eq!(
            PublicError::worker("ValueError", "HistoryQueueFull").code,
            "operation_failed"
        );
    }

    #[test]
    fn worker_cancellation_maps_by_wire_code_not_message() {
        let cancelled = PublicError::worker("RequestCancelled", "arbitrary localized message");
        assert_eq!(
            serde_json::to_value(cancelled).unwrap(),
            serde_json::json!({
                "code":"request_cancelled", "message":"arbitrary localized message", "retryable":false
            })
        );
        for code in ["ValueError", "RequestCancelledExtra", "request_cancelled"] {
            assert_eq!(
                PublicError::worker(code, "RequestCancelled").code,
                "operation_failed"
            );
        }
    }
}

impl From<crate::library::LibraryError> for PublicError {
    fn from(error: crate::library::LibraryError) -> Self {
        Self {
            code: "library_operation_failed",
            message: error.to_string(),
            retryable: false,
        }
    }
}
