import pytest
from streamlit.testing.v1 import AppTest

from review_chatbot.domain.models import C, O, P, Review


@pytest.mark.parametrize(
    ('key', 'd_label'),
    [(P[0], '미흡'), (P[1], '미흡'), *((key, '개선필요') for key in C), (O, '미흡')],
)
def test_grade_label_selection_and_summary(key, d_label):
    review = Review()
    review.entries[key].body = '가상 사례의 확인된 행동을 정리했습니다.'
    app = AppTest.from_file('../../app.py', default_timeout=10)
    app.session_state['review'] = review
    app.session_state['started'] = True
    app.session_state['page'] = key
    app.run()
    assert not app.exception
    select = app.selectbox[0]
    assert select.options == ['미선택', '탁월', '우수', '양호', '보통', d_label]
    select.set_value('D').run()
    assert not app.exception
    assert app.selectbox[0].value == 'D'
    assert app.session_state['review'].entries[key].grade == 'D'
    app.radio[0].set_value('최종 검토').run()
    assert not app.exception
    assert any(key in item.value and d_label in item.value for item in app.markdown)
    assert any('등급 미선택' in item.value for item in app.markdown)
