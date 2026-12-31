"""
The heavy analysis libraries (scikit-learn, PyMuPDF, python-docx) are
imported lazily at their call sites so that signing in never pays for
them. On its own that only moved the ~2 s cost onto the first resume
upload - the one request a user watches a progress indicator through.

app.main preloads them on a background thread at boot instead. These
tests pin the two properties that keep that true: the preload really
imports what the call sites import, and it is started exactly once per
process however many times the lifespan runs.
"""
import sys

from app import main


#: Exactly the modules the lazy call sites import. If a call site starts
#: importing something else heavy, add it here and to the preload, or the
#: cost quietly returns to the upload request.
PRELOADED = (
    "sklearn.feature_extraction.text",
    "sklearn.metrics.pairwise",
    "fitz",
    "docx",
)


def test_preload_imports_what_the_call_sites_import():
    main._preload_analysis_libraries()
    missing = [name for name in PRELOADED if name not in sys.modules]
    assert missing == [], f"preload left these out of sys.modules: {missing}"


def test_preload_survives_a_broken_import(monkeypatch, caplog):
    """A failed preload must never stop the server from serving."""
    import builtins

    real_import = builtins.__import__

    def boom(name, *args, **kwargs):
        if name.startswith("sklearn"):
            raise ImportError("simulated missing dependency")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", boom)

    with caplog.at_level("WARNING", logger="careerlens"):
        # Must return rather than raise - the call sites still import
        # these themselves and will fail there if truly absent.
        main._preload_analysis_libraries()

    # Assert the failure path really ran, so this test cannot pass just
    # because the monkeypatch missed.
    assert any("preload failed" in r.message for r in caplog.records), (
        "the simulated ImportError never reached the handler - "
        "this test would pass without exercising anything"
    )


def test_preload_thread_is_started_only_once(monkeypatch):
    """Every TestClient fixture runs the lifespan; threads must not stack."""
    started: list[str] = []

    class FakeThread:
        def __init__(self, *, target, name, daemon):
            self.name = name

        def start(self):
            started.append(self.name)

    monkeypatch.setattr(main.threading, "Thread", FakeThread)
    monkeypatch.setattr(main, "_preload_started", False)

    main._start_preload_once()
    main._start_preload_once()
    main._start_preload_once()

    assert started == ["analysis-preload"]
