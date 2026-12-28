import asyncio
from copy import deepcopy
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api import classic_quiz as api
from app.api.deps import get_current_user
from app.canvas import classic_quizzes as classic
from app.canvas.client import CanvasClient, CanvasError, CanvasForbidden
from app.config import Settings
from app.db import get_db
from app.main import app
from app.models import User, Course, Assignment, UserCourse, QuizResultSnapshot
from app.jobs.quiz_results import run_quiz_results_job

BASE = "https://nu.instructure.com"
Q = {"id": 7, "question_type": "multiple_choice_question", "question_text": "Choose", "answers": [{"id": 10,"text":"A"},{"id":11,"text":"B"}], "correct":True}
DETAIL = {"published":True, "locked_for_user":False, "quiz_type":"assignment", "time_limit":None, "question_count":1}

@pytest.fixture
def world(db,monkeypatch):
    user=User(display_name="Test",is_admin=True)
    db.add(user); db.flush()
    db.add(Course(id=1,name="Course")); db.flush()
    db.add(Assignment(id="quiz:5",course_id=1,title="Classic",type="quiz",quiz_kind="classic"))
    db.add(UserCourse(user_id=user.id,course_id=1)); db.commit()
    class Client:
        base_url=BASE
        sub=None
        rows=[deepcopy(Q)]
        detail=deepcopy(DETAIL)
        calls=[]
        fail=False
        def __init__(self,*args,**kwargs): pass
        async def __aenter__(self): return self
        async def __aexit__(self,*args): pass
        async def fetch_quiz_detail(self,*args): return self.detail
        async def fetch_classic_quiz_submission(self,*args): return deepcopy(self.sub)
        async def _get(self,path):
            self.calls.append(("GET",path))
            return httpx.Response(200,json={"quiz_submission_questions":self.rows})
        async def _request(self,method,path,**kwargs):
            self.calls.append((method,path,kwargs))
            if path.endswith('/submissions'):
                Client.sub={"id":8,"attempt":1,"workflow_state":"untaken","validation_token":"SECRET"}
            elif path.endswith('/complete'):
                if self.fail: raise CanvasError("failed SECRET")
                Client.sub['workflow_state']='complete'
            return httpx.Response(200,json={"quiz_submissions":[self.sub]})
    monkeypatch.setattr(api,'get_settings',lambda:Settings(canvas_base_url=BASE,canvas_token="PRIVATE",quiz_in_app_enabled=True))
    monkeypatch.setattr(api,'_client_factory',lambda _:Client)
    monkeypatch.setattr(api,'_own_token',lambda *args:("PRIVATE",None))
    api.limiter.reset()
    app.dependency_overrides[get_db]=lambda:db
    app.dependency_overrides[get_current_user]=lambda:user
    try: yield TestClient(app),Client,user
    finally: app.dependency_overrides.clear()

def test_start_answer_complete_and_no_secret_in_response(world):
    c,w,_=world
    r=c.get('/api/assignments/quiz:5/classic-session')
    assert r.json()['submission'] is None and not w.calls
    started=c.post('/api/assignments/quiz:5/classic-start').json()
    assert 'SECRET' not in json.dumps(started)
    assert c.get('/api/assignments/quiz:5/classic-session').json()['submission']['id']==8
    result=c.post('/api/assignments/quiz:5/classic-submit',json={"submission_id":8,"attempt":1,"fingerprint":started['fingerprint'],"answers":[{"id":7,"answer":11}]})
    assert result.status_code==200 and result.json()['submission']['workflow_state']=='complete'
    assert 'SECRET' not in result.text
    assert w.calls[-2][2]['json']['quiz_questions']==[{"id":7,"answer":11}]
    assert w.calls[-1][1].endswith('/complete')

@pytest.mark.parametrize('change',["question","attempt","choice","count","unsupported"])
def test_mismatch_stops_before_any_answer_or_complete(world,change):
    c,w,_=world
    started=c.post('/api/assignments/quiz:5/classic-start').json()
    body={"submission_id":8,"attempt":1,"fingerprint":started['fingerprint'],"answers":[{"id":7,"answer":11}]}
    if change=='question': w.rows[0]['question_text']='Different'
    if change=='attempt': body['attempt']=2
    if change=='choice': body['answers'][0]['answer']=999
    if change=='count': w.detail['question_count']=2
    if change=='unsupported': w.rows[0]['question_type']='file_upload_question'
    before=len(w.calls)
    assert c.post('/api/assignments/quiz:5/classic-submit',json=body).status_code in (409,502)
    assert not any(x[0]=='POST' for x in w.calls[before:])

