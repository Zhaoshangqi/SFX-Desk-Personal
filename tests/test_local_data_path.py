from sfx_model_kit.local_data_path import local_data_path


def test_selected_local_drives_include_system_drive():
    for path in [r"C:\Users\test\SFX\data", r"D:\SFX\data", r"F:\SFX\data", r"\\?\C:\SFX\data"]:
        assert local_data_path(path, windows=True)


def test_network_relative_and_device_paths_are_rejected():
    for path in [r"\\server\share\data", r"\\?\UNC\server\share\data", r"\\.\C:\data", "relative", r"C:relative", r"C:\data\..\other"]:
        assert not local_data_path(path, windows=True)
