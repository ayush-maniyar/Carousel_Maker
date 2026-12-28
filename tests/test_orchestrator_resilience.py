import unittest
from unittest.mock import Mock, patch

import orchestrator


class ContextWindowTests(unittest.TestCase):
    def setUp(self):
        orchestrator._CONTEXT_WINDOW_CACHE.clear()

    @patch("orchestrator.requests.get")
    def test_reads_context_window_from_openrouter(self, mock_get):
        response = Mock()
        response.json.return_value = {"data": {"context_length": 262144}}
        response.raise_for_status.return_value = None
        mock_get.return_value = response

        self.assertEqual(
            orchestrator._get_context_window_size("nvidia/example-model"),
            262144,
        )
        mock_get.assert_called_once()

    @patch("orchestrator.requests.get", side_effect=orchestrator.requests.Timeout)
    def test_metadata_failure_does_not_break_model_creation(self, _mock_get):
        self.assertIsNone(
            orchestrator._get_context_window_size("provider/example-model")
        )

    def test_retryable_provider_status_codes(self):
        error = Exception("temporary provider failure")
        error.status_code = 429
        self.assertTrue(orchestrator._is_retryable_provider_error(error))

    def test_non_retryable_errors_are_not_retried(self):
        error = Exception("model not found")
        error.status_code = 404
        self.assertFalse(orchestrator._is_retryable_provider_error(error))

    @patch("orchestrator.time.sleep")
    @patch("orchestrator._create_llm", return_value=object())
    @patch("orchestrator._run_carousel_crew")
    def test_transient_error_is_retried(self, mock_crew, _mock_llm, mock_sleep):
        mock_crew.side_effect = [
            Exception("rate_limited"),
            "success",
        ]

        result = orchestrator._run_with_provider_retries(
            "provider/model", "transcript", "audience", 5, "modern"
        )

        self.assertEqual(result, "success")
        self.assertEqual(mock_crew.call_count, 2)
        mock_sleep.assert_called_once_with(1)


if __name__ == "__main__":
    unittest.main()
