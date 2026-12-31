"""scripts/eval_vector.py の純粋な部分（チャンク単位の採点）。DB・API は使わない。"""

from scripts.eval_retrieval import Question
from scripts.eval_vector import Chunk, satisfied


def _q(qid: str, doc: str | None = "a.pdf", evidence: tuple[str, ...] = ("甲",), mode: str = "any") -> Question:
    if doc is None:
        return Question(id=qid, question="資料外", category="out_of_scope", scope_kind="off_topic")
    return Question(
        id=qid, question="質問", category="factual", expected_doc_ids=(doc,), evidence=evidence, evidence_mode=mode
    )


def _c(cid: int, source: str, content: str, heading: str | None = None) -> Chunk:
    return Chunk(cid, source, cid, heading, content, "text", f"h{cid}", f"i{cid}")


def test_satisfied_any_needs_each_expected_file_and_all_needs_every_evidence() -> None:
    chunks = [_c(1, "a.pdf", "甲の話"), _c(2, "a.pdf", "乙の話"), _c(3, "b.pdf", "甲の話")]
    q_any = _q("q1", "a.pdf", ("甲", "丙"))
    assert satisfied(q_any, [chunks[0]])
    assert not satisfied(q_any, [chunks[2]])  # 期待ファイルの外のチャンクは数えない
    q_all = _q("q2", "a.pdf", ("甲", "乙"), mode="all")
    assert not satisfied(q_all, [chunks[0]])
    assert satisfied(q_all, chunks[:2])
    assert not satisfied(_q("q3", None), chunks)


def test_heading_counts_as_text() -> None:
    chunk = _c(2, "a.pdf", "本文", heading="甲の節")
    assert satisfied(_q("q", "a.pdf", ("甲",)), [chunk])
    assert not satisfied(_q("q", "a.pdf", ("丁",)), [chunk])
