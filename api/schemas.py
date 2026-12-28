"""Request and response bodies of the API."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field


class SignIn(BaseModel):
    email: str
    password: str
    tenant_id: str | None = None  # the organisation to work in; the first one of the account when unset


class SignUp(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)
    name: str = Field("", max_length=200)
    organisation: str = Field(min_length=1, max_length=200)


class Organisation(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class SwitchTenant(BaseModel):
    tenant_id: str


class ChangePassword(BaseModel):
    current: str = ""  # may be empty for an account that has no password yet
    new: str


class TenantOut(BaseModel):
    id: str
    name: str
    role: Literal["admin", "member"]


class Me(BaseModel):
    email: str
    name: str
    tenant_id: str
    role: Literal["admin", "member"]
    tenants: list[TenantOut]


class NewMember(BaseModel):
    email: str
    role: Literal["admin", "member"] = "member"
    name: str = ""
    password: str | None = Field(None, description="unset: the person signs in with Google")


class MemberOut(BaseModel):
    email: str
    name: str
    role: str
    active: bool
    google: bool
    password: bool


class VersionOut(BaseModel):
    id: UUID
    seq: int
    file_name: str
    size_bytes: int
    status: str
    n_chunks: int | None
    error: str | None
    created_at: datetime
    indexed_at: datetime | None


class DocumentOut(BaseModel):
    id: UUID
    name: str
    current_version_id: UUID | None
    versions: int
    created_at: datetime
    updated_at: datetime


class DocumentDetail(DocumentOut):
    history: list[VersionOut]


class Uploaded(BaseModel):
    document_id: UUID
    version_id: UUID
    seq: int
    job_id: UUID


class JobOut(BaseModel):
    id: UUID
    version_id: UUID
    status: str
    attempts: int
    error: str | None
    created_at: datetime
    finished_at: datetime | None


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    conversation_id: UUID | None = None


class CitationOut(BaseModel):
    label: str
    chunk_id: str
    document_id: str
    document_title: str
    version_id: str
    source: str
    section: str
    page: int | None
    text: str


class PassageOut(BaseModel):
    chunk_id: str
    document_id: str
    document_title: str
    version_id: str
    source: str  # the file name, which tells a PDF
    section: str
    page: int | None
    text: str  # the passage cited
    context: str  # the section it belongs to, to read it in context


class NewConversation(BaseModel):
    title: str = Field("", max_length=200)


class ConversationChange(BaseModel):
    """What to change; a field left out stays as it is."""
    title: str | None = Field(None, max_length=200)
    pinned: bool | None = None


class TurnIn(BaseModel):
    question: str = Field(min_length=1, max_length=4000)


class AnswerOut(BaseModel):
    conversation_id: UUID
    turn_id: UUID
    answer: str
    citations: list[CitationOut]
    outcome: str | None  # what the critic decided: pass, precision, decompose; None without the critic
    timings: dict[str, float]


class ConversationOut(BaseModel):
    id: UUID
    title: str
    created_at: datetime
    updated_at: datetime
    pinned: bool = False


class ConversationPage(BaseModel):
    items: list[ConversationOut]
    page: int  # from 1
    pages: int  # at least 1
    total: int


class TrashedConversationOut(ConversationOut):
    deleted_at: datetime
    purge_at: datetime  # when it is deleted for good


class TurnOut(BaseModel):
    id: UUID
    seq: int
    question: str
    answer: str
    status: Literal["answered", "not_found"]
    outcome: str | None  # what the critic decided
    latency_ms: int
    created_at: datetime
    citations: list[CitationOut]


class ConversationDetail(ConversationOut):
    turns: list[TurnOut]