def test_access_restrictions_and_feature_flag(world,db,monkeypatch):
    c,w,u=world
    db.delete(db.get(UserCourse,(u.id,1)));db.commit()
    assert c.post('/api/assignments/quiz:5/classic-start').status_code==404
    assert not w.calls

@pytest.mark.parametrize('setting',['time_limit','access_code','ip_filter','one_question_at_a_time','require_lockdown_browser'])
def test_restricted_settings_do_not_start(world,setting):
    c,w,_=world
    w.detail[setting]=1
    assert c.post('/api/assignments/quiz:5/classic-start').status_code==409
    assert not w.calls

def test_complete_failure_is_not_success(world):
    c,w,_=world
    started=c.post('/api/assignments/quiz:5/classic-start').json();w.fail=True
    r=c.post('/api/assignments/quiz:5/classic-submit',json={"submission_id":8,"attempt":1,"fingerprint":started['fingerprint'],"answers":[{"id":7,"answer":11}]})
    assert r.status_code==502 and 'SECRET' not in r.text
    assert w.sub['workflow_state']=='untaken'

def test_result_extraction_requires_public_correct_markers():
    html='<div class="question correct" id="question_7"><div class="answer wrong_answer"><div class="answer_text">A</div></div><div class="answer correct_answer"><div class="answer_text">B</div></div></div>'
    r=classic.extract_result([Q],html)
    assert r['all_correct'] and r['answers'][0]['verified']
    assert r['answers'][0]['lines']==[{"label":"","answers":["B"]}]
    assert 'A' not in json.dumps(r['answers'][0]['lines'])
    assert classic.extract_result([Q],html.replace('correct_answer','unspecified_answer'))['answers']==[]
    assert not classic.extract_result([Q,{**Q,'id':9}],html)['all_correct']
    assert not classic.extract_result([{**Q,'correct':False}],html)['all_correct']

@pytest.mark.parametrize('kind,value,expected',[
 ('multiple_choice_question','11',11),('true_false_question','10',10),('multiple_answers_question',['10','11'],[10,11]),
 ('numerical_question','87.50','87.50'),('short_answer_question','<p>text</p>','text'),('essay_question','<p>text</p>','<p>text</p>')])
def test_answer_formats(kind,value,expected):
    assert classic.validate_answers([{**Q,'question_type':kind}],[{'id':7,'answer':value}])[0]['answer']==expected

def test_questions_pagination_rejects_cross_host():
    async def run():
        async def handler(req): return httpx.Response(200,json={'quiz_submission_questions':[Q]},headers={'Link':'<https://evil.example/x>; rel="next"'})
        async with CanvasClient(BASE,'secret',client=httpx.AsyncClient(transport=httpx.MockTransport(handler))) as c:
            with pytest.raises(CanvasError): await classic.questions(c,8)
    asyncio.run(run())

def test_classic_monitor_is_read_only(world,db,session_factory,monkeypatch):
    _,w,user=world
    user.quiz_data_consent = True
    user.quiz_consent_version = 1
    user.quiz_consent_at = user.created_at
    db.commit()
    async def read(client,cid,aid):
        assert cid==1 and aid=='quiz:5'
        return classic.extract_result([Q],'<div class="question correct" id="question_7"><div class="answer correct_answer"><div class="answer_text">B</div></div></div>')
    monkeypatch.setattr('app.jobs.quiz_results.read_classic_result',read)
    settings=Settings(canvas_base_url=BASE,canvas_token='PRIVATE',quiz_sharing_enabled=True)
    asyncio.run(run_quiz_results_job(session_factory,settings=settings,client_factory=w))
    assert db.get(QuizResultSnapshot,(user.id,'quiz:5')).all_correct
    assert not w.calls


