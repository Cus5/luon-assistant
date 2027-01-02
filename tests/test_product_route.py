from unittest.mock import Mock
from types import SimpleNamespace
import pytest
from ui.session import Session, shopping


@pytest.mark.parametrize("product", ["침대","노트북","가열식 가습기","운동화"])
def test_generic_comparison(monkeypatch, product):
    s = Session.__new__(Session)
    s.desk = Mock()
    s.desk.stop.is_set.return_value = False
    s.stop = Mock()
    s.stop.is_set.return_value = False
    s.mic = s.offline_launch = s.local = False
    s._silent_confirm = Mock(return_value=True)
    result = SimpleNamespace(items=[1,2])
    gather, post = Mock(return_value=result), Mock()
    monkeypatch.setattr(shopping, "naver_keys", lambda: True)
    monkeypatch.setattr(shopping, "gather", gather)
    monkeypatch.setattr(shopping.BOARD, "post", post)
    s._ask("상품 비교 200000 "+product)
    assert gather.call_args.kwargs == dict(search=product,max_price=200000)
    post.assert_called_once_with("show", result)
    s.desk.command.assert_not_called()
    s._silent_confirm.return_value = False
    s._ask("쇼핑 검색 "+product)
    assert gather.call_count == 1
    s._silent_confirm.return_value = True
    monkeypatch.setattr(shopping, "naver_keys", lambda: None)
    s._ask = Mock()
    s._compare_products("쇼핑 검색 "+product)
    assert product in s._ask.call_args.args[0]
    assert "사진 비교표" in s._ask.call_args.args[0]
