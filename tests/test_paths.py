from meeting_scribe import paths


def test_models_dir_env_override(tmp_path, monkeypatch):
    monkeypatch.setenv("MEETINGSCRIBE_MODELS_DIR", str(tmp_path))
    assert paths.models_dir() == tmp_path


def test_models_dir_dev_mode_points_to_repo(monkeypatch):
    monkeypatch.delenv("MEETINGSCRIBE_MODELS_DIR", raising=False)
    assert paths.models_dir() == paths.app_dir() / "models"


def test_models_dir_frozen_uses_exe_folder(tmp_path, monkeypatch):
    monkeypatch.delenv("MEETINGSCRIBE_MODELS_DIR", raising=False)
    (tmp_path / "models").mkdir()
    monkeypatch.setattr(paths.sys, "frozen", True, raising=False)
    monkeypatch.setattr(paths.sys, "executable", str(tmp_path / "MeetingScribe.exe"))
    assert paths.models_dir() == tmp_path / "models"


def test_user_data_dir_uses_localappdata(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert paths.user_data_dir() == tmp_path / "MeetingScribe"
    assert paths.crash_log_path().parent == tmp_path / "MeetingScribe"