def test_blank_question_normalization_and_validation():
    q={**Q,'question_type':'multiple_dropdowns_question','question_text':'Choose [x] then [y]',
       'answers':[{'id':10,'text':'A','blank_id':'x'},{'id':11,'text':'B','blank_id':'y'}]}
    si=classic.normalize(q,0)
    assert 'blank_x' in si['item']['item_body']
    assert si['item']['interaction_data']['blanks'][1]['choices'][0]['id']=='11'
    assert classic.validate_answers([q],[{'id':7,'answer':{'x':'10','y':'11'}}])[0]['answer']=={'x':10,'y':11}
    with pytest.raises(CanvasError): classic.validate_answers([q],[{'id':7,'answer':{'x':'11'}}])
    with pytest.raises(CanvasError): classic.validate_answers([q],[{'id':7,'answer':{'z':'10'}}])


def test_result_reader_never_starts_and_checks_result_url():
    class C:
        base_url=BASE
        reads=[]
        async def fetch_quiz_detail(self,*a): return DETAIL
        async def fetch_classic_quiz_submission(self,*a): return {'id':8,'workflow_state':'complete','finished_at':'2026-12-01T01:00:00Z','result_url':BASE+'/courses/1/quizzes/5/history?quiz_submission_id=8'}
        async def _get(self,path): self.reads.append(path); return httpx.Response(200,json={'quiz_submission_questions':[Q]})
        async def create_session_url(self,url): self.reads.append('auth');return BASE+'/login/session_token?token=secret'
        async def fetch_launch_page(self,url): self.reads.append('html');return '<div class="question correct" id="question_7"><div class="answer correct_answer"><div class="answer_text">B</div></div></div>'
    c=C();result=asyncio.run(classic.read_result(c,1,'quiz:5'))
    assert result['all_correct'] and c.reads[-2:]==['auth','html']
    assert result['submitted_at']=='2026-12-01T01:00:00Z'
    assert 'secret' not in json.dumps(result)


def test_question_visibility_restriction_does_not_stop_member_monitor():
    class C:
        base_url = BASE
        async def fetch_quiz_detail(self, *args): return DETAIL
        async def fetch_classic_quiz_submission(self, *args):
            return {'id': 8, 'workflow_state': 'complete'}
        async def _get(self, path):
            raise CanvasForbidden('Cannot view questions due to quiz settings')
        async def create_session_url(self, url):
            raise AssertionError('Restricted results must not be opened')
    result = asyncio.run(classic.read_result(C(), 1, 'quiz:5'))
    assert (result['status'], result['monitor_reason']) == ('restricted', 'results_hidden')
    assert result['responses'] == []   # 提出履歴を読めない（または assignment_id がない）時は回答なし


def test_history_answers_are_read_even_when_results_and_questions_are_hidden():
    class C:
        base_url = BASE
        async def fetch_quiz_detail(self, *args): return {**DETAIL, 'assignment_id': 77, 'points_possible': 10}
        async def fetch_classic_quiz_submission(self, *args):
            return {'id': 8, 'workflow_state': 'complete', 'kept_score': 7}
        async def fetch_submission_data(self, cid, aid):
            assert aid == 77
            return [{'question_id': 1, 'text': 'apple', 'correct': True, 'points': 1.0}]
        async def _get(self, path):
            raise CanvasForbidden('401')
        async def create_session_url(self, url):
            raise AssertionError('Restricted results must not be opened')
    result = asyncio.run(classic.read_result(C(), 1, 'quiz:5'))
    assert result['status'] == 'restricted' and (result['score'], result['points_possible']) == (7, 10)
    assert [(r['id'], r['values'], r['correct']) for r in result['responses']] == [('1', ['apple'], True)]


def test_feature_disabled_blocks_start_and_submit(world,monkeypatch):
    c,w,_=world
    monkeypatch.setattr(api,'get_settings',lambda:Settings(canvas_base_url=BASE,canvas_token='PRIVATE',quiz_in_app_enabled=False))
    assert c.post('/api/assignments/quiz:5/classic-start').status_code==404
    assert c.post('/api/assignments/quiz:5/classic-submit',json={'submission_id':8,'attempt':1,'fingerprint':'f','answers':[]}).status_code==404
    assert not w.calls


