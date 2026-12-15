"""`python -m engine.predict train|report`: friendly messages and exit codes."""

import pytest
from sqlalchemy.exc import OperationalError

from engine.predict import __main__ as cli
from engine.predict.artifact import MODEL_PATH_ENV, load_artifact
from engine.predict.train import NotEnoughData, train_from_rows
from tests.test_predict_train import noise_rows


class FakeSession:
    def __enter__(self):
        return object()

    def __exit__(self, *exc):
        return False


@pytest.fixture
def model_path(tmp_path, monkeypatch):
    path = tmp_path / "models" / "win_model.json"
    monkeypatch.setenv(MODEL_PATH_ENV, str(path))
    return path


@pytest.fixture
def fake_database(monkeypatch):
    monkeypatch.setattr(cli, "get_session_factory", lambda: FakeSession)


class TestReport:
    def test_no_model_yet_gives_a_friendly_message(self, model_path, capsys):
        assert cli.main(["report"]) == 1
        out = capsys.readouterr().out
        assert "No model yet" in out
        assert "python -m engine.predict train" in out

    def test_report_prints_the_saved_evaluation(self, model_path, capsys):
        train_from_rows(noise_rows(300, seed=20), min_matches=100).save()
        assert cli.main(["report"]) == 0
        out = capsys.readouterr().out
        assert "evaluation on held-out games" in out
        assert "Accuracy on test games" in out

    def test_an_unreadable_model_file_is_reported_not_a_traceback(self, model_path, capsys):
        model_path.parent.mkdir(parents=True)
        model_path.write_text("garbage", encoding="utf-8")
        assert cli.main(["report"]) == 1
        assert "could not be read" in capsys.readouterr().out


class TestTrain:
    def test_trains_prints_the_evaluation_and_saves_the_model(
        self, model_path, fake_database, monkeypatch, capsys
    ):
        seen = {}

        def fake_train(session, *, min_matches):
            seen["min_matches"] = min_matches
            return train_from_rows(noise_rows(300, seed=21), min_matches=100)

        monkeypatch.setattr(cli, "train", fake_train)
        assert cli.main(["train", "--min-matches", "123"]) == 0
        out = capsys.readouterr().out
        assert seen["min_matches"] == 123
        assert "Accuracy on test games" in out
        assert f"Model saved to {model_path}" in out
        assert load_artifact(model_path) is not None

    def test_too_few_matches_explains_and_saves_nothing(
        self, model_path, fake_database, monkeypatch, capsys
    ):
        def too_few(session, *, min_matches):
            raise NotEnoughData("Need at least 500 matches to train, have 12; keep crawling.")

        monkeypatch.setattr(cli, "train", too_few)
        assert cli.main(["train"]) == 1
        out = capsys.readouterr().out
        assert "keep crawling" in out
        assert not model_path.exists()

    def test_unreachable_database_is_a_one_line_message(
        self, model_path, fake_database, monkeypatch, capsys
    ):
        def down(session, *, min_matches):
            raise OperationalError("SELECT 1", {}, Exception("refused"))

        monkeypatch.setattr(cli, "train", down)
        assert cli.main(["train"]) == 1
        out = capsys.readouterr().out
        assert "database" in out.lower()
        assert "Traceback" not in out
