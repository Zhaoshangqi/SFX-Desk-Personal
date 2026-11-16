from sfx_model_kit import desktop_service, native_rank_accelerated


def test_service_uses_complete_result_accelerated_fusion():
    assert desktop_service.fuse_rankings is native_rank_accelerated.fuse_rankings
