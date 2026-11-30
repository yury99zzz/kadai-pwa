import pytest
from app.canvas.urls import assignment_url

BASE='https://nu.instructure.com'
@pytest.mark.parametrize('aid,route',[('assignment:10','assignments'),('quiz:10','quizzes'),('discussion_topic:10','discussion_topics')])
def test_user_specific_urls_are_rebuilt_from_assignment_identity(aid,route):
    assert assignment_url(BASE+'/courses/999/assignments/7/submissions/111?preview=1#x',1,aid,BASE)==f'{BASE}/courses/1/{route}/10'

@pytest.mark.parametrize('url',[None,'javascript:alert(1)','https://evil.example/courses/1/assignments/10','https://user:secret@nu.instructure.com/x','http://nu.instructure.com/x'])
def test_unsafe_urls_are_not_used_for_login_redirects(url):
    assert assignment_url(url,1,'assignment:10',BASE) is None


def test_unknown_ids_do_not_retain_another_users_submission():
    assert assignment_url(BASE+'/courses/1/assignments/10/submissions/111',1,'unknown:x',BASE) is None
