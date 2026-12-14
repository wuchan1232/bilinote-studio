"""独立学习域路由（/api/learning/*）与旧路径（/api/notes/{task_id}/learning-state）兼容别名。"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, StrictBool, StrictInt, StrictStr

from app.utils.response import ResponseWrapper as R

router = APIRouter(tags=["learning"])


@router.get("/learning/notes/{task_id}/concepts")
@router.get("/notes/{task_id}/concepts")
def note_concepts(task_id: str, limit: str = "8"):
    from app.services import concept_index

    try:
        return R.success(concept_index.get_note_backlinks(task_id, limit_concepts=int(limit)))
    except FileNotFoundError as exc:
        return R.error(str(exc), code=404)
    except ValueError:
        return R.error("笔记 ID 或数量无效", code=400)


@router.get("/learning/concepts/search")
def concept_search(term: str = Query(..., min_length=1, max_length=100),
                   limit: int = Query(20, ge=1, le=50)):
    from app.services import concept_index

    try:
        return R.success(concept_index.query_concept(term, limit=limit))
    except ValueError as exc:
        return R.error(str(exc), code=400)


class LearningStateUpdateRequest(BaseModel):
    quiz_attempts: Optional[dict] = None
    pinned_annotations: Optional[dict] = None
    checklist_states: Optional[dict] = None


class ReviewQuizPracticeRequest(BaseModel):
    task_id: str
    section_id: str
    selected_key: Optional[str] = None
    mastered: Optional[bool] = None


class ReviewPitStatusRequest(BaseModel):
    task_id: str
    section_id: str
    annotation_id: str
    mastered: Optional[bool] = None
    remembered: Optional[bool] = None


class UserAnnotationCreateRequest(BaseModel):
    section_id: str = ""
    section_title: str = ""
    block_id: str = ""
    anchor_text: str = ""
    title: str = ""
    detail: str
    source: str = "manual"


class UserAnnotationUpdateRequest(BaseModel):
    section_id: Optional[str] = None
    section_title: Optional[str] = None
    block_id: Optional[str] = None
    anchor_text: Optional[str] = None
    title: Optional[str] = None
    detail: Optional[str] = None


class TopicQuizRequest(BaseModel):
    folder_id: Optional[str] = None
    task_ids: Optional[list[str]] = None
    limit: int = 20
    include_archived: bool = False


def _get_state(task_id: str):
    from app.services import learning_state

    try:
        return R.success(learning_state.get_learning_state(task_id))
    except FileNotFoundError as exc:
        return R.error(str(exc), code=404)
    except ValueError as exc:
        return R.error(str(exc), code=400)


def _save_state(task_id: str, data: LearningStateUpdateRequest):
    from app.services import learning_state

    try:
        payload = data.model_dump(exclude_none=True)
        return R.success(learning_state.update_learning_state(task_id, payload))
    except FileNotFoundError as exc:
        return R.error(str(exc), code=404)
    except ValueError as exc:
        return R.error(str(exc), code=400)


@router.get("/learning/notes/{task_id}/state")
@router.get("/notes/{task_id}/learning-state")
def get_note_learning_state(task_id: str):
    return _get_state(task_id)


@router.put("/learning/notes/{task_id}/state")
@router.post("/learning/notes/{task_id}/state")
@router.put("/notes/{task_id}/learning-state")
@router.post("/notes/{task_id}/learning-state")
def save_note_learning_state(task_id: str, data: LearningStateUpdateRequest):
    return _save_state(task_id, data)


@router.get("/learning/review-bank")
def get_learning_review_bank(
    kind: str = "all",
    status: str = "pending",
    limit: int = 100,
    include_archived: bool = False,
):
    from app.services import learning_state

    try:
        return R.success(
            learning_state.query_review_bank(
                kind=kind,
                status=status,
                limit=limit,
                include_archived=include_archived,
            )
        )
    except ValueError as exc:
        return R.error(str(exc), code=400)


@router.post("/learning/review-bank/practice")
def submit_review_quiz_practice(data: ReviewQuizPracticeRequest):
    from app.services import learning_state

    try:
        result = learning_state.record_quiz_practice(
            data.task_id,
            data.section_id,
            selected_key=data.selected_key,
            mastered=data.mastered,
        )
        return R.success(result)
    except FileNotFoundError as exc:
        return R.error(str(exc), code=404)
    except ValueError as exc:
        return R.error(str(exc), code=400)


@router.post("/learning/review-bank/pit-status")
def update_review_pit_status(data: ReviewPitStatusRequest):
    from app.services import learning_state

    try:
        result = learning_state.set_pit_mastered(
            data.task_id,
            data.section_id,
            data.annotation_id,
            mastered=data.mastered,
            remembered=data.remembered,
        )
        return R.success(result)
    except FileNotFoundError as exc:
        return R.error(str(exc), code=404)
    except ValueError as exc:
        return R.error(str(exc), code=400)


@router.post("/learning/notes/{task_id}/annotations")
@router.post("/notes/{task_id}/annotations")
def create_user_annotation(task_id: str, data: UserAnnotationCreateRequest):
    from app.services import learning_state

    try:
        result = learning_state.add_user_annotation(task_id, data.model_dump())
        return R.success(result)
    except FileNotFoundError as exc:
        return R.error(str(exc), code=404)
    except ValueError as exc:
        return R.error(str(exc), code=400)


@router.put("/learning/notes/{task_id}/annotations/{annotation_id}")
@router.put("/notes/{task_id}/annotations/{annotation_id}")
def edit_user_annotation(task_id: str, annotation_id: str, data: UserAnnotationUpdateRequest):
    from app.services import learning_state

    try:
        result = learning_state.update_user_annotation(
            task_id,
            annotation_id,
            data.model_dump(exclude_none=True),
        )
        return R.success(result)
    except FileNotFoundError as exc:
        return R.error(str(exc), code=404)
    except ValueError as exc:
        return R.error(str(exc), code=400)


@router.delete("/learning/notes/{task_id}/annotations/{annotation_id}")
@router.delete("/notes/{task_id}/annotations/{annotation_id}")
def remove_user_annotation(task_id: str, annotation_id: str):
    from app.services import learning_state

    try:
        result = learning_state.delete_user_annotation(task_id, annotation_id)
        return R.success(result)
    except FileNotFoundError as exc:
        return R.error(str(exc), code=404)
    except ValueError as exc:
        return R.error(str(exc), code=400)


@router.post("/learning/topic-quiz")
def get_topic_quiz(data: TopicQuizRequest):
    from app.services import learning_state

    try:
        result = learning_state.collect_topic_quizzes(
            folder_id=data.folder_id,
            task_ids=data.task_ids,
            limit=data.limit,
            include_archived=data.include_archived,
        )
        return R.success(result)
    except FileNotFoundError as exc:
        return R.error(str(exc), code=404)
    except ValueError as exc:
        return R.error(str(exc), code=400)


class FlashcardContent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    card_type: Optional[StrictStr] = None
    section_id: Optional[StrictStr] = None
    section_title: Optional[StrictStr] = None
    front: Optional[StrictStr] = None
    back: Optional[StrictStr] = None
    image_url: Optional[StrictStr] = None
    occlusions: Optional[list[dict]] = None
    timestamp: Optional[StrictInt | float] = None
    timestamp_label: Optional[StrictStr] = None


class FlashcardRating(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task_id: StrictStr
    source_kind: StrictStr
    rating: Optional[StrictInt] = None
    section_id: StrictStr = ""
    annotation_id: StrictStr = ""
    card_id: StrictStr = ""
    selected_key: Optional[StrictStr] = None
    mastered: Optional[StrictBool] = None


def _flash_response(func, *args, **kwargs):
    try:
        return R.success(func(*args, **kwargs))
    except FileNotFoundError as exc:
        return R.error(str(exc), code=404)
    except ValueError as exc:
        return R.error(str(exc), code=400)


@router.get("/learning/flashcards/deck")
def get_flashcard_deck(status: str = "due", source: str = "all", task_id: Optional[str] = None,
                       limit: int = 100, include_archived: bool = False):
    from app.services import learning_state as learning
    return _flash_response(learning.query_flashcard_deck, status=status, source=source,
                           task_id=task_id, limit=limit, include_archived=include_archived)


@router.post("/learning/flashcards/rate")
def submit_flashcard_rating(data: FlashcardRating):
    from app.services import learning_state as learning
    return _flash_response(learning.rate_flashcard, **data.model_dump())


@router.get("/learning/notes/{task_id}/flashcards")
def get_flashcards(task_id: str):
    from app.services import learning_state as learning
    return _flash_response(lambda: {"items": learning.list_note_flashcards(task_id)})


@router.post("/learning/notes/{task_id}/flashcards")
def add_flashcard(task_id: str, data: FlashcardContent):
    from app.services import learning_state as learning
    return _flash_response(learning.create_flashcard, task_id, data.model_dump(exclude_unset=True))


@router.put("/learning/notes/{task_id}/flashcards/{card_id}")
def edit_flashcard(task_id: str, card_id: str, data: FlashcardContent):
    from app.services import learning_state as learning
    return _flash_response(learning.update_flashcard, task_id, card_id, data.model_dump(exclude_unset=True))


@router.delete("/learning/notes/{task_id}/flashcards/{card_id}")
def remove_flashcard(task_id: str, card_id: str):
    from app.services import learning_state as learning
    return _flash_response(learning.delete_flashcard, task_id, card_id)


@router.get("/learning/notes/{task_id}/related")
@router.get("/notes/{task_id}/related")
def get_related_notes(task_id: str, limit: int = 3):
    from app.services import related_notes

    try:
        items = related_notes.find_related_notes(task_id, limit=limit)
        return R.success({"items": items})
    except FileNotFoundError as exc:
        return R.error(str(exc), code=404)
    except ValueError as exc:
        return R.error(str(exc), code=400)
