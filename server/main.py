"""Local Docify CLI using the same query pipeline as HTTP chat."""

import asyncio

from app.qa.stream_ask import stream_question


async def main():
    print("Docify CLI")
    while True:
        try:
            question = input("\nAsk Question: ").strip()
        except EOFError:
            break
        if question.lower() in {"exit", "quit"}:
            break
        if not question:
            continue
        async for text in stream_question(question):
            print(text, end="", flush=True)
        print()


if __name__ == "__main__":
    asyncio.run(main())