def test_resume_reuses_attempt_without_start_post_and_hides_answer_weights(world):
    c,w,_=world
    w.sub={'id':8,'attempt':1,'workflow_state':'untaken','validation_token':'SECRET'}
    w.rows[0]['answers'][0]['weight']=0
    w.rows[0]['answers'][1]['weight']=100
    w.rows[0]['answer']=11
    response=c.post('/api/assignments/quiz:5/classic-start')
    assert response.status_code==200 and response.json()['responses']=={'0':'11'}
    assert all(call[0]=='GET' for call in w.calls)
    assert 'weight' not in response.text and 'SECRET' not in response.text


def test_null_ip_filter_allows_classic_in_app_but_missing_filter_is_unknown(monkeypatch):
    from app.canvas.new_quizzes import normalize_classic
    from app.api import quiz
    monkeypatch.setattr(quiz,'get_settings',lambda:Settings(quiz_in_app_enabled=True))
    user=User(display_name='Test',is_admin=True)
    detail={**DETAIL,'ip_filter':None,'has_access_code':False,'one_question_at_a_time':False}
    info=normalize_classic(detail,None)
    assert info['ip_restricted'] is False
    assert quiz._with_in_app(info,user).in_app is True
    detail.pop('ip_filter')
    assert quiz._with_in_app(normalize_classic(detail,None),user).in_app is False
    detail['has_access_code']=True
    assert classic.supported(detail) is False


def test_real_classic_rendered_blank_ids_are_mapped_by_digest_not_answer_order():
    q={**Q,'question_type':'fill_in_multiple_blanks_question',
       'question_text':'<p><input name="question_7_245bc927f014bea9c6fc830b7fdaf6e9" value="{{old}}"> runs <input name="question_7_668a3aa58c4c0036e6f3be31bca6aa5b"></p>',
       'answers':None,'answer':{'bracket2':None,'bracket1':'The'}}
    si=classic.normalize(q,0)
    assert [b['id'] for b in si['item']['interaction_data']['blanks']]==['bracket1','bracket2']
    assert 'blank_bracket1' in si['item']['item_body'] and '<input' not in si['item']['item_body']
    assert classic.response_value(q)==[{'id':'bracket2','value':None,'type':'Text'},{'id':'bracket1','value':'The','type':'Text'}]
    assert classic.validate_answers([q],[{'id':7,'answer':{'bracket1':'The','bracket2':'faster'}}])[0]['answer']['bracket2']=='faster'
    q['answer']={}
    assert classic.normalize(q,0)['item']['interaction_type']['slug']=='unsupported'
    with pytest.raises(CanvasError):classic.validate_answers([q],[{'id':7,'answer':{}}])


def test_text_only_rows_are_preserved_but_not_counted_as_questions(world):
    c,w,_=world
    w.rows.insert(0,{'id':6,'question_type':'text_only_question','question_text':'Instructions'})
    started=c.post('/api/assignments/quiz:5/classic-start').json()
    assert len(started['items'])==2 and started['items'][1]['question_number']==1
    assert classic.question_count(w.rows)==1
    response=c.post('/api/assignments/quiz:5/classic-submit',json={'submission_id':8,'attempt':1,'fingerprint':started['fingerprint'],'answers':[{'id':7,'answer':11}]})
    assert response.status_code==200


def test_explanation_only_result_never_counts_as_all_correct():
    rows=[{'id':6,'question_type':'text_only_question','question_text':'Instructions'}]
    assert not classic.extract_result(rows,'')['all_correct']


def test_unresolved_rendered_blanks_block_submission_before_writes(world):
    c,w,_=world
    w.rows=[{**Q,'question_type':'fill_in_multiple_blanks_question','answers':None,'answer':{'bracket1':None},
       'question_text':'<input name="question_7_00000000000000000000000000000000">'}]
    started=c.post('/api/assignments/quiz:5/classic-start').json()
    assert started['items'][0]['item']['interaction_type']['slug']=='unsupported'
    before=len(w.calls)
    r=c.post('/api/assignments/quiz:5/classic-submit',json={'submission_id':8,'attempt':1,'fingerprint':started['fingerprint'],'answers':[{'id':7,'answer':{'bracket1':'x'}}]})
    assert r.status_code==502 and not any(call[0]=='POST' for call in w.calls[before:])


@pytest.mark.parametrize("quiz_type", ["survey", "graded_survey"])
def test_survey_is_excluded_without_submission_or_question_reads(quiz_type):
    class C:
        async def fetch_quiz_detail(self, *args): return {"quiz_type": quiz_type}
        async def fetch_classic_quiz_submission(self, *args): raise AssertionError("No submission read for survey")
    assert asyncio.run(classic.read_result(C(), 1, "quiz:5")) == {"status": "excluded", "monitor_reason": "survey"}


