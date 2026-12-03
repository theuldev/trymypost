from typing import List, Optional, Tuple
from uuid import uuid4
from sqlalchemy import select, func, or_
from sqlalchemy.ext.asyncio import AsyncSession

from trymypost_ai.infrastructure.db.models.job_application import JobApplicationAnalysis


class JobApplicationRepository:

    @staticmethod
    async def create(db: AsyncSession, data: dict) -> JobApplicationAnalysis:
        """Create a new job application analysis record."""
        analysis = JobApplicationAnalysis(
            id=str(uuid4()),
            **data,
        )
        db.add(analysis)
        await db.commit()
        await db.refresh(analysis)
        return analysis

    @staticmethod
    async def get_by_id(db: AsyncSession, analysis_id: str) -> Optional[JobApplicationAnalysis]:
        """Get a job application analysis by id."""
        return await db.get(JobApplicationAnalysis, analysis_id)

    @staticmethod
    async def get_by_task_id(db: AsyncSession, task_id: str) -> Optional[JobApplicationAnalysis]:
        """Get job application analysis by task_id."""
        result = await db.execute(
            select(JobApplicationAnalysis).where(
                JobApplicationAnalysis.task_id == task_id
            )
        )
        return result.scalars().first()

    @staticmethod
    async def list_history(
        db: AsyncSession,
        page: int = 1,
        page_size: int = 10,
        search: Optional[str] = None,
    ) -> Tuple[List[JobApplicationAnalysis], int]:
        """List job application analyses with pagination and optional search."""
        query = select(JobApplicationAnalysis).order_by(
            JobApplicationAnalysis.created_at.desc()
        )

        if search:
            search_term = f"%{search}%"
            query = query.where(
                or_(
                    JobApplicationAnalysis.job_title.ilike(search_term),
                    JobApplicationAnalysis.company_name.ilike(search_term),
                    JobApplicationAnalysis.location.ilike(search_term),
                )
            )

        total_query = select(func.count()).select_from(query.subquery())
        total = await db.scalar(total_query) or 0

        query = query.offset((page - 1) * page_size).limit(page_size)
        result = await db.execute(query)
        items = result.scalars().all()

        return list(items), total

    @staticmethod
    async def delete(db: AsyncSession, analysis: JobApplicationAnalysis) -> None:
        """Delete a job application analysis record."""
        await db.delete(analysis)
        await db.commit()
