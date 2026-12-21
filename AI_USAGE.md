# AI usage

OpenAI Codex in ChatGPT inspected the exports, wrote the loader and tests, ran the checks and drafted the documentation. The task specification and the supplied files were the reference for validation.

One correction came from testing malformed input. The first parser used Python's default JSON decoder and checked blank lines as bytes. The decoder accepted NaN inside an object and the blank check missed a Unicode space. The four-line test counted four lines and one invalid event instead of three lines and zero invalid events. The loader now checks decoded whitespace and rejects nonstandard numeric constants. See `test_strict_json_and_blank_unicode_lines`.
