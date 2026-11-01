from wordcount import main


def test_counts_words(tmp_path, capsys):
    path = tmp_path / "notes.txt"
    path.write_text("one two\nthree\n")
    assert main([str(path)]) == 0
    assert capsys.readouterr().out.strip() == "3"
