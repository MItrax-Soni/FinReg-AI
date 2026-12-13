from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_engine.rag import copilot as engine
from ai_engine.rag.providers import provider_status
from ai_engine.retrieval.hybrid import Filters, retriever
from app.core.database import get_db
from app.core.security import CurrentUser, require
from app.models import AIInteraction, Conversation
from app.repositories.scoped import get_owned
from app.services import activity
from app.services.index import index_status

router = APIRouter(prefix="/copilot", tags=["copilot"])

SUGGESTIONS = [
    "What does RBI require for periodic updation of KYC for high-risk customers?",
    "What are the beneficial ownership identification requirements under 31 CFR 1010.230?",
    "Within how many hours must a US bank notify its regulator of a computer-security incident?",
    "Compare customer identification requirements between RBI and FinCEN.",
    "What must regulated entities ensure before outsourcing financial services under RBI directions?",
    "What does SEBI's Cybersecurity and Cyber Resilience Framework require for incident reporting?",
    "What safeguards are required under Regulation S-P for customer information?",
    "What disclosures must lenders provide under RBI's Digital Lending Directions?",
]


class AskIn(BaseModel):
    question: str = Field(min_length=3, max_length=2000)
    conversation_id: int | None = None
    jurisdictions: list[str] | None = None
    authorities: list[str] | None = None
    categories: list[str] | None = None
    regulation_ids: list[int] | None = None
    k: int = Field(default=8, ge=3, le=15)


@router.get("/status")
def status(cu: CurrentUser = Depends(require("copilot:use"))):
    return {"provider": provider_status(), "index": index_status(), "suggestions": SUGGESTIONS}


@router.post("/ask")
def ask(body: AskIn, request: Request, db: Session = Depends(get_db), cu: CurrentUser = Depends(require("copilot:use"))):
    if index_status()["status"] != "ready" or not retriever.chunks:
        raise HTTPException(503, "The regulatory search index is still being built. Please retry shortly.")
    if body.conversation_id:
        conv = get_owned(db, Conversation, body.conversation_id, cu.org_id)
        if conv.user_id != cu.id:
            raise HTTPException(404, "Conversation not found")
    else:
        conv = Conversation(organization_id=cu.org_id, user_id=cu.id, title=body.question[:120])
        db.add(conv)
        db.commit()
    prior = db.scalars(select(AIInteraction).where(AIInteraction.conversation_id == conv.id)
                       .order_by(AIInteraction.created_at.desc()).limit(4)).all()
    history = []
    for p in reversed(prior):
        history += [{"role": "user", "content": p.query}, {"role": "assistant", "content": (p.response or {}).get("answer", "")}]
    filters = Filters(jurisdictions=body.jurisdictions or None, authorities=body.authorities or None,
                      categories=body.categories or None, regulation_ids=body.regulation_ids or None)
    result = engine.answer(body.question, retriever, history=history, filters=filters, k=body.k)
    out = result.to_dict()
    rec = AIInteraction(organization_id=cu.org_id, user_id=cu.id, conversation_id=conv.id, interaction_type="copilot",
                        query=body.question, response=out, provider=result.provider, model=result.model, mode=result.mode,
                        groundedness=result.validation.get("groundedness"), confidence=result.confidence.get("level"),
                        retrieved_chunk_ids=[r.get("chunk_id") for r in result.retrieved], injection_flags=result.injection_flags,
                        latency_ms=result.latency_ms, usage=result.usage)
    db.add(rec)
    conv.updated_at = conv.updated_at  # touch
    db.commit()
    activity.record(db, "copilot.ask", org_id=cu.org_id, user_id=cu.id, entity_type="ai_interaction", entity_id=rec.id,
                    details={"mode": result.mode, "provider": result.provider, "injection_flags": len(result.injection_flags)},
                    request=request)
    return {"interaction_id": rec.id, "conversation_id": conv.id, **out}


@router.get("/conversations")
def conversations(db: Session = Depends(get_db), cu: CurrentUser = Depends(require("copilot:use"))):
    rows = db.scalars(select(Conversation).where(Conversation.organization_id == cu.org_id, Conversation.user_id == cu.id)
                      .order_by(Conversation.updated_at.desc()).limit(50)).all()
    return [{"id": c.id, "title": c.title, "created_at": c.created_at.isoformat(), "updated_at": c.updated_at.isoformat()} for c in rows]


@router.get("/conversations/{conv_id}")
def conversation(conv_id: int, db: Session = Depends(get_db), cu: CurrentUser = Depends(require("copilot:use"))):
    c = get_owned(db, Conversation, conv_id, cu.org_id)
    if c.user_id != cu.id:
        raise HTTPException(404, "Conversation not found")
    msgs = db.scalars(select(AIInteraction).where(AIInteraction.conversation_id == c.id).order_by(AIInteraction.created_at)).all()
    return {"id": c.id, "title": c.title,
            "messages": [{"interaction_id": m.id, "question": m.query, "response": m.response, "feedback": m.feedback,
                          "created_at": m.created_at.isoformat()} for m in msgs]}


@router.delete("/conversations/{conv_id}")
def delete_conversation(conv_id: int, db: Session = Depends(get_db), cu: CurrentUser = Depends(require("copilot:use"))):
    c = get_owned(db, Conversation, conv_id, cu.org_id)
    if c.user_id != cu.id:
        raise HTTPException(404, "Conversation not found")
    db.delete(c)
    db.commit()
    return {"ok": True}


class FeedbackIn(BaseModel):
    feedback: str = Field(pattern="^(helpful|not_helpful|incorrect_citation)$")


@router.post("/interactions/{interaction_id}/feedback")
def feedback(interaction_id: int, body: FeedbackIn, db: Session = Depends(get_db), cu: CurrentUser = Depends(require("copilot:use"))):
    i = get_owned(db, AIInteraction, interaction_id, cu.org_id)
    i.feedback = body.feedback
    db.commit()
    return {"ok": True}
