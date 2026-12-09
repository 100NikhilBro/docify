# Query regression tests

Run from `server/`:

```powershell
py -m unittest discover -s tests -v
```

`tests/test_query_scenarios.py` sends requests through `/chat` using two synthetic policy and expense reports and a timestamped transcript. The suite runs Qdrant in memory, builds BM25 from temporary parsed documents, and exercises the real routing, retrieval, context expansion, citation checks, and handlers. It uses fixture embeddings, fallback reranking, and scripted Gemini responses. Authentication and chat persistence are substituted at the API boundary.

To run the live Gemini smoke test and the five-query answer matrix with the configured key:

```powershell
$env:DOCIFY_LIVE_GEMINI_TESTS = '1'
py -m unittest tests.test_query_scenarios -v
```

The live cases send synthetic fixture text to Gemini. They still use fixture embeddings and local retrieval. PDF parsing, live embedding quality, Clerk sign-in, and Jina reranking are outside this run.

Run the separate upload workflow with real parsing, Gemini embeddings, and Gemini answers:

```powershell
$env:DOCIFY_LIVE_WORKFLOW_TESTS = '1'
py -m unittest tests.test_document_workflow -v
```

This test uploads synthetic TXT and selectable-text PDF files, checks caching and the PDF thumbnail, then chats, replaces each source, and deletes it. It uses isolated files, in-memory Qdrant, and the API's development mock token. A signed-in browser test is separate.

## Regression coverage for fixed failures

| Repro | Behavior asserted by the suite |
| --- | --- |
| One aggregation batch times out while another finds a $150 subtotal | The handler reports incomplete coverage and skips final generation. |
| All aggregation map calls time out | The handler shows a retryable processing error. Successful extraction with no relevant evidence has its own response. |
| The comparison planner returns objects, empty arrays, blank strings, or mixed types | The handler uses the original question to retrieve comparison evidence. |
| “Compare the total March expenses across these reports.” | The comparison handler receives evidence from both selected reports. |
| “What is the invoice number of the March order?” | The request retrieves the invoice identifier directly. |

The suite also verifies that a combined total uses evidence from all selected files and that a missing parsed document prevents a complete result.

## Document lifecycle and retrieval coverage

- If vector cleanup fails, deletion returns a retryable error. Retrieval and previews require the current source and its parsed artifacts, so leftover vectors and thumbnails do not keep a deleted source available.
- New uploads key artifacts by full filename in a separate directory. Existing stem-keyed chunks remain readable when their recorded source matches the requested filename. If an older upload already overwrote a same-stem file's artifacts, re-upload the affected file to rebuild them.
- Parent expansion uses current chunk IDs, and upload cache hits require a completed indexing record and a matching file hash.
- A replacement is unavailable to chat and previews while indexing is pending or failed. A superseded upload job cannot publish a newer job's source. Re-upload a failed replacement to retry it.
- In a single API process, deletion waits for an active writer of the same document before cleaning up. Background metadata is saved only if the source still exists and its indexed revision matches the generation input.
- Comparison requires evidence from every selected source. Hybrid search uses an available branch with matching candidates during an outage, and empty retrieval bypasses the model.
- Search results supply candidate IDs and scores. The reranker and generator get text and chunk positions from the tenant's current parsed document. Unknown, stale, or unselected hits are dropped.
- Metadata extraction uses the shared Gemini untrusted-content instructions and safety settings. Tables and entities are validated before caching. Metadata from older guardrail versions is skipped, and the handlers fall back to parsed text until the document is indexed again.

Run the live untrusted-content probe with `DOCIFY_LIVE_SECURITY_TESTS=1` and `py -m unittest tests.test_chat_guardrails.TestLiveUntrustedContent -v`. It checks a synthetic document directive against live Gemini answers and metadata extraction. It covers a specific fixture; it does not establish that every injection attempt will fail or that source claims are true.
