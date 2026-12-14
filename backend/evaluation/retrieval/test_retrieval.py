"""Each dataset question is a separately reported pytest quality gate."""


def test_retrieval(evaluation_case, evaluation_report, record_property):
    row = next(row for row in evaluation_report.cases if row.id == evaluation_case.id)
    record_property("reciprocal_rank", row.reciprocal_rank)
    record_property("seconds", row.seconds)
    record_property("source", evaluation_case.source)
    assert row.hit, (
        f"{evaluation_case.id}: expected pages {evaluation_case.expected_pages}; "
        f"returned {[p.page for p in row.retrieved]}"
    )
