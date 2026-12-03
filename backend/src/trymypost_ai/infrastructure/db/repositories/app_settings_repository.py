from typing import Any, Mapping, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from trymypost_ai.infrastructure.credentials import (
    CredentialReference,
    CredentialStoreError,
    get_credential_store,
)
from trymypost_ai.infrastructure.db.models.app_settings import AppSettings
from trymypost_ai.infrastructure.db.models.stored_credential import StoredCredential


SECRET_FIELDS = {
    "api_key": "api_key_credential_ref",
    "embedding_api_key": "embedding_api_key_credential_ref",
    "tavily_api_key": "tavily_api_key_credential_ref",
    "image_api_key": "image_api_key_credential_ref",
}


class AppSettingsRepository:
    SECRET_FIELDS = SECRET_FIELDS

    @staticmethod
    async def get(db: AsyncSession) -> Optional[AppSettings]:
        """O app mantém uma única linha de configuração."""
        result = await db.execute(select(AppSettings).limit(1))
        return result.scalars().first()

    @staticmethod
    async def get_for_use(db: AsyncSession) -> Optional[AppSettings]:
        """Return a detached runtime copy with vault values held only in memory."""
        persisted = await AppSettingsRepository.get(db)
        if persisted is None:
            return None
        values = {
            column.key: getattr(persisted, column.key)
            for column in AppSettings.__table__.columns
        }
        if any(values[reference] for reference in SECRET_FIELDS.values()):
            store = get_credential_store()
            for secret_field, reference_field in SECRET_FIELDS.items():
                reference_value = values[reference_field]
                if reference_value:
                    try:
                        reference = CredentialReference.parse(reference_value)
                        values[secret_field] = store.get(reference)
                    except Exception:
                        raise CredentialStoreError(
                            "Could not load a configured provider credential"
                        ) from None
                else:
                    values[secret_field] = None
        return AppSettings(**values)

    @staticmethod
    async def list_credentials(db: AsyncSession) -> list[StoredCredential]:
        result = await db.execute(
            select(StoredCredential).order_by(
                StoredCredential.credential_type,
                StoredCredential.source,
                StoredCredential.created_at,
            )
        )
        return list(result.scalars().all())

    @staticmethod
    async def replace_secrets(
        db: AsyncSession,
        settings: AppSettings,
        secrets: Mapping[str, str],
    ) -> tuple[list[CredentialReference], list[CredentialReference]]:
        """Write and verify new vault entries before changing selected refs."""
        store = get_credential_store()
        new_references: list[CredentialReference] = []
        old_references: list[CredentialReference] = []
        try:
            for secret_field, secret in secrets.items():
                if secret_field not in SECRET_FIELDS:
                    raise ValueError("Unsupported credential type")
                if not secret:
                    continue
                reference = CredentialReference.new()
                store.set(reference, secret)
                new_references.append(reference)
                if store.get(reference) != secret:
                    raise CredentialStoreError("Credential vault readback validation failed")
                reference_field = SECRET_FIELDS[secret_field]
                old_value = getattr(settings, reference_field)
                if old_value:
                    old_references.append(CredentialReference.parse(old_value))
                setattr(settings, reference_field, str(reference))
                setattr(settings, secret_field, None)
                db.add(
                    StoredCredential(
                        reference=str(reference),
                        credential_type=secret_field,
                        source="desktop",
                    )
                )
        except CredentialStoreError:
            for reference in new_references:
                try:
                    store.delete(reference)
                except Exception:
                    pass
            raise
        except Exception:
            for reference in new_references:
                try:
                    store.delete(reference)
                except Exception:
                    pass
            raise CredentialStoreError("Could not save provider credentials") from None
        return new_references, old_references

    @staticmethod
    async def remove_replaced_credentials(
        db: AsyncSession,
        references: list[CredentialReference],
    ) -> None:
        if not references:
            return
        store = get_credential_store()
        settings = await AppSettingsRepository.get(db)
        selected = {
            getattr(settings, reference_field)
            for reference_field in SECRET_FIELDS.values()
        } if settings else set()
        for reference in references:
            if str(reference) in selected:
                continue
            try:
                store.delete(reference)
            except Exception:
                continue
            catalog_entry = await db.get(StoredCredential, str(reference))
            if catalog_entry is not None:
                await db.delete(catalog_entry)

    @staticmethod
    async def credential_response(
        db: AsyncSession,
        settings: AppSettings,
    ) -> dict[str, Any]:
        values = {
            column.key: getattr(settings, column.key)
            for column in AppSettings.__table__.columns
            if column.key not in set(SECRET_FIELDS) | set(SECRET_FIELDS.values())
        }
        credentials = await AppSettingsRepository.list_credentials(db)
        for secret_field, reference_field in SECRET_FIELDS.items():
            selected_reference = getattr(settings, reference_field)
            values[f"{secret_field}_configured"] = bool(selected_reference)
            values[f"{secret_field}_reference"] = selected_reference
            values[f"{secret_field}_options"] = [
                {
                    "reference": credential.reference,
                    "source": credential.source,
                    "selected": credential.reference == selected_reference,
                }
                for credential in credentials
                if credential.credential_type == secret_field
            ]
        return values
