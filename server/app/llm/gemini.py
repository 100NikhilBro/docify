# from PIL import Image

# from google.genai import types

# from app.genai_client import get_genai_client


# class GenAIClientProxy:
#     """Lazy proxy so `from app.llm.gemini import client` keeps working."""

#     def __getattr__(self, name):
#         return getattr(get_genai_client(), name)


# client = GenAIClientProxy()


# def generate_answer(
#     prompt: str,
#     image_paths: list = None
# ):
#     client = get_genai_client()
#     contents = [prompt]

#     if image_paths:

#         for path in image_paths[:5]:

#             try:

#                 image = Image.open(path)

#                 contents.append(image)

#             except Exception:
#                 pass

#     response = client.models.generate_content(
#         model="gemini-3.1-flash-lite",

#         contents=contents,

#         config=types.GenerateContentConfig(
#             temperature=0.6,
#             max_output_tokens=8192,
#         ),
#     )

#     return response.text


# def stream_answer(
#     prompt: str,
#     image_paths: list = None
# ):
#     client = get_genai_client()
#     contents = [prompt]

#     if image_paths:

#         for path in image_paths[:5]:

#             try:

#                 image = Image.open(path)

#                 contents.append(image)

#             except Exception:
#                 pass

#     response = client.models.generate_content_stream(
#         model="gemini-3.1-flash-lite",

#         contents=contents,

#         config=types.GenerateContentConfig(
#             temperature=0.6,
#             max_output_tokens=8192,
#         ),
#     )

#     for chunk in response:

#         if chunk.text:

#             yield chunk.text


# async def generate_answer_async(
#     prompt: str,
#     image_paths: list = None
# ):
#     client = get_genai_client()
#     contents = [prompt]

#     if image_paths:
#         for path in image_paths[:5]:
#             try:
#                 image = Image.open(path)
#                 contents.append(image)
#             except Exception:
#                 pass

#     response = await client.aio.models.generate_content(
#         model="gemini-3.1-flash-lite",
#         contents=contents,
#         config=types.GenerateContentConfig(
#             temperature=0.6,
#             max_output_tokens=8192,
#         ),
#     )

#     return response.text


# async def stream_answer_async(
#     prompt: str,
#     image_paths: list = None
# ):
#     client = get_genai_client()
#     contents = [prompt]

#     if image_paths:
#         for path in image_paths[:5]:
#             try:
#                 image = Image.open(path)
#                 contents.append(image)
#             except Exception:
#                 pass

#     response = await client.aio.models.generate_content_stream(
#         model="gemini-3.1-flash-lite",
#         contents=contents,
#         config=types.GenerateContentConfig(
#             temperature=0.6,
#             max_output_tokens=8192,
#         ),
#     )

#     async for chunk in response:
#         if chunk.text:
#             yield chunk.text





import logging

from PIL import Image
from google.genai import types
from google.genai.errors import APIError
from groq import Groq, AsyncGroq

from app.genai_client import get_genai_client
from app.config_env import get_groq_api_key


logger = logging.getLogger("docify.llm")

GEMINI_MODEL = "gemini-3.1-flash-lite"
GROQ_MODEL = "openai/gpt-oss-120b"

_groq_client = None
_async_groq_client = None


class GenAIClientProxy:
    """Lazy proxy so existing imports remain compatible."""

    def __getattr__(self, name):
        return getattr(get_genai_client(), name)


client = GenAIClientProxy()


def get_groq_client():
    global _groq_client

    if _groq_client is None:
        _groq_client = Groq(api_key=get_groq_api_key())

    return _groq_client


def get_async_groq_client():
    global _async_groq_client

    if _async_groq_client is None:
        _async_groq_client = AsyncGroq(api_key=get_groq_api_key())

    return _async_groq_client


def should_fallback(error):
    """Fallback only for temporary provider/network failures."""

    if isinstance(error, APIError):
        return error.code in (408, 429, 500, 502, 503, 504)

    # Network/connection failures
    return isinstance(error, (TimeoutError, ConnectionError))


def build_contents(prompt, image_paths=None):
    contents = [prompt]

    if image_paths:
        for path in image_paths[:5]:
            try:
                contents.append(Image.open(path))
            except Exception:
                logger.warning("Unable to load image: %s", path)

    return contents


def groq_generate(prompt):
    response = get_groq_client().chat.completions.create(
        model=GROQ_MODEL,
        messages=[{"role": "user", "content": prompt}],
        temperature=0.6,
        max_completion_tokens=8192,
    )

    return response.choices[0].message.content or ""


async def groq_generate_async(prompt):
    response = await get_async_groq_client().chat.completions.create(
        model=GROQ_MODEL,
        messages=[{"role": "user", "content": prompt}],
        temperature=0.6,
        max_completion_tokens=8192,
    )

    return response.choices[0].message.content or ""


def generate_answer(prompt: str, image_paths: list = None):
    contents = build_contents(prompt, image_paths)

    try:
        response = get_genai_client().models.generate_content(
            model=GEMINI_MODEL,
            contents=contents,
            config=types.GenerateContentConfig(
                temperature=0.6,
                max_output_tokens=8192,
            ),
        )
        return response.text

    except Exception as error:
        if image_paths or not should_fallback(error):
            raise

        logger.warning("Gemini failed; trying Groq fallback: %s", error)
        return groq_generate(prompt)


def stream_answer(prompt: str, image_paths: list = None):
    contents = build_contents(prompt, image_paths)

    try:
        response = get_genai_client().models.generate_content_stream(
            model=GEMINI_MODEL,
            contents=contents,
            config=types.GenerateContentConfig(
                temperature=0.6,
                max_output_tokens=8192,
            ),
        )

        for chunk in response:
            if chunk.text:
                yield chunk.text

    except Exception as error:
        if image_paths or not should_fallback(error):
            raise

        logger.warning("Gemini streaming failed; trying Groq: %s", error)

        stream = get_groq_client().chat.completions.create(
            model=GROQ_MODEL,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.6,
            max_completion_tokens=8192,
            stream=True,
        )

        for chunk in stream:
            if chunk.choices:
                content = chunk.choices[0].delta.content
                if content:
                    yield content


async def generate_answer_async(prompt: str, image_paths: list = None):
    contents = build_contents(prompt, image_paths)

    try:
        response = await get_genai_client().aio.models.generate_content(
            model=GEMINI_MODEL,
            contents=contents,
            config=types.GenerateContentConfig(
                temperature=0.6,
                max_output_tokens=8192,
            ),
        )
        return response.text

    except Exception as error:
        if image_paths or not should_fallback(error):
            raise

        logger.warning("Gemini async failed; trying Groq: %s", error)
        return await groq_generate_async(prompt)


async def stream_answer_async(prompt: str, image_paths: list = None):
    contents = build_contents(prompt, image_paths)

    try:
        response = await get_genai_client().aio.models.generate_content_stream(
            model=GEMINI_MODEL,
            contents=contents,
            config=types.GenerateContentConfig(
                temperature=0.6,
                max_output_tokens=8192,
            ),
        )

        async for chunk in response:
            if chunk.text:
                yield chunk.text

    except Exception as error:
        if image_paths or not should_fallback(error):
            raise

        logger.warning("Gemini async streaming failed; trying Groq: %s", error)

        stream = await get_async_groq_client().chat.completions.create(
            model=GROQ_MODEL,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.6,
            max_completion_tokens=8192,
            stream=True,
        )

        async for chunk in stream:
            if chunk.choices:
                content = chunk.choices[0].delta.content
                if content:
                    yield content