@pytest.mark.parametrize("types", [["essay"], ["file_upload_question", "text_only_question"]])
def test_explicit_subjective_types_are_excluded_without_submission_reads(types):
    class C:
        async def fetch_quiz_detail(self, *args): return {"quiz_type": "assignment", "question_types": types}
        async def fetch_classic_quiz_submission(self, *args): raise AssertionError("No submission read for subjective quiz")
    assert asyncio.run(classic.read_result(C(), 1, "quiz:5"))["monitor_reason"] == "subjective_only"


def test_empty_correct_answer_does_not_imply_permanent_exclusion():
    result = classic.extract_result([Q], '<div class="question" id="question_7"></div>')
    assert result["status"] == "no_answers" and result["monitor_reason"] == "no_visible_answers"


def _numeric(world, answer=None):
    c, w, _ = world
    w.rows = [{'id': 6, 'question_type': 'text_only_question', 'question_text': '説明'},
              {**Q, 'question_type': 'numerical_question', 'answers': None, 'answer': answer},
              {**Q, 'id': 9}]
    w.detail['question_count'] = 2
    fp = c.post('/api/assignments/quiz:5/classic-start').json()['fingerprint']

    def send(value):
        w.calls.clear()
        r = c.post('/api/assignments/quiz:5/classic-submit', json={'submission_id': 8, 'attempt': 1, 'fingerprint': fp,
            'answers': [{'id': 7, 'answer': value}, {'id': 9, 'answer': 11}]})
        posts = [x for x in w.calls if x[0] == 'POST']
        return r, posts
    return send


@pytest.mark.parametrize('value,sent', [('1,000', '1000'), (' 12 ', '12'), ('１２．５', '12.5'), ('−3', '-3'), ('1,234,567.5', '1234567.5')])
def test_number_written_loosely_is_cleaned(world, value, sent):
    r, posts = _numeric(world)(value)
    assert r.status_code == 200
    assert posts[0][2]['json']['quiz_questions'][0] == {'id': 7, 'answer': sent}


def test_cleared_number_is_sent_as_unanswered(world):
    r, posts = _numeric(world)('')
    assert r.status_code == 200
    assert [a['id'] for a in posts[0][2]['json']['quiz_questions']] == [9]


@pytest.mark.parametrize('value', ['1/2', 'abc', '1,00', '1,5'])
def test_bad_number_says_which_question_and_writes_nothing(world, value):
    r, posts = _numeric(world)(value)
    assert r.status_code == 400 and '問1に数値を入力してください' in r.json()['detail'] and '提出していません' in r.json()['detail']
    assert not posts


def test_clearing_a_number_saved_in_canvas_stops_instead_of_submitting_the_old_value(world):
    r, posts = _numeric(world, answer=5.0)('')
    assert r.status_code == 400 and '保存済み' in r.json()['detail'] and not posts


def test_short_answer_from_canvas_has_the_same_shape_as_the_draft():
    q = {**Q, 'question_type': 'short_answer_question', 'answers': None}
    assert classic.response_value({**q, 'answer': 'x<y & z'}) == '<p>x&lt;y &amp; z</p>'
    assert classic.response_value({**q, 'answer': ''}) == '' and classic.response_value({**q, 'answer': None}) is None
    assert classic.validate_answers([q], [{'id': 7, 'answer': '<p>x&lt;y &amp; z</p>'}])[0]['answer'] == 'x<y & z'


def test_start_and_submit_forget_the_remembered_attempts(world):
    from app.api import quiz
    c, _, user = world
    key = (user.id, 'quiz:5')
    quiz._info_cache[key] = (float('inf'), {})
    fp = c.post('/api/assignments/quiz:5/classic-start').json()['fingerprint']
    assert key not in quiz._info_cache
    quiz._info_cache[key] = (float('inf'), {})
    c.post('/api/assignments/quiz:5/classic-submit', json={'submission_id': 8, 'attempt': 1, 'fingerprint': fp, 'answers': [{'id': 7, 'answer': 11}]})
    assert key not in quiz._info_cache
