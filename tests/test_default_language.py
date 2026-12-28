"""Default content language: English on new installations, the stored value on existing ones."""
from shared import db


def test_new_installation_starts_in_english(tmp_path):
    path = str(tmp_path / "vidfind.db")
    db.init_db(path)
    assert db.get_setting("default_language", db_path=path) == "en"


def test_existing_installation_keeps_its_language(tmp_path):
    path = str(tmp_path / "vidfind.db")
    db.init_db(path)
    db.set_setting("default_language", "pt-BR", db_path=path)   # what an older installation has stored
    db.init_db(path)                                            # restart after the update
    assert db.get_setting("default_language", db_path=path) == "pt-BR"
