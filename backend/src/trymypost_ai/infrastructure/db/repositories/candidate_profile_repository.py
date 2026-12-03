from typing import Optional
from uuid import uuid4
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from trymypost_ai.infrastructure.db.models.candidate_profile import CandidateProfile


class CandidateProfileRepository:
    """CRUD do perfil do candidato (singleton por linha de app_settings).

    Mesmo padrão do antigo UserProfileRepository: perfil único por
    settings, get_or_create para leitura.
    """

    @staticmethod
    async def get_or_create(db: AsyncSession, app_settings_id: str) -> CandidateProfile:
        result = await db.execute(
            select(CandidateProfile).where(
                CandidateProfile.app_settings_id == app_settings_id
            )
        )
        profile = result.scalars().first()
        if profile is None:
            profile = CandidateProfile(
                id=str(uuid4()),
                app_settings_id=app_settings_id,
                education=[],
                experiences=[],
                projects=[],
                skills=[],
            )
            db.add(profile)
            await db.commit()
            await db.refresh(profile)
        return profile

    @staticmethod
    async def save(db: AsyncSession, profile: CandidateProfile) -> CandidateProfile:
        await db.commit()
        await db.refresh(profile)
        return profile
