from langchain_core.language_models import BaseChatModel
from sqlalchemy.ext.asyncio import AsyncSession

from trymypost_ai.integrations.llm.factory import LLMFactory
from trymypost_ai.infrastructure.db.models.app_settings import AppSettings
from trymypost_ai.infrastructure.db.repositories.app_settings_repository import AppSettingsRepository


class LLMService:

    @staticmethod
    async def get_settings(
        db: AsyncSession,
    ) -> AppSettings:
        settings = await AppSettingsRepository.get_for_use(db)

        if not settings:
            raise ValueError(
                "AI settings have not been configured."
            )

        return settings

    @staticmethod
    def create_llm(
        settings: AppSettings,
    ) -> BaseChatModel:
        return LLMFactory.create(settings)

    @staticmethod
    async def get_llm(
        db: AsyncSession,
    ) -> BaseChatModel:
        settings = await LLMService.get_settings(db)

        return LLMService.create_llm(settings)
