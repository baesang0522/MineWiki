from paper_review.identifiers import normalize_arxiv_id, normalize_doi, normalize_url


def test_normalizes_doi_arxiv_and_url() -> None:
    assert normalize_doi("https://doi.org/10.1234/ABC.1") == "10.1234/abc.1"
    assert normalize_arxiv_id("https://arxiv.org/pdf/2608.12345v3.pdf") == "2608.12345"
    assert normalize_arxiv_id("arXiv:cs/0601001v2") == "cs/0601001"
    assert (
        normalize_url("HTTPS://Example.COM:443/paper/?utm_source=x&b=2&a=1#part")
        == "https://example.com/paper?a=1&b=2"
    )


def test_rejects_invalid_identifiers() -> None:
    assert normalize_doi("not-a-doi") is None
    assert normalize_arxiv_id("2608") is None
    assert normalize_url("javascript:alert(1)") is None
