import pytest
from ui.projects import backup, inspect_project, location


def test_inspection_and_restore(tmp_path):
    root=tmp_path/"repo"
    root.mkdir()
    code=root/"x.py"
    code.write_text("if :")
    assert "문법 오류" in inspect_project(root)
    for bad in ("../x.py","secret.env",".git/test.py"):
        with pytest.raises(ValueError):
            location(root,bad)
    backup(root,"x.py",tmp_path,False,lambda _:True)
    code.write_text("x=3")
    backup(root,"x.py",tmp_path,True,lambda _:False)
    assert code.read_text()=="x=3"
    backup(root,"x.py",tmp_path,True,lambda _:True)
    assert code.read_text()=="if :"
    assert any(p.read_text()=="x=3" for p in (tmp_path/"backups").glob("*/*"))
