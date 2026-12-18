from app.core.config import PROJECT_ROOT, Settings


def test_relative_sqlite_path_is_resolved_against_project_root():
    s = Settings(database_url="sqlite:///./data/app.db", _env_file=None)
    assert s.database_url == f"sqlite:///{(PROJECT_ROOT / 'data' / 'app.db').resolve()}"


def test_absolute_sqlite_and_memory_urls_are_untouched():
    assert Settings(database_url="sqlite:////tmp/x.db", _env_file=None).database_url == "sqlite:////tmp/x.db"
    assert Settings(database_url="sqlite:///:memory:", _env_file=None).database_url == "sqlite:///:memory:"


def test_models_come_from_configuration(monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "some-other-llm:1b")
    monkeypatch.setenv("EMBEDDING_MODEL", "some-embedder:1")
    s = Settings(_env_file=None)
    assert s.llm_model == "some-other-llm:1b"
    assert s.embedding_model == "some-embedder:1"


def test_defaults_match_spec():
    s = Settings(_env_file=None)
    assert s.max_concurrent_llm_jobs == 1
    assert s.max_upload_size_mb == 50
    assert s.qdrant_collection == "nis2_knowledge_base"
