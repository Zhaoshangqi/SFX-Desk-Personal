from __future__ import annotations

import math
import unittest

import numpy as np

from sfx_model_kit import ClapRuntime, UCSModels, resolve_model_root


class RuntimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        model_root = resolve_model_root()
        cls.runtime = ClapRuntime(model_root, providers=["CPUExecutionProvider"])
        cls.ucs_models = UCSModels(model_root, providers=["CPUExecutionProvider"])

    def test_text_embedding_and_ucs_prototypes(self) -> None:
        embedding = self.runtime.embed_text("A heavy metal door slams shut.")
        self.assertEqual(embedding.shape, (1, 512))
        self.assertAlmostEqual(float(np.linalg.norm(embedding[0])), 1.0, places=5)
        results = self.ucs_models.match_prototypes(embedding, top_k=10)[0]
        self.assertTrue(any(result["catid"].startswith("DOOR") for result in results))

    def test_audio_embedding_and_classifier(self) -> None:
        sample_rate = 48_000
        duration_seconds = 1.25
        sample_count = int(sample_rate * duration_seconds)
        timeline = np.arange(sample_count, dtype=np.float32) / sample_rate
        waveform = 0.2 * np.sin(2.0 * math.pi * 440.0 * timeline)
        embedding = self.runtime.embed_waveform(waveform, sample_rate)
        self.assertEqual(embedding.shape, (1, 512))
        self.assertAlmostEqual(float(np.linalg.norm(embedding[0])), 1.0, places=5)
        results = self.ucs_models.classify(embedding, top_k=5)[0]
        self.assertEqual(len(results), 5)
        self.assertTrue(all("catid" in result for result in results))
        onnx_logits = self.ucs_models.classifier_session.run(
            ["logits"], {"embedding": embedding}
        )[0]
        numpy_logits = self.ucs_models.classifier_logits_numpy(embedding)
        np.testing.assert_allclose(numpy_logits, onnx_logits, rtol=1e-5, atol=1e-5)

    def test_text_cache_matches_uncached_real_model_for_exact_batches(self) -> None:
        cached = ClapRuntime(resolve_model_root(), providers=["CPUExecutionProvider"], intra_op_threads=4)
        uncached = ClapRuntime(resolve_model_root(), providers=["CPUExecutionProvider"], intra_op_threads=4, text_cache_capacity=0)
        for texts in ("a heavy metal door slams shut", ["wind", "glass", "wind"], ["glass", "wind"]):
            expected = uncached.embed_text(texts)
            actual = cached.embed_text(texts)
            np.testing.assert_array_equal(actual, expected)
            actual[:] = 0
            np.testing.assert_array_equal(cached.embed_text(texts), expected)


if __name__ == "__main__":
    unittest.main()
