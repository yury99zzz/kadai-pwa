"""Classic quiz taking routes. Mutations require explicit user actions; monitoring never calls them."""
import hashlib
import json
from contextlib import asynccontextmanager

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .deps import get_current_user
from .quiz import _own_assignment, _no_token, forget_info, in_app_allowed
from .submit import _own_token, _client_factory
from ..canvas import classic_quizzes as classic
from ..canvas.client import CanvasError
from ..config import get_settings
from ..db import get_db
from ..locks import loop_lock
from ..models import User
from ..quiz_answers import identity
from ..security import RateLimiter

router = APIRouter(prefix="/api/assignments", tags=["classic-quiz"])
limiter = RateLimiter(max_calls=20)

class Answer(BaseModel):
    id: int = Field(gt=0)
    answer: str | int | list[int] | dict[str, str | int]

class Submit(BaseModel):
    submission_id: int = Field(gt=0)
    attempt: int = Field(gt=0)
    fingerprint: str
    answers: list[Answer] = Field(max_length=1000)

def fingerprint(rows):
    data = [identity(normalized["item"], normalized) for pos,q in enumerate(rows) for normalized in [classic.normalize(q,pos)]]
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()

def output(sub, rows):
    items, number = [], 0
    for pos, q in enumerate(rows):
        si = classic.normalize(q, pos)
        if q.get("question_type") != "text_only_question": number += 1
        si["question_number"] = number
        items.append(si)
    return {"submission": {k: sub.get(k) for k in ("id", "attempt", "workflow_state", "score", "quiz_points_possible", "end_at")},
        "items": items,
        "responses": {str(pos): classic.response_value(q) for pos,q in enumerate(rows) if classic.response_value(q) is not None},
        "fingerprint": fingerprint(rows)}

@asynccontextmanager
async def connection(aid, request, response, db, user, *, writing=False):
    response.headers["Cache-Control"] = "no-store"
    settings = get_settings()
    a = _own_assignment(db,user,aid)
    if a.quiz_kind != "classic": raise HTTPException(404, "クラシッククイズではありません")
    if writing and not in_app_allowed(settings,user): raise HTTPException(404, "アプリ内受験は無効です")
    limiter.check(f"user:{user.id}")
    token, _ = _own_token(db,user,settings)
    if token is None: raise _no_token()
    try:
        async with _client_factory(request)(settings.canvas_base_url_clean,token,priority=True) as client:
            qid = await classic.quiz_id(client,a.course_id,aid)
            detail = await client.fetch_quiz_detail(a.course_id,qid)
            if writing and not classic.supported(detail): raise HTTPException(409,"この設定の小テストはCanvasで受けてください")
            yield client, a.course_id, qid, detail
    except classic.InvalidAnswer as e:
        # 入力の直し方が分かるように、理由をそのまま出す（Canvasへの書き込みはまだしていない）
        raise HTTPException(400, f"{e}。提出していません。") from None
    except CanvasError:
        raise HTTPException(502,"Canvasの処理を確認できませんでした。回答を保持し、Canvasで受験・提出状況を確認してください") from None

@router.get("/{aid}/classic-session")
async def state(aid: str, request: Request, response: Response, db: Session=Depends(get_db), user: User=Depends(get_current_user)):
    async with connection(aid,request,response,db,user) as (client,cid,qid,detail):
        sub = await client.fetch_classic_quiz_submission(cid,qid)
        if not sub: return {"submission": None, "items": [], "responses": {}, "fingerprint": ""}
        if sub.get("workflow_state") in classic.COMPLETED: return output(sub,[])
        if not in_app_allowed(get_settings(),user) or not classic.supported(detail): raise HTTPException(409,"Canvasで続きを受けてください")
        return output(sub, await classic.questions(client,sub["id"]))

@router.post("/{aid}/classic-start")
async def start(aid: str, request: Request, response: Response, db: Session=Depends(get_db), user: User=Depends(get_current_user)):
    async with loop_lock(f"classic:{user.id}:{aid}"):
        async with connection(aid,request,response,db,user,writing=True) as (client,cid,qid,detail):
            sub = await client.fetch_classic_quiz_submission(cid,qid)
            if not sub or sub.get("workflow_state") in classic.COMPLETED:
                forget_info(user.id, aid)
                result = (await client._request("POST",f"/api/v1/courses/{cid}/quizzes/{qid}/submissions",json={})).json()
                sub = result["quiz_submissions"][0]
            if sub.get("workflow_state") != "untaken": raise HTTPException(409,"受験中の状態を確認できません。Canvasで確認してください")
            return output(sub,await classic.questions(client,sub["id"]))

@router.post("/{aid}/classic-submit")
async def submit(aid: str, body: Submit, request: Request, response: Response, db: Session=Depends(get_db), user: User=Depends(get_current_user)):
    async with loop_lock(f"classic:{user.id}:{aid}"):
        async with connection(aid,request,response,db,user,writing=True) as (client,cid,qid,detail):
            sub = await client.fetch_classic_quiz_submission(cid,qid)
            if not sub or sub.get("id") != body.submission_id or sub.get("attempt") != body.attempt:
                raise HTTPException(409,"受験セッションが変わりました。回答を確認してください")
            if sub.get("workflow_state") in classic.COMPLETED: return output(sub,[])
            if sub.get("workflow_state") != "untaken" or not sub.get("validation_token"): raise HTTPException(409,"受験中の状態を確認できません")
            rows = await classic.questions(client,sub["id"])
            if not rows or classic.question_count(rows) != detail.get("question_count") or fingerprint(rows) != body.fingerprint:
                raise HTTPException(409,"問題数または問題内容が変わりました。提出していません")
            answers = classic.validate_answers(rows,[a.model_dump() for a in body.answers])
            if not answers: raise HTTPException(400,"回答を入力してください")
            forget_info(user.id, aid)
            credentials = {"attempt": sub["attempt"], "validation_token": sub["validation_token"]}
            await client._request("POST",f"/api/v1/quiz_submissions/{sub['id']}/questions",json={**credentials,"quiz_questions":answers})
            await client._request("POST",f"/api/v1/courses/{cid}/quizzes/{qid}/submissions/{sub['id']}/complete",json=credentials)
            final = await client.fetch_classic_quiz_submission(cid,qid)
            if not final or final.get("id") != sub["id"] or final.get("workflow_state") not in classic.COMPLETED:
                raise HTTPException(409,"提出済みを確認できません。Canvasで確認してください")
            return output(final,[])
