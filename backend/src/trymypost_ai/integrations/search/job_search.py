"""Bounded structured search. Unlike generic web search, no model fallback."""
import asyncio


async def search_job_sources(api_key: str, query: str) -> list[dict]:
    from tavily import AsyncTavilyClient
    async with asyncio.timeout(25):
        result = await AsyncTavilyClient(api_key=api_key).search(
            query=query, search_depth='basic', topic='general', max_results=5,
            include_answer=False, include_domains=['linkedin.com', 'gupy.io', 'greenhouse.io', 'lever.co', 'workable.com', 'ashbyhq.com'],
        )
    return (result.get('results') or [])[:5]
